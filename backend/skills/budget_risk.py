"""Skills 6 & 7: /trader-budget & /trader-risk — INR Position Sizer & Guardrail Manager."""

from __future__ import annotations

import math
from typing import Any, Dict, List

from backend.broker.dhan_client import DhanClient
from backend.config import (
    calculate_intraday_charges,
    get_market_status,
    load_config,
    normalize_symbol,
)
from backend.storage import get_paper_state, get_today_stats


def size_trade_budget(
    symbol: str,
    exit_plan: Dict[str, Any],
    cfg: Dict[str, Any] | None = None,
    override_max_loss: float | None = None,
) -> Dict[str, Any]:
    """Skill 6: /trader-budget — Size shares to max ₹ loss per trade and build bracket ticket."""
    cfg = cfg or load_config()
    sym = normalize_symbol(symbol)
    entry = float(exit_plan["entry_price"])
    stop = float(exit_plan["stop_price"])
    target = float(exit_plan["target_price"])
    side = exit_plan.get("side", "BUY").upper()
    risk_per_share = max(0.05, float(exit_plan["risk_per_share"]))
    reward_per_share = float(exit_plan["reward_per_share"])

    max_loss_inr = float(override_max_loss if override_max_loss is not None else cfg.get("max_loss_per_trade_inr", 1000.0))
    budget_inr = float(cfg.get("budget_inr", 100000.0))
    max_cap_per_trade = float(cfg.get("max_capital_per_trade_inr", budget_inr * 0.5))
    leverage = float(cfg.get("intraday_leverage", 1.0)) if cfg.get("allow_margin") else 1.0

    qty_by_risk = int(math.floor(max_loss_inr / risk_per_share))
    max_notional = max_cap_per_trade * leverage
    qty_by_capital = int(math.floor(max_notional / max(1.0, entry)))
    quantity = max(0, min(qty_by_risk, qty_by_capital))

    notional_value = round(quantity * entry, 2)
    margin_required = round(notional_value / max(1.0, leverage), 2)
    actual_loss_at_stop = round(quantity * risk_per_share, 2)
    expected_profit_at_target = round(quantity * reward_per_share, 2)

    charges_target = calculate_intraday_charges(entry, target, quantity, side=side)
    charges_stop = calculate_intraday_charges(entry, stop, quantity, side=side)

    dhan = DhanClient()
    sec_id = dhan.resolve_security_id(sym)
    dhan_preview = dhan.build_order_payload(
        symbol=sym,
        side=side,
        quantity=max(1, quantity),
        entry_price=entry,
        stop_price=stop,
        target_price=target,
        order_type="LIMIT",
        product_type=cfg.get("dhan_product_type", "INTRADAY"),
        exchange_segment=cfg.get("dhan_exchange_segment", "NSE_EQ"),
        use_super_order=bool(cfg.get("dhan_use_super_order", True)),
    )

    capped_by = "risk" if qty_by_risk <= qty_by_capital else "capital"
    return {
        "symbol": sym,
        "security_id": sec_id,
        "side": side,
        "quantity": quantity,
        "qty_by_risk": qty_by_risk,
        "qty_by_capital": qty_by_capital,
        "capped_by": capped_by,
        "entry_price": entry,
        "stop_price": stop,
        "target_price": target,
        "risk_per_share": risk_per_share,
        "reward_per_share": reward_per_share,
        "reward_to_risk": exit_plan.get("reward_to_risk", 0.0),
        "max_loss_limit_inr": round(max_loss_inr, 2),
        "loss_at_stop_inr": actual_loss_at_stop,
        "profit_at_target_inr": expected_profit_at_target,
        "notional_value_inr": notional_value,
        "margin_required_inr": margin_required,
        "leverage": leverage,
        "charges_at_target": charges_target,
        "charges_at_stop": charges_stop,
        "net_profit_at_target_inr": round(expected_profit_at_target - charges_target["total"], 2),
        "net_loss_at_stop_inr": round(-(actual_loss_at_stop + charges_stop["total"]), 2),
        "flat_by": exit_plan.get("flat_by", cfg.get("flat_by", "15:15")),
        "dhan_order_preview": dhan_preview,
    }


