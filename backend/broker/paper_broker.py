"""Paper Trading Broker Engine — default safe execution simulator for NSE intraday.

Tracks cash, bracket orders (Entry + Stop + Target + 15:15 flat-by), open positions,
realized/unrealized P&L, Dhan MIS statutory charges, and equity curve.
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Tuple

from backend.config import (
    calculate_intraday_charges,
    load_config,
    normalize_symbol,
    now_ist,
    round_tick,
)
from backend.storage import (
    get_paper_state,
    get_today_stats,
    log_activity,
    save_paper_state,
)


def _append_equity_point(state: Dict[str, Any]) -> None:
    open_unreal = sum(float(p.get("unrealized_pnl", 0.0)) for p in state.get("positions", []) if p.get("status") == "OPEN")
    equity = round(float(state.get("starting_capital", 100000.0)) + float(state.get("realized_pnl", 0.0)) + open_unreal, 2)
    curve: List[Dict[str, Any]] = state.setdefault("equity_curve", [])
    ts = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    if curve and curve[-1].get("timestamp") == ts:
        curve[-1]["equity"] = equity
        curve[-1]["realized_pnl"] = round(float(state.get("realized_pnl", 0.0)), 2)
    else:
        curve.append(
            {
                "timestamp": ts,
                "label": now_ist().strftime("%H:%M"),
                "equity": equity,
                "realized_pnl": round(float(state.get("realized_pnl", 0.0)), 2),
                "unrealized_pnl": round(open_unreal, 2),
            }
        )
    if len(curve) > 300:
        state["equity_curve"] = curve[-300:]


def reset_paper_account(starting_capital: float | None = None) -> Dict[str, Any]:
    cfg = load_config()
    cap = float(starting_capital if starting_capital is not None else cfg.get("budget_inr", 100000.0))
    state = {
        "starting_capital": round(cap, 2),
        "cash": round(cap, 2),
        "realized_pnl": 0.0,
        "total_charges": 0.0,
        "orders": [],
        "positions": [],
        "trades": [],
        "equity_curve": [
            {
                "timestamp": now_ist().strftime("%Y-%m-%d %H:%M:%S"),
                "label": now_ist().strftime("%H:%M"),
                "equity": round(cap, 2),
                "realized_pnl": 0.0,
                "unrealized_pnl": 0.0,
            }
        ],
    }
    save_paper_state(state)
    log_activity("BROKER", f"Paper account reset with ₹{cap:,.2f} capital.", level="info")
    return get_paper_summary()


def place_paper_bracket_order(
    symbol: str,
    side: str,
    quantity: int,
    entry_price: float,
    stop_price: float,
    target_price: float,
    setup: str = "ORB",
    verdict: str = "",
    timemachine_summary: Dict[str, Any] | None = None,
    notes: str = "",
) -> Dict[str, Any]:
    cfg = load_config()
    sym = normalize_symbol(symbol)
    side = side.upper()
    qty = int(quantity)
    slip_bps = float(cfg.get("slippage_bps", 3)) / 10000.0
    fill_price = round_tick(entry_price * (1.0 + slip_bps if side == "BUY" else 1.0 - slip_bps))
    stop_p = round_tick(stop_price)
    target_p = round_tick(target_price)
    leverage = float(cfg.get("intraday_leverage", 1.0)) if cfg.get("allow_margin") else 1.0
    margin_required = round((fill_price * qty) / max(1.0, leverage), 2)

    state = get_paper_state()
    if not state.get("equity_curve"):
        state["starting_capital"] = float(cfg.get("budget_inr", 100000.0))
        state["cash"] = float(cfg.get("budget_inr", 100000.0))
        _append_equity_point(state)

    if margin_required > float(state.get("cash", 0.0)):
        return {
            "ok": False,
            "error": f"Insufficient paper cash (need ₹{margin_required:,.2f}, available ₹{state.get('cash', 0):,.2f}).",
        }

    order_id = f"PPR-{uuid.uuid4().hex[:8].upper()}"
    pos_id = f"POS-{uuid.uuid4().hex[:8].upper()}"
    ts = now_ist().strftime("%Y-%m-%d %H:%M:%S")
    risk_per_share = abs(fill_price - stop_p)
    max_loss = round(risk_per_share * qty, 2)
    est_profit = round(abs(target_p - fill_price) * qty, 2)

    order = {
        "order_id": order_id,
        "position_id": pos_id,
        "mode": "PAPER",
        "purpose": "ENTRY",
        "symbol": sym,
        "side": side,
        "quantity": qty,
        "order_type": "BRACKET_SUPER",
        "product_type": cfg.get("dhan_product_type", "INTRADAY"),
        "requested_price": round_tick(entry_price),
        "fill_price": fill_price,
        "stop_price": stop_p,
        "target_price": target_p,
        "setup": setup,
        "status": "OPEN",
        "max_loss_inr": max_loss,
        "est_profit_inr": est_profit,
        "margin_used": margin_required,
        "created_at": ts,
        "notes": notes,
    }

    position = {
        "position_id": pos_id,
        "order_id": order_id,
        "mode": "PAPER",
        "symbol": sym,
        "side": side,
        "quantity": qty,
        "entry_price": fill_price,
        "current_price": fill_price,
        "stop_price": stop_p,
        "target_price": target_p,
        "risk_per_share": round(risk_per_share, 2),
        "max_loss_inr": max_loss,
        "est_profit_inr": est_profit,
        "margin_used": margin_required,
        "unrealized_pnl": 0.0,
        "unrealized_pct": 0.0,
        "r_multiple": 0.0,
        "setup": setup,
        "verdict": verdict,
        "timemachine": timemachine_summary or {},
        "status": "OPEN",
        "entry_time": ts,
        "high_water": fill_price,
        "low_water": fill_price,
    }

    state["cash"] = round(float(state.get("cash", 0.0)) - margin_required, 2)
    state.setdefault("orders", []).insert(0, order)
    state.setdefault("positions", []).insert(0, position)
    _append_equity_point(state)
    save_paper_state(state)

    log_activity(
        "BROKER",
        f"PAPER {side} {qty} {sym} @ ₹{fill_price:,.2f} | SL ₹{stop_p:,.2f} | TGT ₹{target_p:,.2f} (Max risk ₹{max_loss:,.0f})",
        level="success",
        symbol=sym,
        meta={"order_id": order_id, "position_id": pos_id},
    )
    return {"ok": True, "order": order, "position": position, "mode": "PAPER"}


def close_paper_position(position_id: str, exit_price: float, reason: str = "MANUAL") -> Dict[str, Any]:
    state = get_paper_state()
    pos = next((p for p in state.get("positions", []) if p.get("position_id") == position_id and p.get("status") == "OPEN"), None)
    if not pos:
        return {"ok": False, "error": f"Open position {position_id} not found."}

    cfg = load_config()
    slip_bps = float(cfg.get("slippage_bps", 3)) / 10000.0
    side = pos["side"]
    # For target/limit exit assume minimal slippage, for stop/manual apply slight slippage
    if reason == "TARGET":
        exec_exit = round_tick(exit_price)
    else:
        exec_exit = round_tick(exit_price * (1.0 - slip_bps if side == "BUY" else 1.0 + slip_bps))

    qty = int(pos["quantity"])
    entry = float(pos["entry_price"])
    gross_pnl = (exec_exit - entry) * qty if side == "BUY" else (entry - exec_exit) * qty
    charges = calculate_intraday_charges(entry, exec_exit, qty, side=side)
    net_pnl = gross_pnl - charges["total"]
    risk = float(pos.get("max_loss_inr") or 1.0)
    r_mult = round(net_pnl / risk, 2) if risk > 0 else 0.0
    ts = now_ist().strftime("%Y-%m-%d %H:%M:%S")

    pos["status"] = "CLOSED"
    pos["current_price"] = exec_exit
    pos["exit_price"] = exec_exit
    pos["exit_time"] = ts
    pos["exit_reason"] = reason
    pos["gross_pnl"] = round(gross_pnl, 2)
    pos["charges"] = charges["total"]
    pos["net_pnl"] = round(net_pnl, 2)
    pos["r_multiple"] = r_mult
    pos["unrealized_pnl"] = 0.0

    # Mark matching entry order closed
    for o in state.get("orders", []):
        if o.get("order_id") == pos.get("order_id"):
            o["status"] = "CLOSED"
            o["exit_price"] = exec_exit
            o["exit_reason"] = reason

    exit_order = {
        "order_id": f"EXT-{uuid.uuid4().hex[:8].upper()}",
        "position_id": position_id,
        "mode": "PAPER",
        "purpose": "EXIT",
        "symbol": pos["symbol"],
        "side": "SELL" if side == "BUY" else "BUY",
        "quantity": qty,
        "order_type": reason,
        "product_type": cfg.get("dhan_product_type", "INTRADAY"),
        "requested_price": round_tick(exit_price),
        "fill_price": exec_exit,
        "status": "COMPLETE",
        "created_at": ts,
        "notes": f"Closed via {reason}",
    }
    state.setdefault("orders", []).insert(0, exit_order)

    trade = {
        "trade_id": f"TRD-{uuid.uuid4().hex[:8].upper()}",
        "position_id": position_id,
        "mode": "PAPER",
        "symbol": pos["symbol"],
        "side": side,
        "quantity": qty,
        "setup": pos.get("setup", "ORB"),
        "entry_price": entry,
        "exit_price": exec_exit,
        "stop_price": pos["stop_price"],
        "target_price": pos["target_price"],
        "entry_time": pos["entry_time"],
        "exit_time": ts,
        "exit_reason": reason,
        "gross_pnl": round(gross_pnl, 2),
        "charges": charges["total"],
        "charges_breakdown": charges,
        "net_pnl": round(net_pnl, 2),
        "r_multiple": r_mult,
        "return_pct": round((gross_pnl / max(1.0, entry * qty)) * 100, 2),
    }
    state.setdefault("trades", []).insert(0, trade)
    state["cash"] = round(float(state.get("cash", 0.0)) + float(pos.get("margin_used", 0.0)) + net_pnl, 2)
    state["realized_pnl"] = round(float(state.get("realized_pnl", 0.0)) + net_pnl, 2)
    state["total_charges"] = round(float(state.get("total_charges", 0.0)) + charges["total"], 2)
    _append_equity_point(state)
    save_paper_state(state)

    level = "success" if net_pnl > 0 else "warn"
    sign = "+" if net_pnl >= 0 else ""
    log_activity(
        "BROKER",
        f"Closed {pos['symbol']} ({reason}) @ ₹{exec_exit:,.2f} | Net P&L: {sign}₹{net_pnl:,.2f} ({r_mult:+.2f}R, charges ₹{charges['total']:.2f})",
        level=level,
        symbol=pos["symbol"],
        meta={"trade_id": trade["trade_id"], "reason": reason},
    )
    return {"ok": True, "trade": trade, "position": pos}


def mark_to_market_and_check_exits(prices: Dict[str, float], force_flat_by: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Update open paper positions against latest LTP and trigger Stop / Target / Flat-by exits."""
    state = get_paper_state()
    open_positions = [p for p in state.get("positions", []) if p.get("status") == "OPEN"]
    if not open_positions:
        return [], []

    to_close: List[Tuple[str, float, str]] = []
    events: List[Dict[str, Any]] = []
    changed = False

    for pos in open_positions:
        sym = pos["symbol"]
        ltp = prices.get(sym)
        if ltp is None or ltp <= 0:
            continue
        ltp = round_tick(ltp)
        side = pos["side"]
        qty = int(pos["quantity"])
        entry = float(pos["entry_price"])
        stop_p = float(pos["stop_price"])
        target_p = float(pos["target_price"])
        risk = float(pos.get("max_loss_inr") or 1.0)

        unreal = (ltp - entry) * qty if side == "BUY" else (entry - ltp) * qty
        pos["current_price"] = ltp
        pos["unrealized_pnl"] = round(unreal, 2)
        pos["unrealized_pct"] = round((unreal / max(1.0, entry * qty)) * 100, 2)
        pos["r_multiple"] = round(unreal / max(1.0, risk), 2)
        pos["high_water"] = max(float(pos.get("high_water", ltp)), ltp)
        pos["low_water"] = min(float(pos.get("low_water", ltp)), ltp)
        changed = True

        if force_flat_by:
            to_close.append((pos["position_id"], ltp, "FLAT_BY_1515"))
        elif side == "BUY":
            if ltp <= stop_p:
                to_close.append((pos["position_id"], stop_p, "STOP"))
            elif ltp >= target_p:
                to_close.append((pos["position_id"], target_p, "TARGET"))
        else:
            if ltp >= stop_p:
                to_close.append((pos["position_id"], stop_p, "STOP"))
            elif ltp <= target_p:
                to_close.append((pos["position_id"], target_p, "TARGET"))

    if changed:
        _append_equity_point(state)
        save_paper_state(state)

    for pos_id, px, reason in to_close:
        res = close_paper_position(pos_id, px, reason=reason)
        if res.get("ok"):
            events.append({"type": reason, "trade": res["trade"]})

    updated_state = get_paper_state()
    still_open = [p for p in updated_state.get("positions", []) if p.get("status") == "OPEN"]
    return still_open, events


