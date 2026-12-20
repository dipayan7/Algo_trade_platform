"""Configuration, Indian market calendar helpers, universe metadata, and NSE cost calculator."""

from __future__ import annotations

import json
import math
import os
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

ROOT_DIR = Path(__file__).resolve().parent.parent
TRADER_DIR = ROOT_DIR / "trader"
CONFIG_PATH = TRADER_DIR / "config.json"
CONFIG_EXAMPLE_PATH = TRADER_DIR / "config.example.json"
ENV_PATH = TRADER_DIR / ".env"

IST = ZoneInfo("Asia/Kolkata")
TICK_SIZE = 0.05

# Curated NSE Nifty 30/50 universe with sector info and Yahoo Finance ticker mapping.
# Dhan securityIds are dynamically synced from https://images.dhan.co/api-data/api-scrip-master.csv
# Known common NSE_EQ securityIds are included as convenient defaults until scrip sync runs.
NSE_UNIVERSE: Dict[str, Dict[str, Any]] = {
    "RELIANCE": {"name": "Reliance Industries Ltd", "sector": "Energy", "yf": "RELIANCE.NS", "dhan_id": "2885"},
    "TCS": {"name": "Tata Consultancy Services", "sector": "IT", "yf": "TCS.NS", "dhan_id": "11536"},
    "HDFCBANK": {"name": "HDFC Bank Ltd", "sector": "Banking", "yf": "HDFCBANK.NS", "dhan_id": "1333"},
    "INFY": {"name": "Infosys Ltd", "sector": "IT", "yf": "INFY.NS", "dhan_id": "1594"},
    "ICICIBANK": {"name": "ICICI Bank Ltd", "sector": "Banking", "yf": "ICICIBANK.NS", "dhan_id": "4963"},
    "SBIN": {"name": "State Bank of India", "sector": "Banking", "yf": "SBIN.NS", "dhan_id": "3045"},
    "BHARTIARTL": {"name": "Bharti Airtel Ltd", "sector": "Telecom", "yf": "BHARTIARTL.NS", "dhan_id": "10604"},
    "ITC": {"name": "ITC Ltd", "sector": "FMCG", "yf": "ITC.NS", "dhan_id": "1660"},
    "LT": {"name": "Larsen & Toubro Ltd", "sector": "Infra", "yf": "LT.NS", "dhan_id": "11483"},
    "KOTAKBANK": {"name": "Kotak Mahindra Bank", "sector": "Banking", "yf": "KOTAKBANK.NS", "dhan_id": "1922"},
    "AXISBANK": {"name": "Axis Bank Ltd", "sector": "Banking", "yf": "AXISBANK.NS", "dhan_id": "5900"},
    "BAJFINANCE": {"name": "Bajaj Finance Ltd", "sector": "NBFC", "yf": "BAJFINANCE.NS", "dhan_id": "317"},
    "MARUTI": {"name": "Maruti Suzuki India", "sector": "Auto", "yf": "MARUTI.NS", "dhan_id": "10999"},
    "SUNPHARMA": {"name": "Sun Pharmaceutical", "sector": "Pharma", "yf": "SUNPHARMA.NS", "dhan_id": "3351"},
    "TITAN": {"name": "Titan Company Ltd", "sector": "Consumer", "yf": "TITAN.NS", "dhan_id": "3506"},
    "WIPRO": {"name": "Wipro Ltd", "sector": "IT", "yf": "WIPRO.NS", "dhan_id": "3787"},
    "HCLTECH": {"name": "HCL Technologies Ltd", "sector": "IT", "yf": "HCLTECH.NS", "dhan_id": "7229"},
    "TATASTEEL": {"name": "Tata Steel Ltd", "sector": "Metals", "yf": "TATASTEEL.NS", "dhan_id": "3499"},
    "HINDALCO": {"name": "Hindalco Industries", "sector": "Metals", "yf": "HINDALCO.NS", "dhan_id": "1363"},
    "NTPC": {"name": "NTPC Ltd", "sector": "Power", "yf": "NTPC.NS", "dhan_id": "11630"},
    "POWERGRID": {"name": "Power Grid Corp", "sector": "Power", "yf": "POWERGRID.NS", "dhan_id": "14977"},
    "JSWSTEEL": {"name": "JSW Steel Ltd", "sector": "Metals", "yf": "JSWSTEEL.NS", "dhan_id": "11723"},
    "M&M": {"name": "Mahindra & Mahindra", "sector": "Auto", "yf": "M&M.NS", "dhan_id": "2031"},
    "ULTRACEMCO": {"name": "UltraTech Cement", "sector": "Cement", "yf": "ULTRACEMCO.NS", "dhan_id": "11532"},
    "ASIANPAINT": {"name": "Asian Paints Ltd", "sector": "Consumer", "yf": "ASIANPAINT.NS", "dhan_id": "236"},
    "COALINDIA": {"name": "Coal India Ltd", "sector": "Energy", "yf": "COALINDIA.NS", "dhan_id": "20374"},
    "ONGC": {"name": "Oil & Natural Gas Corp", "sector": "Energy", "yf": "ONGC.NS", "dhan_id": "2475"},
    "TRENT": {"name": "Trent Ltd", "sector": "Retail", "yf": "TRENT.NS", "dhan_id": "1964"},
    "TMPV": {"name": "Tata Motors Passenger Vehicles", "sector": "Auto", "yf": "TATAMOTORS.NS", "dhan_id": "3456"},
    "ADANIENT": {"name": "Adani Enterprises Ltd", "sector": "Conglomerate", "yf": "ADANIENT.NS", "dhan_id": "25"},
    "BAJAJFINSV": {"name": "Bajaj Finserv Ltd", "sector": "NBFC", "yf": "BAJAJFINSV.NS", "dhan_id": "16675"},
    "DRREDDY": {"name": "Dr. Reddy's Labs", "sector": "Pharma", "yf": "DRREDDY.NS", "dhan_id": "881"},
    "CIPLA": {"name": "Cipla Ltd", "sector": "Pharma", "yf": "CIPLA.NS", "dhan_id": "694"},
    "TECHM": {"name": "Tech Mahindra Ltd", "sector": "IT", "yf": "TECHM.NS", "dhan_id": "13538"},
    "NESTLEIND": {"name": "Nestle India Ltd", "sector": "FMCG", "yf": "NESTLEIND.NS", "dhan_id": "17963"},
    "HINDUNILVR": {"name": "Hindustan Unilever", "sector": "FMCG", "yf": "HINDUNILVR.NS", "dhan_id": "1394"},
    "INDUSINDBK": {"name": "IndusInd Bank Ltd", "sector": "Banking", "yf": "INDUSINDBK.NS", "dhan_id": "5258"},
    "GRASIM": {"name": "Grasim Industries", "sector": "Cement", "yf": "GRASIM.NS", "dhan_id": "1232"},
    "EICHERMOT": {"name": "Eicher Motors Ltd", "sector": "Auto", "yf": "EICHERMOT.NS", "dhan_id": "910"},
    "DIVISLAB": {"name": "Divi's Laboratories", "sector": "Pharma", "yf": "DIVISLAB.NS", "dhan_id": "10940"},
}

