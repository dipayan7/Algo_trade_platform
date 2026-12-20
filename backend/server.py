"""BharatTrader FastAPI Server — Indian Market Algo Trading Platform (DhanHQ v2 + Web UI)."""

from __future__ import annotations

import asyncio
import threading
import time as pytime
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.broker.dhan_client import DhanClient
from backend.broker.paper_broker import (
    close_paper_position,
    get_paper_summary,
    mark_to_market_and_check_exits,
    place_paper_bracket_order,
    reset_paper_account,
)
from backend.config import (
    ROOT_DIR,
    ensure_trader_dir,
    get_dhan_credentials_status,
    get_market_status,
    load_config,
    normalize_symbol,
    now_ist,
    save_config,
    save_env_credentials,
)
from backend.data.market_data import (
    fetch_daily_bars,
    fetch_intraday_bars,
    fetch_latest_prices,
    fetch_nifty_index,
    get_session_bars,
)
from backend.pipeline import build_trade_pipeline
from backend.skills.alerts import (
    add_price_alert,
    check_alerts,
    delete_price_alert,
    fire_alert,
    get_alerts_overview,
)
from backend.skills.analyst import analyze_fundamentals
from backend.skills.budget_risk import evaluate_risk_guards, size_trade_budget
from backend.skills.deals_tracker import get_smart_money_tracker
from backend.skills.entry_exit import plan_entry, plan_exit
from backend.skills.news_monitor import fetch_symbol_news
from backend.skills.scanner import run_scanner
from backend.storage import get_activity, get_alerts_state, get_watchlist_scan, log_activity

FRONTEND_DIR = ROOT_DIR / "frontend"

# Background watcher state
_WATCHER_STOP = threading.Event()
_WATCHER_LAST_SCAN = 0.0
_WATCHER_LAST_TICK = None
_WATCHER_RUNNING = False


def _background_watcher_loop() -> None:
    global _WATCHER_LAST_SCAN, _WATCHER_LAST_TICK, _WATCHER_RUNNING
    _WATCHER_RUNNING = True
    while not _WATCHER_STOP.is_set():
        try:
            cfg = load_config()
            mkt = get_market_status(cfg)
            paper = get_paper_summary()
            open_syms = [p["symbol"] for p in paper.get("open_positions", [])]
            alert_syms = [a["symbol"] for a in get_alerts_state().get("price_alerts", []) if a.get("active")]
            symbols_to_poll = list(set(open_syms + alert_syms))

            prices: Dict[str, float] = {}
            if symbols_to_poll:
                prices = fetch_latest_prices(symbols_to_poll)
                # Mark to market & check SL/Target/15:15 flat-by
                force_flat = mkt["status"] == "SQUARE_OFF" and bool(open_syms)
                _, exit_events = mark_to_market_and_check_exits(prices, force_flat_by=force_flat)
                for ev in exit_events:
                    trd = ev["trade"]
                    kind = ev["type"]
                    sign = "+" if trd["net_pnl"] >= 0 else ""
                    fire_alert(
                        kind=kind,
                        symbol=trd["symbol"],
                        tone="success" if trd["net_pnl"] > 0 else "warn",
                        message=f"{kind}: {trd['symbol']} closed @ ₹{trd['exit_price']:,.2f} | Net {sign}₹{trd['net_pnl']:,.2f} ({trd['r_multiple']:+.2f}R)",
                    )

            # Always check IST session bells & custom price alerts
            check_alerts(prices)
            _WATCHER_LAST_TICK = now_ist().strftime("%H:%M:%S IST")

            # Auto-paper-algo (strictly ONLY in paper mode!)
            interval = max(30, int(cfg.get("auto_scan_interval_sec", 60)))
            if cfg.get("auto_paper_algo") and cfg.get("paper", True) and mkt.get("in_entry_window"):
                if (pytime.time() - _WATCHER_LAST_SCAN) >= interval:
                    _WATCHER_LAST_SCAN = pytime.time()
                    scan = run_scanner(mode="orb")
                    top = [r for r in scan.get("results", []) if r.get("setup") == "ORB_LONG" and r.get("score", 0) >= 72]
                    if top:
                        candidate = top[0]["symbol"]
                        pipe = build_trade_pipeline(candidate, include_news=False)
                        tm = pipe["steps"]["timemachine"]
                        risk = pipe["steps"]["risk"]
                        budget = pipe["steps"]["budget"]
                        ex = pipe["steps"]["exit"]
                        if risk["can_execute"] and tm["expected_r"] >= 0.05:
                            res = place_paper_bracket_order(
                                symbol=candidate,
                                side=ex["side"],
                                quantity=budget["quantity"],
                                entry_price=ex["entry_price"],
                                stop_price=ex["stop_price"],
                                target_price=ex["target_price"],
                                setup="ORB_LONG_AUTO",
                                verdict=tm["verdict"],
                                timemachine_summary={
                                    "target_first_pct": tm["target_first_pct"],
                                    "stop_first_pct": tm["stop_first_pct"],
                                    "expected_r": tm["expected_r"],
                                },
                                notes="Auto Paper Algo triggered after Risk PASS + Time Machine check",
                            )
                            if res.get("ok"):
                                fire_alert("AUTO_ENTRY", f"AUTO PAPER BET: {ex['side']} {budget['quantity']} {candidate} @ ₹{ex['entry_price']:,.2f}", symbol=candidate, tone="signal")
        except Exception as exc:
            log_activity("WATCHER", f"Watcher tick note: {exc}", level="error")

        _WATCHER_STOP.wait(25)
    _WATCHER_RUNNING = False


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_trader_dir()
    log_activity("SYSTEM", "BharatTrader NSE platform started (Paper Trading ON by default).", level="success")
    t = threading.Thread(target=_background_watcher_loop, daemon=True)
    t.start()
    yield
    _WATCHER_STOP.set()