def get_paper_summary() -> Dict[str, Any]:
    state = get_paper_state()
    stats = get_today_stats(state)
    trades = state.get("trades", [])
    wins = [float(t["net_pnl"]) for t in trades if float(t.get("net_pnl", 0)) > 0]
    losses = [abs(float(t["net_pnl"])) for t in trades if float(t.get("net_pnl", 0)) <= 0]
    total_trades = len(trades)
    win_rate = round((len(wins) / total_trades) * 100, 1) if total_trades > 0 else 0.0
    profit_factor = round(sum(wins) / sum(losses), 2) if sum(losses) > 0 else (99.0 if wins else 0.0)
    avg_win = round(sum(wins) / len(wins), 2) if wins else 0.0
    avg_loss = round(sum(losses) / len(losses), 2) if losses else 0.0

    # Max drawdown from equity curve
    peak = float(state.get("starting_capital", 100000.0))
    max_dd = 0.0
    for pt in state.get("equity_curve", []):
        eq = float(pt.get("equity", peak))
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd

    open_positions = [p for p in state.get("positions", []) if p.get("status") == "OPEN"]
    used_margin = sum(float(p.get("margin_used", 0.0)) for p in open_positions)
    equity = round(
        float(state.get("starting_capital", 100000.0))
        + float(state.get("realized_pnl", 0.0))
        + stats["unrealized_pnl"],
        2,
    )

    return {
        "mode": "PAPER",
        "starting_capital": round(float(state.get("starting_capital", 100000.0)), 2),
        "cash": round(float(state.get("cash", 0.0)), 2),
        "used_margin": round(used_margin, 2),
        "equity": equity,
        "stats": stats,
        "metrics": {
            "total_trades": total_trades,
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "max_drawdown": round(max_dd, 2),
        },
        "open_positions": open_positions,
        "positions": state.get("positions", [])[:100],
        "orders": state.get("orders", [])[:150],
        "trades": trades[:150],
        "equity_curve": state.get("equity_curve", [])[-120:],
    }
