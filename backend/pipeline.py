"""End-to-end 8-step Trade Pipeline Orchestrator (mirrors page 9 of the PDF).

1. /trader-scanner    -> chart setup & opening range context
2. /trader-news       -> headlines & earnings/regulatory warning
3. /trader-entry      -> first 5-min close outside opening range
4. /trader-exit       -> stop-loss, target, reward:risk, 15:15 flat-by
5. /trader-timemachine -> 10,000 Monte Carlo replays + 60-session history
6. /trader-budget     -> INR position sizing + Dhan MIS charge estimate
7. /trader-risk       -> rule-by-rule PASS / BLOCK verdict
8. /trader-broker     -> ready-to-confirm DhanHQ / Paper order ticket
"""

from __future__ import annotations

from typing import Any, Dict

from backend.config import load_config, normalize_symbol, now_ist
from backend.data.market_data import fetch_intraday_bars, get_session_bars
from backend.skills.budget_risk import evaluate_risk_guards, size_trade_budget
from backend.skills.entry_exit import plan_entry, plan_exit
from backend.skills.news_monitor import fetch_symbol_news
from backend.skills.timemachine import run_time_machine
from backend.storage import log_activity, save_pipeline_state


def build_trade_pipeline(
    symbol: str,
    stop_mode: str | None = None,
    target_r: float | None = None,
    or_minutes: int | None = None,
    side_preference: str = "AUTO",
    custom_stop: float | None = None,
    custom_target: float | None = None,
    override_max_loss: float | None = None,
    replays: int | None = None,
    seed: int | None = None,
    include_news: bool = True,
    ignore_market_window: bool = False,
) -> Dict[str, Any]:
    cfg = load_config()
    sym = normalize_symbol(symbol)
    or_mins = int(or_minutes if or_minutes is not None else cfg.get("opening_range_minutes", 30))
    stp_mode = stop_mode or cfg.get("default_stop_mode", "or-mid")
    tgt_r = float(target_r if target_r is not None else cfg.get("default_target_r", 1.5))
    tm_replays = int(replays if replays is not None else cfg.get("timemachine_replays", 10000))
    tm_seed = int(seed if seed is not None else cfg.get("timemachine_seed", 19))

    # Fetch 60d of 5-min bars for chart + 10,000-replay Time Machine
    intra = fetch_intraday_bars(sym, interval="5m", period="60d", ttl=120)
    all_bars = intra.get("bars", [])
    sess_date, sess_bars = get_session_bars(intra)

    # Step 2: News monitor (optional skip during quick re-sizing)
    if include_news:
        news = fetch_symbol_news(sym, limit=8)
    else:
        news = {"symbol": sym, "count": 0, "items": [], "warning": None, "sources": ["SKIPPED"]}

    # Step 3: Entry Timer
    entry = plan_entry(sym, sess_bars, or_minutes=or_mins, side_preference=side_preference)

    # Step 4: Exit Planner
    exit_plan = plan_exit(
        entry,
        stop_mode=stp_mode,
        target_r=tgt_r,
        custom_stop=custom_stop,
        custom_target=custom_target,
        flat_by=cfg.get("flat_by", "15:15"),
    )

    # Step 5: Time Machine (10,000 replays + historical session replay)
    tm = run_time_machine(
        symbol=sym,
        all_intraday_bars=all_bars,
        entry_price=exit_plan["entry_price"],
        stop_price=exit_plan["stop_price"],
        target_price=exit_plan["target_price"],
        side=exit_plan["side"],
        entry_time=entry.get("entry_time", "09:45"),
        flat_by=exit_plan["flat_by"],
        or_minutes=or_mins,
        target_r=tgt_r,
        stop_mode=stp_mode,
        replays=tm_replays,
        seed=tm_seed,
    )

    # Step 6: Budget / Position Sizer
    budget = size_trade_budget(sym, exit_plan, cfg=cfg, override_max_loss=override_max_loss)

    # Step 7: Risk Manager
    risk = evaluate_risk_guards(sym, exit_plan, budget, cfg=cfg, ignore_market_window=ignore_market_window)

    # Plain-words broker ticket (Step 8 preview)
    mode_label = "PAPER ACCOUNT" if cfg.get("paper", True) else "DHAN LIVE ACCOUNT"
    ticket_text = (
        f"[{mode_label}] {exit_plan['side']} {budget['quantity']} shares of {sym} (NSE_EQ · INTRADAY) "
        f"around ₹{exit_plan['entry_price']:,.2f} · Stop ₹{exit_plan['stop_price']:,.2f} "
        f"(risk ₹{budget['loss_at_stop_inr']:,.2f}) · Target ₹{exit_plan['target_price']:,.2f} "
        f"(est. gain ₹{budget['profit_at_target_inr']:,.2f}) · Flat by {exit_plan['flat_by']} IST."
    )

    result = {
        "generated_at": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "symbol": sym,
        "name": intra.get("name", sym),
        "sector": intra.get("sector", ""),
        "source": intra.get("source", "YAHOO_NSE"),
        "session_date": sess_date,
        "or_minutes": or_mins,
        "chart_bars": sess_bars,
        "steps": {
            "scanner": {
                "symbol": sym,
                "session_date": sess_date,
                "or_range": f"₹{entry['or_low']:,.2f} to ₹{entry['or_high']:,.2f}",
                "setup": entry["setup"],
                "triggered": entry["triggered"],
                "source": intra.get("source"),
            },
            "news": news,
            "entry": entry,
            "exit": exit_plan,
            "timemachine": tm,
            "budget": budget,
            "risk": risk,
            "broker": {
                "mode": "PAPER" if cfg.get("paper", True) else "DHAN_LIVE",
                "ticket_text": ticket_text,
                "requires_yes": True,
                "can_submit": risk["can_execute"],
                "dhan_preview": budget["dhan_order_preview"],
            },
        },
    }

    # Save compact snapshot to trader/pipeline.json (without huge bars array)
    save_pipeline_state(
        {
            "generated_at": result["generated_at"],
            "symbol": sym,
            "session_date": sess_date,
            "entry": entry,
            "exit": exit_plan,
            "budget": {k: v for k, v in budget.items() if k != "dhan_order_preview"},
            "risk": risk,
            "timemachine_summary": {
                "replays": tm["replays"],
                "target_first_pct": tm["target_first_pct"],
                "stop_first_pct": tm["stop_first_pct"],
                "still_open_pct": tm["still_open_pct"],
                "expected_r": tm["expected_r"],
                "verdict": tm["verdict"],
            },
        }
    )

    log_activity(
        "TIMEMACHINE",
        f"{sym}: {tm['replays']:,} replays → Target {tm['target_first_pct']}% | Stop {tm['stop_first_pct']}% | Open {tm['still_open_pct']}% | Verdict: {tm['verdict']} (Risk: {risk['verdict']})",
        level="signal" if risk["verdict"] == "PASS" else "warn",
        symbol=sym,
    )
    return result