app = FastAPI(title="BharatTrader — Indian Market Algo Platform", version="2.0.0", lifespan=lifespan)


# ----------------------------------------------------------------------
# Request models
# ----------------------------------------------------------------------
class ConfigUpdate(BaseModel):
    updates: Dict[str, Any]


class DhanCredentialsInput(BaseModel):
    client_id: Optional[str] = None
    access_token: Optional[str] = None
    user_agent: Optional[str] = None


class PipelineRequest(BaseModel):
    symbol: str = "RELIANCE"
    stop_mode: Optional[str] = None
    target_r: Optional[float] = None
    or_minutes: Optional[int] = None
    side_preference: str = "AUTO"
    custom_stop: Optional[float] = None
    custom_target: Optional[float] = None
    override_max_loss: Optional[float] = None
    replays: Optional[int] = None
    seed: Optional[int] = None
    include_news: bool = True
    ignore_market_window: bool = True


class OrderExecuteRequest(BaseModel):
    symbol: str
    side: str = "BUY"
    quantity: int = Field(..., ge=1)
    entry_price: float = Field(..., gt=0)
    stop_price: float = Field(..., gt=0)
    target_price: float = Field(..., gt=0)
    setup: str = "ORB"
    verdict: str = ""
    timemachine_summary: Dict[str, Any] = Field(default_factory=dict)
    confirm_text: str = ""
    ignore_market_window: bool = False
    order_type: str = "LIMIT"
    trailing_jump: float = 0.0
    notes: str = ""


class ClosePositionRequest(BaseModel):
    position_id: str
    exit_price: Optional[float] = None
    reason: str = "MANUAL"


class AlertCreateRequest(BaseModel):
    symbol: str
    condition: str = "ABOVE"
    price: float = Field(..., gt=0)
    note: str = ""


class ResetPaperRequest(BaseModel):
    starting_capital: Optional[float] = None


# ----------------------------------------------------------------------
# Core status & overview
# ----------------------------------------------------------------------
@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    cfg = load_config()
    return {
        "ok": True,
        "platform": cfg.get("platform_name", "BharatTrader"),
        "market_status": get_market_status(cfg),
        "watcher_running": _WATCHER_RUNNING,
        "watcher_last_tick": _WATCHER_LAST_TICK,
        "paper": bool(cfg.get("paper", True)),
        "dhan": get_dhan_credentials_status(),
    }