# Major NSE market holidays (sample set for 2026; user can stay informed via live status)
NSE_HOLIDAYS_2026 = {
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-08-15": "Independence Day",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-09": "Diwali Balipratipada",
    "2026-11-24": "Prakash Gurpurb Sri Guru Nanak Dev",
    "2026-12-25": "Christmas",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    "platform_name": "BharatTrader",
    "market": "NSE",
    "timezone": "Asia/Kolkata",
    "currency": "INR",
    "paper": True,
    "auto_paper_algo": False,
    "budget_inr": 100000,
    "max_loss_per_trade_inr": 1000,
    "max_daily_loss_inr": 3000,
    "max_capital_per_trade_inr": 50000,
    "max_trades_per_day": 3,
    "min_reward_to_risk": 1.0,
    "default_target_r": 1.5,
    "default_stop_mode": "or-mid",
    "opening_range_minutes": 30,
    "market_open": "09:15",
    "no_entries_before": "09:45",
    "no_entries_after": "14:45",
    "flat_by": "15:15",
    "market_close": "15:30",
    "allow_short": False,
    "allow_margin": False,
    "allow_fno": False,
    "intraday_leverage": 1.0,
    "slippage_bps": 3,
    "timemachine_replays": 10000,
    "timemachine_seed": 19,
    "dhan_use_super_order": True,
    "dhan_exchange_segment": "NSE_EQ",
    "dhan_product_type": "INTRADAY",
    "auto_scan_interval_sec": 60,
    "sound_alerts": True,
    "watchlist": list(NSE_UNIVERSE.keys())[:30],
}