def evaluate_risk_guards(
    symbol: str,
    exit_plan: Dict[str, Any],
    budget_plan: Dict[str, Any],
    cfg: Dict[str, Any] | None = None,
    ignore_market_window: bool = False,
) -> Dict[str, Any]:
    """Skill 7: /trader-risk — Checks EVERY order against config limits. Returns PASS or BLOCK."""
    cfg = cfg or load_config()
    sym = normalize_symbol(symbol)
    paper_state = get_paper_state()
    stats = get_today_stats(paper_state)
    mkt = get_market_status(cfg)

    checks: List[Dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str, severity: str = "hard"):
        checks.append({"rule": name, "passed": bool(passed), "detail": detail, "severity": severity})

    # 1. Valid plan geometry
    add(
        "Exit Plan Geometry",
        bool(exit_plan.get("valid", False)),
        "Entry / Stop / Target geometry valid." if exit_plan.get("valid") else "; ".join(exit_plan.get("errors", ["Invalid geometry"])),
    )

    # 2. Quantity >= 1
    qty = int(budget_plan.get("quantity", 0))
    add(
        "Position Size",
        qty >= 1,
        f"{qty} share(s) (₹{budget_plan.get('notional_value_inr', 0):,.2f} notional)." if qty >= 1 else "Qty is 0 — increase max loss or capital limit, or pick a lower-priced stock.",
    )

    # 3. Max loss per trade
    loss_stop = float(budget_plan.get("loss_at_stop_inr", 0.0))
    max_loss_lim = float(cfg.get("max_loss_per_trade_inr", 1000.0))
    add(
        "Max Loss / Trade",
        loss_stop <= max_loss_lim * 1.001,
        f"₹{loss_stop:,.2f} risk vs ₹{max_loss_lim:,.2f} limit.",
    )

    # 4. Daily loss limit
    daily_loss_lim = float(cfg.get("max_daily_loss_inr", 3000.0))
    current_loss = abs(min(0.0, float(stats["total_pnl_today"])))
    add(
        "Daily Loss Limit",
        (current_loss + loss_stop) <= daily_loss_lim,
        f"Today loss ₹{current_loss:,.2f} + new risk ₹{loss_stop:,.2f} vs ₹{daily_loss_lim:,.2f} cap.",
    )

    # 5. Max trades per day
    trades_today = int(stats["trades_today"])
    max_trades = int(cfg.get("max_trades_per_day", 3))
    add(
        "Trades Per Day",
        trades_today < max_trades,
        f"{trades_today} / {max_trades} entries used today.",
    )

    # 6. Reward to risk
    rr = float(exit_plan.get("reward_to_risk", 0.0))
    min_rr = float(cfg.get("min_reward_to_risk", 1.0))
    add(
        "Reward : Risk",
        rr >= min_rr,
        f"{rr:.2f}R vs minimum {min_rr:.2f}R.",
    )

    # 7. Short selling guard
    side = exit_plan.get("side", "BUY").upper()
    allow_short = bool(cfg.get("allow_short", False))
    add(
        "Short Selling Guard",
        side != "SELL" or allow_short,
        "Long trade allowed." if side == "BUY" else ("Shorting enabled in config." if allow_short else "Shorting is OFF in config (allow_short: false)."),
    )

    # 8. Entry Window (IST) — soft warning in paper rehearsal mode if market closed
    is_paper = bool(cfg.get("paper", True))
    in_win = bool(mkt.get("in_entry_window", False))
    if ignore_market_window and is_paper:
        add(
            "IST Entry Window",
            True,
            f"Paper rehearsal override active (current: {mkt['label']}; live window {mkt['no_entries_before']}–{mkt['no_entries_after']} IST).",
            severity="soft",
        )
    else:
        add(
            "IST Entry Window",
            in_win or is_paper,
            f"In window ({mkt['no_entries_before']}–{mkt['no_entries_after']} IST)."
            if in_win
            else (
                f"Outside live window ({mkt['label']}) — allowed for PAPER testing only."
                if is_paper
                else f"Blocked outside IST window: {mkt['label']}."
            ),
            severity="soft" if is_paper else "hard",
        )

    # 9. Duplicate open position check
    open_syms = [p["symbol"] for p in paper_state.get("positions", []) if p.get("status") == "OPEN"]
    add(
        "No Duplicate Position",
        sym not in open_syms,
        f"No open position in {sym}." if sym not in open_syms else f"Already holding an open position in {sym}.",
    )

    # 10. Paper capital availability
    if is_paper:
        avail_cash = float(paper_state.get("cash", cfg.get("budget_inr", 100000.0)))
        need_margin = float(budget_plan.get("margin_required_inr", 0.0))
        add(
            "Available Paper Cash",
            avail_cash >= need_margin,
            f"Need ₹{need_margin:,.2f} vs ₹{avail_cash:,.2f} available.",
        )

    # 11. Dhan securityId check (hard only for LIVE mode)
    sec_id = budget_plan.get("security_id", "")
    add(
        "Dhan Security ID",
        bool(sec_id) or is_paper,
        f"Mapped to NSE_EQ securityId {sec_id}." if sec_id else "Missing Dhan securityId (run Sync Scrip Master before live trading).",
        severity="soft" if is_paper else "hard",
    )

    blocking = [c for c in checks if not c["passed"] and c["severity"] == "hard"]
    warnings = [c for c in checks if not c["passed"] and c["severity"] == "soft"]
    verdict = "PASS" if len(blocking) == 0 else "BLOCK"

    return {
        "verdict": verdict,
        "can_execute": verdict == "PASS",
        "mode": "PAPER" if is_paper else "DHAN_LIVE",
        "blocking_reasons": [f"{c['rule']}: {c['detail']}" for c in blocking],
        "warnings": [f"{c['rule']}: {c['detail']}" for c in warnings],
        "checks": checks,
    }