@app.get("/api/dashboard")
def api_dashboard() -> Dict[str, Any]:
    cfg = load_config()
    dhan = DhanClient()
    return {
        "market_status": get_market_status(cfg),
        "indices": fetch_nifty_index(),
        "config": cfg,
        "paper": get_paper_summary(),
        "dhan": {
            **get_dhan_credentials_status(),
            "scrip_cache": dhan.get_scrip_cache_info(),
        },
        "scan_summary": {
            "scanned_at": get_watchlist_scan().get("scanned_at"),
            "mode": get_watchlist_scan().get("mode"),
            "total_scanned": get_watchlist_scan().get("total_scanned", 0),
            "setups_found": get_watchlist_scan().get("setups_found", 0),
            "source": get_watchlist_scan().get("source"),
            "top_results": get_watchlist_scan().get("results", [])[:8],
        },
        "alerts": get_alerts_overview(),
        "activity": get_activity(45),
        "watcher_last_tick": _WATCHER_LAST_TICK,
    }


# ----------------------------------------------------------------------
# Config & DhanHQ API
# ----------------------------------------------------------------------
@app.get("/api/config")
def api_get_config() -> Dict[str, Any]:
    return {"config": load_config(), "dhan": get_dhan_credentials_status()}


@app.post("/api/config")
def api_save_config(req: ConfigUpdate) -> Dict[str, Any]:
    updated = save_config(req.updates)
    log_activity(
        "CONFIG",
        f"Rules updated — Paper: {updated['paper']} | Budget: ₹{updated['budget_inr']:,.0f} | Max Loss/Trade: ₹{updated['max_loss_per_trade_inr']:,.0f} | Daily Limit: ₹{updated['max_daily_loss_inr']:,.0f}",
        level="info",
    )
    return {"ok": True, "config": updated}


@app.post("/api/dhan/credentials")
def api_save_dhan_credentials(req: DhanCredentialsInput) -> Dict[str, Any]:
    save_env_credentials(req.client_id, req.access_token, req.user_agent)
    log_activity("BROKER", "DhanHQ API credentials saved securely to trader/.env (chmod 600).", level="info")
    return {"ok": True, "dhan": get_dhan_credentials_status()}


@app.post("/api/dhan/test")
def api_test_dhan() -> Dict[str, Any]:
    client = DhanClient()
    res = client.test_connection()
    if res.get("ok"):
        log_activity("BROKER", f"DhanHQ connected! Available balance: ₹{res['funds']['available_balance']:,.2f}", level="success")
    else:
        log_activity("BROKER", f"DhanHQ test failed: {res.get('error')}", level="error")
    return res


@app.post("/api/dhan/sync-scrips")
def api_sync_scrips() -> Dict[str, Any]:
    client = DhanClient()
    res = client.sync_scrip_master()
    if res.get("ok"):
        log_activity("BROKER", f"Synced {res['count']:,} NSE_EQ Dhan securityIds.", level="success")
    else:
        log_activity("BROKER", f"Scrip sync failed: {res.get('error')}", level="error")
    return res


@app.get("/api/dhan/account")
def api_dhan_account() -> Dict[str, Any]:
    client = DhanClient()
    if not client.is_configured:
        return {"ok": False, "configured": False, "error": "DhanHQ credentials not configured."}
    return {
        "ok": True,
        "configured": True,
        "funds": client.get_fund_limit(),
        "orders": client.get_orders(),
        "positions": client.get_positions(),
    }


# ----------------------------------------------------------------------
# Market Data & Charts
# ----------------------------------------------------------------------
@app.get("/api/chart/{symbol}")
def api_chart(symbol: str, interval: str = "5m", session_date: Optional[str] = None) -> Dict[str, Any]:
    cfg = load_config()
    sym = normalize_symbol(symbol)
    if interval == "1d":
        data = fetch_daily_bars(sym, period="6mo")
        return {**data, "interval": "1d", "or_levels": None}
    intra = fetch_intraday_bars(sym, interval="5m", period="60d")
    s_date, s_bars = get_session_bars(intra, session_date=session_date)
    entry_ctx = plan_entry(sym, s_bars, or_minutes=int(cfg.get("opening_range_minutes", 30)))
    return {
        "symbol": sym,
        "name": intra["name"],
        "sector": intra["sector"],
        "source": intra["source"],
        "interval": "5m",
        "session_date": s_date,
        "available_sessions": intra.get("sessions", [])[-25:],
        "bars": s_bars,
        "ltp": s_bars[-1]["close"] if s_bars else intra["ltp"],
        "or_levels": entry_ctx,
    }