def ensure_trader_dir() -> None:
    TRADER_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_PATH.exists():
        if CONFIG_EXAMPLE_PATH.exists():
            CONFIG_PATH.write_text(CONFIG_EXAMPLE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            save_config(DEFAULT_CONFIG)


def load_config() -> Dict[str, Any]:
    ensure_trader_dir()
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        merged = {**DEFAULT_CONFIG, **raw}
        return merged
    except Exception:
        return dict(DEFAULT_CONFIG)


def save_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    TRADER_DIR.mkdir(parents=True, exist_ok=True)
    current = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            current.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    current.update(cfg)
    # Enforce safe numeric types
    current["budget_inr"] = max(1000.0, float(current.get("budget_inr", 100000)))
    current["max_loss_per_trade_inr"] = max(10.0, float(current.get("max_loss_per_trade_inr", 1000)))
    current["max_daily_loss_inr"] = max(50.0, float(current.get("max_daily_loss_inr", 3000)))
    current["max_capital_per_trade_inr"] = max(1000.0, float(current.get("max_capital_per_trade_inr", 50000)))
    current["max_trades_per_day"] = max(1, int(current.get("max_trades_per_day", 3)))
    current["min_reward_to_risk"] = max(0.5, float(current.get("min_reward_to_risk", 1.0)))
    current["default_target_r"] = max(0.5, float(current.get("default_target_r", 1.5)))
    current["opening_range_minutes"] = int(current.get("opening_range_minutes", 30))
    current["timemachine_replays"] = min(25000, max(500, int(current.get("timemachine_replays", 10000))))
    current["intraday_leverage"] = max(1.0, min(5.0, float(current.get("intraday_leverage", 1.0))))
    if not current.get("allow_margin"):
        current["intraday_leverage"] = 1.0
    if isinstance(current.get("watchlist"), list):
        current["watchlist"] = [normalize_symbol(s) for s in current["watchlist"] if str(s).strip()]

    CONFIG_PATH.write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def normalize_symbol(symbol: str) -> str:
    s = str(symbol).strip().upper()
    if s.endswith(".NS") or s.endswith(".BO"):
        s = s[:-3]
    # Map legacy alias
    if s == "TATAMOTORS":
        return "TMPV"
    return s


def get_symbol_meta(symbol: str) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    if sym in NSE_UNIVERSE:
        return {"symbol": sym, **NSE_UNIVERSE[sym]}
    return {
        "symbol": sym,
        "name": sym,
        "sector": "NSE Equity",
        "yf": f"{sym}.NS",
        "dhan_id": "",
    }


def round_tick(price: float) -> float:
    """Round price to NSE equity tick size (₹0.05)."""
    return round(round(float(price) / TICK_SIZE) * TICK_SIZE, 2)


def parse_hhmm(value: str, fallback: str = "09:15") -> time:
    text = (value or fallback).strip()
    try:
        parts = text.split(":")
        return time(int(parts[0]), int(parts[1]))
    except Exception:
        p = fallback.split(":")
        return time(int(p[0]), int(p[1]))


def now_ist() -> datetime:
    return datetime.now(IST)


def get_market_status(cfg: Dict[str, Any] | None = None) -> Dict[str, Any]:
    cfg = cfg or load_config()
    now = now_ist()
    date_str = now.strftime("%Y-%m-%d")
    weekday = now.weekday()
    t = now.time()

    holiday = NSE_HOLIDAYS_2026.get(date_str)
    is_weekend = weekday >= 5
    open_t = parse_hhmm(cfg.get("market_open", "09:15"))
    close_t = parse_hhmm(cfg.get("market_close", "15:30"))
    pre_open_t = time(9, 0)
    entry_start_t = parse_hhmm(cfg.get("no_entries_before", "09:45"))
    entry_end_t = parse_hhmm(cfg.get("no_entries_after", "14:45"))
    flat_by_t = parse_hhmm(cfg.get("flat_by", "15:15"))

    if is_weekend:
        status = "CLOSED"
        label = "Weekend — Market Closed"
        in_entry_window = False
        is_open = False
    elif holiday:
        status = "CLOSED"
        label = f"Holiday — {holiday}"
        in_entry_window = False
        is_open = False
    elif pre_open_t <= t < open_t:
        status = "PRE_OPEN"
        label = "NSE Pre-Open Session"
        in_entry_window = False
        is_open = False
    elif open_t <= t <= close_t:
        is_open = True
        if t < entry_start_t:
            status = "OPENING_RANGE"
            label = "Opening Range Forming"
            in_entry_window = False
        elif entry_start_t <= t <= entry_end_t:
            status = "OPEN"
            label = "Market Open · Entry Window Active"
            in_entry_window = True
        elif entry_end_t < t < flat_by_t:
            status = "MANAGE_ONLY"
            label = "Market Open · Manage Only (No New Entries)"
            in_entry_window = False
        else:
            status = "SQUARE_OFF"
            label = "Flat-By / Square-Off Window"
            in_entry_window = False
    else:
        status = "CLOSED"
        label = "After Hours — Market Closed"
        in_entry_window = False
        is_open = False

    # Compute next open estimate
    next_day = now
    if is_open or (not is_weekend and not holiday and t < open_t):
        pass
    else:
        next_day = now + timedelta(days=1)
        while next_day.weekday() >= 5 or next_day.strftime("%Y-%m-%d") in NSE_HOLIDAYS_2026:
            next_day += timedelta(days=1)

    return {
        "now_ist": now.strftime("%Y-%m-%d %H:%M:%S IST"),
        "date": date_str,
        "time": now.strftime("%H:%M:%S"),
        "status": status,
        "label": label,
        "is_open": is_open,
        "in_entry_window": in_entry_window,
        "holiday": holiday,
        "is_weekend": is_weekend,
        "market_open": cfg.get("market_open", "09:15"),
        "no_entries_before": cfg.get("no_entries_before", "09:45"),
        "no_entries_after": cfg.get("no_entries_after", "14:45"),
        "flat_by": cfg.get("flat_by", "15:15"),
        "market_close": cfg.get("market_close", "15:30"),
        "next_open_date": next_day.strftime("%Y-%m-%d"),
    }


def calculate_intraday_charges(entry_price: float, exit_price: float, qty: int, side: str = "BUY") -> Dict[str, float]:
    """Estimate realistic Dhan NSE equity intraday (MIS) statutory charges & brokerage.

    Dhan equity intraday brokerage: min(₹20, 0.03% of order value) per executed leg.
    STT: 0.025% on sell side only.
    NSE Transaction Charge: 0.00297% of turnover.
    SEBI Turnover Fee: ₹10 per crore (0.0001%).
    Stamp Duty: 0.003% on buy side only.
    GST: 18% on (brokerage + exchange txn + SEBI fee).
    """
    qty = max(0, int(qty))
    if qty == 0:
        return {
            "brokerage": 0.0,
            "stt": 0.0,
            "exchange_txn": 0.0,
            "sebi": 0.0,
            "stamp_duty": 0.0,
            "gst": 0.0,
            "total": 0.0,
        }
    buy_val = (entry_price if side.upper() == "BUY" else exit_price) * qty
    sell_val = (exit_price if side.upper() == "BUY" else entry_price) * qty
    turnover = buy_val + sell_val

    brok_buy = min(20.0, buy_val * 0.0003)
    brok_sell = min(20.0, sell_val * 0.0003)
    brokerage = brok_buy + brok_sell
    stt = sell_val * 0.00025
    exchange_txn = turnover * 0.0000297
    sebi = turnover * 0.000001
    stamp_duty = buy_val * 0.00003
    gst = (brokerage + exchange_txn + sebi) * 0.18
    total = brokerage + stt + exchange_txn + sebi + stamp_duty + gst

    return {
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "exchange_txn": round(exchange_txn, 2),
        "sebi": round(sebi, 2),
        "stamp_duty": round(stamp_duty, 2),
        "gst": round(gst, 2),
        "total": round(total, 2),
    }


def load_env_file() -> Dict[str, str]:
    values: Dict[str, str] = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            values[k.strip()] = v.strip().strip('"').strip("'")
    # OS environment overrides file if present
    for key in ("DHAN_CLIENT_ID", "DHAN_ACCESS_TOKEN", "TRADER_USER_AGENT"):
        if os.environ.get(key):
            values[key] = os.environ[key]
    return values


def save_env_credentials(client_id: str | None = None, access_token: str | None = None, user_agent: str | None = None) -> None:
    TRADER_DIR.mkdir(parents=True, exist_ok=True)
    current = {}
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            current[k.strip()] = v.strip().strip('"').strip("'")

    if client_id is not None and client_id.strip() != "":
        current["DHAN_CLIENT_ID"] = client_id.strip()
    if access_token is not None and access_token.strip() != "":
        current["DHAN_ACCESS_TOKEN"] = access_token.strip()
    if user_agent is not None and user_agent.strip() != "":
        current["TRADER_USER_AGENT"] = user_agent.strip()

    lines = ["# DhanHQ v2 API Credentials (KEEP PRIVATE — NEVER COMMIT)"]
    for k, v in current.items():
        lines.append(f"{k}={v}")
    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(ENV_PATH, 0o600)
    except Exception:
        pass


def get_dhan_credentials_status() -> Dict[str, Any]:
    env = load_env_file()
    cid = env.get("DHAN_CLIENT_ID", "")
    tok = env.get("DHAN_ACCESS_TOKEN", "")
    masked_cid = (cid[:2] + "*" * max(0, len(cid) - 4) + cid[-2:]) if len(cid) > 4 else ("***" if cid else "")
    masked_tok = (tok[:6] + "..." + tok[-4:]) if len(tok) > 12 else ("***" if tok else "")
    return {
        "configured": bool(cid and tok),
        "has_client_id": bool(cid),
        "has_access_token": bool(tok),
        "client_id_masked": masked_cid,
        "access_token_masked": masked_tok,
        "user_agent": env.get("TRADER_USER_AGENT", "BharatTrader/1.0 (personal-research)"),
    }
