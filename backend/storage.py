"""Thread-safe JSON persistence inside trader/ folder.

Every skill reads what the last one wrote (scanner -> news -> entry -> exit -> timemachine ->
budget -> risk -> broker -> alerts).
"""

from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List

from backend.config import TRADER_DIR, now_ist

_LOCK = threading.RLock()


def _path(name: str) -> Path:
    TRADER_DIR.mkdir(parents=True, exist_ok=True)
    return TRADER_DIR / name


def read_json(name: str, default: Any) -> Any:
    p = _path(name)
    with _LOCK:
        if not p.exists():
            return default
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return default


def write_json(name: str, data: Any) -> None:
    p = _path(name)
    with _LOCK:
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        tmp.replace(p)


def log_activity(skill: str, message: str, level: str = "info", symbol: str | None = None, meta: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Append a structured entry to the live Algo Brain activity feed."""
    entry = {
        "id": uuid.uuid4().hex[:10],
        "timestamp": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "time": now_ist().strftime("%H:%M:%S"),
        "skill": skill.upper(),
        "level": level,  # info | success | warn | error | signal
        "symbol": symbol,
        "message": message,
        "meta": meta or {},
    }
    with _LOCK:
        items: List[Dict[str, Any]] = read_json("activity.json", [])
        items.insert(0, entry)
        items = items[:250]
        write_json("activity.json", items)
    return entry


def get_activity(limit: int = 60) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = read_json("activity.json", [])
    return items[:limit]


def get_pipeline_state() -> Dict[str, Any]:
    return read_json("pipeline.json", {})


def save_pipeline_state(state: Dict[str, Any]) -> None:
    write_json("pipeline.json", state)


def get_watchlist_scan() -> Dict[str, Any]:
    return read_json("watchlist_scan.json", {"results": [], "source": "none", "scanned_at": None})


def save_watchlist_scan(data: Dict[str, Any]) -> None:
    write_json("watchlist_scan.json", data)


def get_paper_state() -> Dict[str, Any]:
    return read_json(
        "paper_account.json",
        {
            "starting_capital": 100000.0,
            "cash": 100000.0,
            "realized_pnl": 0.0,
            "total_charges": 0.0,
            "orders": [],
            "positions": [],
            "trades": [],
            "equity_curve": [],
        },
    )


def save_paper_state(state: Dict[str, Any]) -> None:
    write_json("paper_account.json", state)


def get_alerts_state() -> Dict[str, Any]:
    return read_json(
        "alerts.json",
        {
            "price_alerts": [],
            "fired_alerts": [],
            "bell_fired_keys": [],
        },
    )


def save_alerts_state(state: Dict[str, Any]) -> None:
    write_json("alerts.json", state)


def get_today_stats(paper_state: Dict[str, Any] | None = None) -> Dict[str, Any]:
    today = now_ist().strftime("%Y-%m-%d")
    state = paper_state or get_paper_state()
    trades = state.get("trades", [])
    positions = state.get("positions", [])
    orders = state.get("orders", [])

    todays_trades = [t for t in trades if str(t.get("entry_time", "")).startswith(today) or str(t.get("exit_time", "")).startswith(today)]
    todays_orders = [o for o in orders if str(o.get("created_at", "")).startswith(today)]
    realized_today = sum(float(t.get("net_pnl", 0.0)) for t in todays_trades if str(t.get("exit_time", "")).startswith(today))
    unrealized = sum(float(p.get("unrealized_pnl", 0.0)) for p in positions if p.get("status") == "OPEN")
    open_positions = [p for p in positions if p.get("status") == "OPEN"]

    # Unique entries placed today (open + closed entered today)
    entries_today = len([o for o in todays_orders if o.get("status") in ("FILLED", "OPEN", "COMPLETE", "CLOSED", "SUBMITTED") and o.get("purpose", "ENTRY") == "ENTRY"])

    return {
        "date": today,
        "trades_today": entries_today,
        "realized_pnl_today": round(realized_today, 2),
        "unrealized_pnl": round(unrealized, 2),
        "total_pnl_today": round(realized_today + unrealized, 2),
        "total_realized_pnl": round(float(state.get("realized_pnl", 0.0)), 2),
        "total_charges": round(float(state.get("total_charges", 0.0)), 2),
        "open_count": len(open_positions),
        "closed_count": len(trades),
        "win_count": len([t for t in trades if float(t.get("net_pnl", 0.0)) > 0]),
        "loss_count": len([t for t in trades if float(t.get("net_pnl", 0.0)) <= 0]),
    }