# ----------------------------------------------------------------------
# Skill 1: Scanner
# ----------------------------------------------------------------------
@app.get("/api/scanner")
def api_get_cached_scan() -> Dict[str, Any]:
    return get_watchlist_scan()


@app.post("/api/scanner/run")
def api_run_scanner(mode: str = Query("orb", pattern="^(orb|daily)$"), or_minutes: Optional[int] = None) -> Dict[str, Any]:
    return run_scanner(mode=mode, or_minutes=or_minutes)


# ----------------------------------------------------------------------
# End-to-End 8-Step Pipeline & Skill 5: Time Machine
# ----------------------------------------------------------------------
@app.post("/api/pipeline/build")
def api_build_pipeline(req: PipelineRequest) -> Dict[str, Any]:
    return build_trade_pipeline(
        symbol=req.symbol,
        stop_mode=req.stop_mode,
        target_r=req.target_r,
        or_minutes=req.or_minutes,
        side_preference=req.side_preference,
        custom_stop=req.custom_stop,
        custom_target=req.custom_target,
        override_max_loss=req.override_max_loss,
        replays=req.replays,
        seed=req.seed,
        include_news=req.include_news,
        ignore_market_window=req.ignore_market_window,
    )


# ----------------------------------------------------------------------
# Skill 8: Order Execution (Paper + DhanHQ v2) — Strict YES Gate!
# ----------------------------------------------------------------------
@app.post("/api/broker/execute")
def api_execute_order(req: OrderExecuteRequest) -> Dict[str, Any]:
    cfg = load_config()
    sym = normalize_symbol(req.symbol)

    # Mandatory explicit human confirmation check ("No order without your YES")
    if req.confirm_text.strip().upper() != "YES":
        raise HTTPException(status_code=400, detail="Order rejected: you must type YES to confirm order execution.")

    # Re-run exit + budget + risk server-side (never trust client-side PASS!)
    entry_stub = {
        "side": req.side.upper(),
        "entry_price": req.entry_price,
        "or_high": req.entry_price,
        "or_low": req.stop_price,
        "or_mid": req.stop_price,
        "atr_5m": abs(req.entry_price - req.stop_price),
    }
    exit_plan = plan_exit(
        entry_stub,
        custom_stop=req.stop_price,
        custom_target=req.target_price,
        flat_by=cfg.get("flat_by", "15:15"),
    )
    budget_plan = size_trade_budget(sym, exit_plan, cfg=cfg)
    # Override quantity only if it stays within risk limit
    risk_per_share = max(0.05, abs(req.entry_price - req.stop_price))
    if req.quantity * risk_per_share <= float(cfg.get("max_loss_per_trade_inr", 1000)) * 1.001:
        budget_plan["quantity"] = int(req.quantity)
        budget_plan["notional_value_inr"] = round(req.quantity * req.entry_price, 2)
        leverage = float(cfg.get("intraday_leverage", 1.0)) if cfg.get("allow_margin") else 1.0
        budget_plan["margin_required_inr"] = round(budget_plan["notional_value_inr"] / max(1.0, leverage), 2)
        budget_plan["loss_at_stop_inr"] = round(req.quantity * risk_per_share, 2)

    risk = evaluate_risk_guards(
        sym,
        exit_plan,
        budget_plan,
        cfg=cfg,
        ignore_market_window=(req.ignore_market_window and bool(cfg.get("paper", True))),
    )
    if not risk["can_execute"]:
        log_activity("RISK", f"BLOCKED {req.side} {req.quantity} {sym}: {'; '.join(risk['blocking_reasons'])}", level="error", symbol=sym)
        return JSONResponse(status_code=400, content={"ok": False, "error": "Risk Manager BLOCKED this order.", "risk": risk})

    # Route to Paper Broker OR DhanHQ Live API
    if cfg.get("paper", True):
        res = place_paper_bracket_order(
            symbol=sym,
            side=req.side.upper(),
            quantity=int(req.quantity),
            entry_price=req.entry_price,
            stop_price=req.stop_price,
            target_price=req.target_price,
            setup=req.setup,
            verdict=req.verdict,
            timemachine_summary=req.timemachine_summary,
            notes=req.notes,
        )
        if res.get("ok"):
            fire_alert("ORDER_FILLED", f"PAPER {req.side.upper()} {req.quantity} {sym} @ ₹{res['order']['fill_price']:,.2f}", symbol=sym, tone="success")
        return res

    # LIVE DHAN ORDER
    dhan = DhanClient()
    if not dhan.is_configured:
        return JSONResponse(status_code=400, content={"ok": False, "error": "Live mode enabled but DhanHQ API credentials are missing."})

    live_res = dhan.place_order(
        symbol=sym,
        side=req.side.upper(),
        quantity=int(req.quantity),
        entry_price=req.entry_price,
        stop_price=req.stop_price,
        target_price=req.target_price,
        order_type=req.order_type,
        product_type=cfg.get("dhan_product_type", "INTRADAY"),
        exchange_segment=cfg.get("dhan_exchange_segment", "NSE_EQ"),
        use_super_order=bool(cfg.get("dhan_use_super_order", True)),
        trailing_jump=req.trailing_jump,
    )
    if live_res.get("ok"):
        log_activity("BROKER", f"DHAN LIVE ORDER SENT: {req.side.upper()} {req.quantity} {sym} via {live_res.get('endpoint')}", level="success", symbol=sym)
        fire_alert("LIVE_ORDER", f"DHAN LIVE {req.side.upper()} {req.quantity} {sym} submitted!", symbol=sym, tone="signal")
    else:
        log_activity("BROKER", f"DHAN LIVE ORDER FAILED ({sym}): {live_res.get('error')}", level="error", symbol=sym)
    return live_res


