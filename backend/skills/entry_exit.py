"""Skills 3 & 4: /trader-entry & /trader-exit — Entry Timer and Exit Planner.

Watches 5-minute NSE bars, detects the exact opening-range breakout bar,
computes valid stop-loss and target levels rounded to ₹0.05 tick size,
and refuses nonsensical plans.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from backend.config import load_config, round_tick


def _or_end_time(or_minutes: int) -> str:
    total = 9 * 60 + 15 + int(or_minutes)
    return f"{total // 60:02d}:{total % 60:02d}"


def _calc_atr(bars: List[Dict[str, Any]], period: int = 10) -> float:
    if len(bars) < 2:
        return 0.0
    trs = []
    for i in range(1, len(bars)):
        h = bars[i]["high"]
        l = bars[i]["low"]
        pc = bars[i - 1]["close"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    return float(np.mean(trs[-period:]))


def plan_entry(
    symbol: str,
    session_bars: List[Dict[str, Any]],
    or_minutes: int = 30,
    side_preference: str = "AUTO",
) -> Dict[str, Any]:
    """Skill 3: /trader-entry — Detect ORB bar on 5-minute bars."""
    cfg = load_config()
    if not session_bars:
        return {"ok": False, "triggered": False, "reason": "No 5-minute bars available for this session."}

    or_end = _or_end_time(or_minutes)
    or_bars = [b for b in session_bars if b["time"] < or_end]
    post_bars = [b for b in session_bars if b["time"] >= or_end and b["time"] <= cfg.get("no_entries_after", "14:45")]
    if not or_bars:
        or_bars = session_bars[: max(1, or_minutes // 5)]
        post_bars = session_bars[len(or_bars) :]

    or_high = round_tick(max(b["high"] for b in or_bars))
    or_low = round_tick(min(b["low"] for b in or_bars))
    or_mid = round_tick((or_high + or_low) / 2.0)
    or_range = round(or_high - or_low, 2)
    ltp = session_bars[-1]["close"]
    vwap = session_bars[-1].get("vwap", ltp)

    long_bar = next((b for b in post_bars if b["close"] > or_high), None)
    short_bar = next((b for b in post_bars if b["close"] < or_low), None)

    pref = side_preference.upper()
    allow_short = bool(cfg.get("allow_short", False))

    chosen_bar = None
    side = "BUY"
    triggered = False
    reason = ""

    if pref == "SELL" and short_bar and allow_short:
        chosen_bar = short_bar
        side = "SELL"
        triggered = True
        reason = f"First 5-min close below opening range low (₹{or_low:,.2f}) at {short_bar['time']} IST."
    elif long_bar and (pref in ("AUTO", "BUY") or not short_bar or long_bar["ts"] <= short_bar["ts"]):
        chosen_bar = long_bar
        side = "BUY"
        triggered = True
        reason = f"First 5-min close above opening range high (₹{or_high:,.2f}) at {long_bar['time']} IST."
    elif short_bar and allow_short:
        chosen_bar = short_bar
        side = "SELL"
        triggered = True
        reason = f"First 5-min close below opening range low (₹{or_low:,.2f}) at {short_bar['time']} IST."
    elif short_bar and not allow_short:
        side = "BUY"
        triggered = False
        reason = f"Short breakdown occurred at {short_bar['time']} IST, but shorting is disabled in config. Planning hypothetical BUY above OR high ₹{or_high:,.2f}."
    else:
        side = "BUY"
        triggered = False
        reason = f"No 5-min bar closed outside OR (₹{or_low:,.2f}–₹{or_high:,.2f}). Planned entry set at OR breakout ₹{or_high:,.2f} (latest LTP ₹{ltp:,.2f})."

    entry_price = round_tick(chosen_bar["close"] if chosen_bar else max(ltp, or_high))
    entry_time = chosen_bar["time"] if chosen_bar else session_bars[-1]["time"]
    entry_bar_index = next((i for i, b in enumerate(session_bars) if b["time"] == entry_time), len(session_bars) - 1)

    return {
        "ok": True,
        "symbol": symbol,
        "session_date": session_bars[-1]["date"],
        "side": side,
        "setup": "ORB_LONG" if side == "BUY" else "ORB_SHORT",
        "triggered": triggered,
        "entry_price": entry_price,
        "entry_time": entry_time,
        "entry_bar_index": entry_bar_index,
        "ltp": ltp,
        "vwap": vwap,
        "or_start": or_bars[0]["time"],
        "or_end": or_end,
        "or_high": or_high,
        "or_low": or_low,
        "or_mid": or_mid,
        "or_range": or_range,
        "reason": reason,
        "atr_5m": round(_calc_atr(session_bars), 2),
    }


def plan_exit(
    entry_plan: Dict[str, Any],
    stop_mode: str = "or-mid",
    target_r: float = 1.5,
    custom_stop: float | None = None,
    custom_target: float | None = None,
    flat_by: str | None = None,
) -> Dict[str, Any]:
    """Skill 4: /trader-exit — Sets stop-loss and target before entry and validates geometry."""
    cfg = load_config()
    side = entry_plan.get("side", "BUY").upper()
    entry = float(entry_plan["entry_price"])
    or_high = float(entry_plan["or_high"])
    or_low = float(entry_plan["or_low"])
    or_mid = float(entry_plan["or_mid"])
    atr = float(entry_plan.get("atr_5m", max(entry * 0.004, 1.0)))
    flat_by = flat_by or cfg.get("flat_by", "15:15")

    mode = (stop_mode or "or-mid").lower()
    if custom_stop is not None and custom_stop > 0:
        stop = round_tick(custom_stop)
        mode_label = "custom"
    elif mode == "or-mid":
        stop = round_tick(or_mid)
        mode_label = "Opening Range Midpoint"
    elif mode in ("or-bound", "or-low", "or-high"):
        stop = round_tick(or_low if side == "BUY" else or_high)
        mode_label = "Opening Range Low" if side == "BUY" else "Opening Range High"
    elif mode == "atr":
        stop = round_tick(entry - 1.5 * atr if side == "BUY" else entry + 1.5 * atr)
        mode_label = "1.5× Intraday ATR"
    elif mode == "pct":
        stop = round_tick(entry * (0.992 if side == "BUY" else 1.008))
        mode_label = "0.8% Stop"
    else:
        stop = round_tick(or_mid)
        mode_label = "Opening Range Midpoint"

    # Guarantee valid direction if OR-mid happened to land wrong side of entry
    errors: List[str] = []
    if side == "BUY" and stop >= entry:
        if custom_stop is not None:
            errors.append(f"Invalid long stop ₹{stop:,.2f}: must be below entry ₹{entry:,.2f}.")
        else:
            stop = round_tick(entry - max(atr * 1.2, entry * 0.005))
            mode_label += " (adjusted below entry)"
    elif side == "SELL" and stop <= entry:
        if custom_stop is not None:
            errors.append(f"Invalid short stop ₹{stop:,.2f}: must be above entry ₹{entry:,.2f}.")
        else:
            stop = round_tick(entry + max(atr * 1.2, entry * 0.005))
            mode_label += " (adjusted above entry)"

    risk_per_share = round(abs(entry - stop), 2)
    if risk_per_share < 0.1:
        errors.append("Risk per share is too tiny (< ₹0.10). Refusing nonsensical plan.")

    if custom_target is not None and custom_target > 0:
        target = round_tick(custom_target)
    else:
        rr = max(0.5, float(target_r))
        target = round_tick(entry + risk_per_share * rr if side == "BUY" else entry - risk_per_share * rr)

    reward_per_share = round(abs(target - entry), 2)
    if side == "BUY" and target <= entry:
        errors.append(f"Invalid long target ₹{target:,.2f}: must be above entry ₹{entry:,.2f}.")
    elif side == "SELL" and target >= entry:
        errors.append(f"Invalid short target ₹{target:,.2f}: must be below entry ₹{entry:,.2f}.")

    actual_rr = round(reward_per_share / risk_per_share, 2) if risk_per_share > 0 else 0.0
    if actual_rr < float(cfg.get("min_reward_to_risk", 1.0)):
        errors.append(f"Reward-to-risk {actual_rr:.2f}R is below minimum {cfg.get('min_reward_to_risk', 1.0)}R.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "side": side,
        "entry_price": entry,
        "stop_price": stop,
        "stop_mode": mode,
        "stop_label": mode_label,
        "target_price": target,
        "risk_per_share": risk_per_share,
        "reward_per_share": reward_per_share,
        "reward_to_risk": actual_rr,
        "risk_pct": round((risk_per_share / entry) * 100, 2) if entry else 0.0,
        "target_pct": round((reward_per_share / entry) * 100, 2) if entry else 0.0,
        "flat_by": flat_by,
    }
