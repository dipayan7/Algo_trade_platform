"""Skill 9: /trader-alerts — Price & NSE Session Bell Alerts.

Rings once on:
- Stop-loss hit
- Target hit
- Opening Bell (09:15 IST)
- Entry Window Open (09:45 IST)
- Flat-By Warning (15:10 IST)
- Auto-Square-Off / Flat-By (15:15 IST)
- Market Close (15:30 IST)
- Custom user price alerts (ABOVE / BELOW)
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List

from backend.config import load_config, normalize_symbol, now_ist
from backend.storage import get_alerts_state, log_activity, save_alerts_state


def get_session_schedule() -> List[Dict[str, str]]:
    cfg = load_config()
    return [
        {"time": cfg.get("market_open", "09:15"), "key": "OPEN_BELL", "label": "NSE Opening Bell", "desc": "Opening range tracking starts"},
        {"time": cfg.get("no_entries_before", "09:45"), "key": "ENTRY_OPEN", "label": "Entry Window Open", "desc": "ORB entries allowed"},
        {"time": cfg.get("no_entries_after", "14:45"), "key": "ENTRY_CLOSE", "label": "Entry Cutoff", "desc": "No new intraday entries"},
        {"time": "15:10", "key": "FLAT_WARN", "label": "Flat-By Warning", "desc": "5 min before auto-square-off"},
        {"time": cfg.get("flat_by", "15:15"), "key": "FLAT_BY", "label": "Mandatory Flat-By", "desc": "Close open MIS trades before Dhan 15:20 auto square-off"},
        {"time": cfg.get("market_close", "15:30"), "key": "CLOSE_BELL", "label": "NSE Closing Bell", "desc": "Session ended"},
    ]


def add_price_alert(symbol: str, condition: str, price: float, note: str = "") -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    cond = condition.upper()
    if cond not in ("ABOVE", "BELOW"):
        cond = "ABOVE"
    state = get_alerts_state()
    alert = {
        "id": uuid.uuid4().hex[:8],
        "symbol": sym,
        "condition": cond,
        "price": round(float(price), 2),
        "note": note or f"{sym} {cond.lower()} ₹{float(price):,.2f}",
        "active": True,
        "created_at": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
    }
    state.setdefault("price_alerts", []).insert(0, alert)
    save_alerts_state(state)
    log_activity("ALERTS", f"Created alert: {sym} {cond} ₹{float(price):,.2f}", level="info", symbol=sym)
    return alert


def delete_price_alert(alert_id: str) -> bool:
    state = get_alerts_state()
    before = len(state.get("price_alerts", []))
    state["price_alerts"] = [a for a in state.get("price_alerts", []) if a.get("id") != alert_id]
    save_alerts_state(state)
    return len(state["price_alerts"]) < before


def fire_alert(kind: str, message: str, symbol: str | None = None, tone: str = "warn") -> Dict[str, Any]:
    state = get_alerts_state()
    evt = {
        "id": uuid.uuid4().hex[:8],
        "kind": kind,
        "symbol": symbol,
        "tone": tone,
        "message": message,
        "timestamp": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "time": now_ist().strftime("%H:%M:%S"),
    }
    state.setdefault("fired_alerts", []).insert(0, evt)
    state["fired_alerts"] = state["fired_alerts"][:100]
    save_alerts_state(state)
    log_activity("ALERTS", message, level=tone, symbol=symbol)
    return evt


def check_alerts(prices: Dict[str, float]) -> List[Dict[str, Any]]:
    state = get_alerts_state()
    newly_fired: List[Dict[str, Any]] = []
    changed = False

    # 1. Custom price alerts
    for alert in state.get("price_alerts", []):
        if not alert.get("active"):
            continue
        sym = alert["symbol"]
        ltp = prices.get(sym)
        if ltp is None:
            continue
        target = float(alert["price"])
        hit = (ltp >= target) if alert["condition"] == "ABOVE" else (ltp <= target)
        if hit:
            alert["active"] = False
            alert["triggered_at"] = now_ist().strftime("%Y-%m-%d %H:%M:%S IST")
            alert["triggered_price"] = ltp
            changed = True
            msg = f"ALERT HIT: {sym} crossed {alert['condition']} ₹{target:,.2f} (LTP ₹{ltp:,.2f}) — {alert.get('note', '')}"
            evt = {
                "id": uuid.uuid4().hex[:8],
                "kind": "PRICE_ALERT",
                "symbol": sym,
                "tone": "signal",
                "message": msg,
                "timestamp": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
                "time": now_ist().strftime("%H:%M:%S"),
            }
            state.setdefault("fired_alerts", []).insert(0, evt)
            newly_fired.append(evt)
            log_activity("ALERTS", msg, level="signal", symbol=sym)

    # 2. Session bell alerts (ring once per trading day on weekday)
    now = now_ist()
    if now.weekday() < 5:
        today = now.strftime("%Y-%m-%d")
        hhmm = now.strftime("%H:%M")
        bell_keys = set(state.get("bell_fired_keys", []))
        for item in get_session_schedule():
            key = f"{today}:{item['key']}"
            if key in bell_keys:
                continue
            # Fire within 2-minute window of scheduled time
            if item["time"] <= hhmm <= _add_minutes(item["time"], 2):
                bell_keys.add(key)
                changed = True
                msg = f"{item['label']} ({item['time']} IST) — {item['desc']}"
                evt = {
                    "id": uuid.uuid4().hex[:8],
                    "kind": item["key"],
                    "symbol": None,
                    "tone": "warn" if "FLAT" in item["key"] else "info",
                    "message": msg,
                    "timestamp": now.strftime("%Y-%m-%d %H:%M:%S IST"),
                    "time": now.strftime("%H:%M:%S"),
                }
                state.setdefault("fired_alerts", []).insert(0, evt)
                newly_fired.append(evt)
                log_activity("ALERTS", msg, level=evt["tone"])
        state["bell_fired_keys"] = list(bell_keys)[-50:]

    if changed:
        state["fired_alerts"] = state.get("fired_alerts", [])[:100]
        save_alerts_state(state)
    return newly_fired


def _add_minutes(hhmm: str, mins: int) -> str:
    h, m = map(int, hhmm.split(":"))
    tot = h * 60 + m + mins
    return f"{tot // 60:02d}:{tot % 60:02d}"


def get_alerts_overview() -> Dict[str, Any]:
    state = get_alerts_state()
    return {
        "schedule": get_session_schedule(),
        "price_alerts": state.get("price_alerts", []),
        "fired_alerts": state.get("fired_alerts", [])[:50],
    }