@app.post("/api/paper/close")
def api_close_paper_position(req: ClosePositionRequest) -> Dict[str, Any]:
    paper = get_paper_summary()
    pos = next((p for p in paper["open_positions"] if p["position_id"] == req.position_id), None)
    if not pos:
        raise HTTPException(status_code=404, detail="Open position not found.")
    exit_px = req.exit_price
    if not exit_px:
        prices = fetch_latest_prices([pos["symbol"]])
        exit_px = prices.get(pos["symbol"], pos["current_price"])
    return close_paper_position(req.position_id, float(exit_px), reason=req.reason)


@app.post("/api/paper/refresh")
def api_refresh_paper_positions() -> Dict[str, Any]:
    paper = get_paper_summary()
    syms = [p["symbol"] for p in paper["open_positions"]]
    events = []
    if syms:
        prices = fetch_latest_prices(syms)
        _, events = mark_to_market_and_check_exits(prices, force_flat_by=False)
    return {"ok": True, "events": events, "paper": get_paper_summary()}


@app.post("/api/paper/reset")
def api_reset_paper(req: ResetPaperRequest) -> Dict[str, Any]:
    return {"ok": True, "paper": reset_paper_account(req.starting_capital)}


@app.get("/api/paper/summary")
def api_paper_summary() -> Dict[str, Any]:
    return get_paper_summary()


# ----------------------------------------------------------------------
# Skills 2, 9, 10, 11: News, Alerts, Analyst, Deals Tracker
# ----------------------------------------------------------------------
@app.get("/api/news/{symbol}")
def api_news(symbol: str, limit: int = 12) -> Dict[str, Any]:
    return fetch_symbol_news(symbol, limit=limit)


@app.get("/api/analyst/{symbol}")
def api_analyst(symbol: str) -> Dict[str, Any]:
    return analyze_fundamentals(symbol)


@app.get("/api/deals")
def api_deals(symbol: Optional[str] = None) -> Dict[str, Any]:
    return get_smart_money_tracker(symbol)


@app.get("/api/alerts")
def api_alerts() -> Dict[str, Any]:
    return get_alerts_overview()


@app.post("/api/alerts")
def api_create_alert(req: AlertCreateRequest) -> Dict[str, Any]:
    alert = add_price_alert(req.symbol, req.condition, req.price, req.note)
    return {"ok": True, "alert": alert, "overview": get_alerts_overview()}


@app.delete("/api/alerts/{alert_id}")
def api_delete_alert(alert_id: str) -> Dict[str, Any]:
    deleted = delete_price_alert(alert_id)
    return {"ok": deleted, "overview": get_alerts_overview()}


@app.get("/api/activity")
def api_activity(limit: int = 80) -> Dict[str, Any]:
    return {"items": get_activity(limit=limit)}


# ----------------------------------------------------------------------
# Static Frontend Serving
# ----------------------------------------------------------------------
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return {"message": "BharatTrader API running. Frontend not found yet."}
    return FileResponse(str(index_path))
