"""Unified Indian Market Data layer for NSE equities.

Priority order:
1. DhanHQ v2 Live Data API (if credentials configured)
2. Yahoo Finance (.NS NSE symbols) — free real 5-min (60d) & daily (6mo) bars
3. Clearly labeled deterministic synthetic fallback (ONLY if both live sources fail)
"""

from __future__ import annotations

import hashlib
import math
import threading
import time as pytime
from datetime import datetime, timedelta
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import yfinance as yf

from backend.broker.dhan_client import DhanClient
from backend.config import IST, get_symbol_meta, normalize_symbol, round_tick

_CACHE_LOCK = threading.Lock()
_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_DHAN_DATA_BLOCKED_UNTIL = 0.0

# Realistic base prices used ONLY if offline fallback triggers
_FALLBACK_PRICES = {
    "RELIANCE": 1285.0, "TCS": 4120.0, "HDFCBANK": 1760.0, "INFY": 1880.0,
    "ICICIBANK": 1310.0, "SBIN": 845.0, "BHARTIARTL": 1620.0, "ITC": 475.0,
    "LT": 3680.0, "KOTAKBANK": 1790.0, "AXISBANK": 1165.0, "BAJFINANCE": 7020.0,
    "MARUTI": 11400.0, "SUNPHARMA": 1820.0, "TITAN": 3420.0, "WIPRO": 298.0,
    "HCLTECH": 1840.0, "TATASTEEL": 148.0, "HINDALCO": 640.0, "NTPC": 368.0,
    "POWERGRID": 318.0, "JSWSTEEL": 965.0, "M&M": 2990.0, "ULTRACEMCO": 11250.0,
    "ASIANPAINT": 2410.0, "COALINDIA": 425.0, "ONGC": 258.0, "TRENT": 6850.0,
    "TMPV": 785.0, "ADANIENT": 2540.0,
}


def _cache_get(key: str, ttl: int) -> Dict[str, Any] | None:
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry and (pytime.time() - entry[0]) < ttl:
            return entry[1]
    return None


def _cache_set(key: str, value: Dict[str, Any]) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (pytime.time(), value)


def _df_to_intraday_bars(df: pd.DataFrame) -> List[Dict[str, Any]]:
    if df is None or df.empty:
        return []
    # Flatten MultiIndex columns if newer yfinance returns them
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [c[0] for c in df.columns]
    bars: List[Dict[str, Any]] = []
    idx = df.index
    if getattr(idx, "tz", None) is None:
        idx = idx.tz_localize("UTC").tz_convert(IST)
    else:
        idx = idx.tz_convert(IST)

    for ts, row in zip(idx, df.itertuples(index=False)):
        t_str = ts.strftime("%H:%M")
        # Filter regular NSE session hours 09:15 to 15:30
        if t_str < "09:15" or t_str > "15:30":
            continue
        o = getattr(row, "Open", None)
        h = getattr(row, "High", None)
        l = getattr(row, "Low", None)
        c = getattr(row, "Close", None)
        v = getattr(row, "Volume", 0)
        if any(pd.isna(x) for x in (o, h, l, c)):
            continue
        bars.append(
            {
                "ts": int(ts.timestamp()),
                "datetime": ts.strftime("%Y-%m-%d %H:%M"),
                "date": ts.strftime("%Y-%m-%d"),
                "time": t_str,
                "open": round(float(o), 2),
                "high": round(float(h), 2),
                "low": round(float(l), 2),
                "close": round(float(c), 2),
                "volume": int(0 if pd.isna(v) else v),
            }
        )
    return bars


def _df_to_daily_bars(df: pd.DataFrame) -> List[Dict[str, Any]]:
    if df is None or df.empty:
        return []
    if isinstance(df.columns, pd.MultiIndex):
        df = df.copy()
        df.columns = [c[0] for c in df.columns]
    bars: List[Dict[str, Any]] = []
    for ts, row in zip(df.index, df.itertuples(index=False)):
        o = getattr(row, "Open", None)
        h = getattr(row, "High", None)
        l = getattr(row, "Low", None)
        c = getattr(row, "Close", None)
        v = getattr(row, "Volume", 0)
        if any(pd.isna(x) for x in (o, h, l, c)):
            continue
        bars.append(
            {
                "ts": int(pd.Timestamp(ts).timestamp()),
                "date": pd.Timestamp(ts).strftime("%Y-%m-%d"),
                "open": round(float(o), 2),
                "high": round(float(h), 2),
                "low": round(float(l), 2),
                "close": round(float(c), 2),
                "volume": int(0 if pd.isna(v) else v),
            }
        )
    return bars


def _synthetic_intraday_bars(symbol: str, days: int = 30) -> List[Dict[str, Any]]:
    """Deterministic fallback generator — clearly flagged SYNTHETIC_OFFLINE."""
    sym = normalize_symbol(symbol)
    seed = int(hashlib.md5(sym.encode()).hexdigest()[:8], 16)
    rng = np.random.default_rng(seed)
    base = float(_FALLBACK_PRICES.get(sym, 1000.0))
    now = datetime.now(IST)
    trading_days: List[datetime] = []
    d = now
    while len(trading_days) < days:
        if d.weekday() < 5:
            trading_days.append(d)
        d -= timedelta(days=1)
    trading_days.reverse()

    bars: List[Dict[str, Any]] = []
    price = base * 0.96
    for day_dt in trading_days:
        day_drift = rng.normal(0.0005, 0.006)
        # 75 bars of 5-min from 09:15 to 15:25
        start_dt = day_dt.replace(hour=9, minute=15, second=0, microsecond=0)
        # Occasional strong opening range breakout day
        orb_bias = rng.choice([0.0, 0.0, 0.0008, -0.0005])
        for b in range(75):
            bar_dt = start_dt + timedelta(minutes=5 * b)
            u_shape = 1.6 if b < 8 or b > 66 else 0.9
            ret = rng.normal(day_drift / 75.0 + (orb_bias if 6 <= b <= 18 else 0.0), 0.0022 * u_shape)
            o = price
            c = max(10.0, o * (1.0 + ret))
            wick_up = abs(rng.normal(0, 0.0014 * u_shape)) * o
            wick_dn = abs(rng.normal(0, 0.0014 * u_shape)) * o
            h = max(o, c) + wick_up
            l = max(1.0, min(o, c) - wick_dn)
            vol = int(max(5000, rng.lognormal(11.1, 0.55) * u_shape))
            bars.append(
                {
                    "ts": int(bar_dt.timestamp()),
                    "datetime": bar_dt.strftime("%Y-%m-%d %H:%M"),
                    "date": bar_dt.strftime("%Y-%m-%d"),
                    "time": bar_dt.strftime("%H:%M"),
                    "open": round_tick(o),
                    "high": round_tick(h),
                    "low": round_tick(l),
                    "close": round_tick(c),
                    "volume": vol,
                }
            )
            price = c
    return bars


def _synthetic_daily_bars(symbol: str, days: int = 120) -> List[Dict[str, Any]]:
    intraday = _synthetic_intraday_bars(symbol, days=min(days, 90))
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for b in intraday:
        by_date.setdefault(b["date"], []).append(b)
    daily: List[Dict[str, Any]] = []
    for dt_str in sorted(by_date.keys()):
        grp = by_date[dt_str]
        daily.append(
            {
                "ts": grp[0]["ts"],
                "date": dt_str,
                "open": grp[0]["open"],
                "high": max(x["high"] for x in grp),
                "low": min(x["low"] for x in grp),
                "close": grp[-1]["close"],
                "volume": sum(x["volume"] for x in grp),
            }
        )
    return daily


def attach_vwap(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute intraday VWAP reset per trading date."""
    cum_pv = 0.0
    cum_v = 0.0
    last_date = None
    out: List[Dict[str, Any]] = []
    for b in bars:
        if b["date"] != last_date:
            cum_pv = 0.0
            cum_v = 0.0
            last_date = b["date"]
        typical = (b["high"] + b["low"] + b["close"]) / 3.0
        vol = max(1, b.get("volume", 0))
        cum_pv += typical * vol
        cum_v += vol
        out.append({**b, "vwap": round(cum_pv / cum_v, 2)})
    return out


def fetch_intraday_bars(symbol: str, interval: str = "5m", period: str = "60d", ttl: int = 120) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    cache_key = f"intra:{sym}:{interval}:{period}"
    cached = _cache_get(cache_key, ttl)
    if cached:
        return cached

    global _DHAN_DATA_BLOCKED_UNTIL
    meta = get_symbol_meta(sym)
    dhan = DhanClient()
    if dhan.is_configured and pytime.time() > _DHAN_DATA_BLOCKED_UNTIL:
        iv_num = interval.replace("m", "")
        res = dhan.get_intraday_bars(sym, interval=iv_num, days_back=60)
        if res.get("ok") and res.get("bars"):
            bars = attach_vwap(res["bars"])
            result = {
                "symbol": sym,
                "name": meta["name"],
                "sector": meta["sector"],
                "source": "DHAN_LIVE",
                "bars": bars,
                "sessions": sorted(list({b["date"] for b in bars})),
                "latest_session": bars[-1]["date"] if bars else None,
                "ltp": bars[-1]["close"] if bars else 0.0,
            }
            _cache_set(cache_key, result)
            return result
        if "Data APIs Plan" in str(res.get("error", "")):
            _DHAN_DATA_BLOCKED_UNTIL = pytime.time() + 1800

    # Fallback 1: Yahoo Finance NSE (.NS)
    try:
        ticker = meta["yf"]
        df = yf.download(ticker, period=period, interval=interval, progress=False, auto_adjust=False, threads=False)
        bars = _df_to_intraday_bars(df)
        if bars:
            bars = attach_vwap(bars)
            sessions = sorted(list({b["date"] for b in bars}))
            result = {
                "symbol": sym,
                "name": meta["name"],
                "sector": meta["sector"],
                "source": "YAHOO_NSE",
                "bars": bars,
                "sessions": sessions,
                "latest_session": sessions[-1] if sessions else None,
                "ltp": bars[-1]["close"],
            }
            _cache_set(cache_key, result)
            return result
    except Exception:
        pass

    # Fallback 2: Deterministic synthetic bars (clearly labeled!)
    bars = attach_vwap(_synthetic_intraday_bars(sym, days=35))
    sessions = sorted(list({b["date"] for b in bars}))
    result = {
        "symbol": sym,
        "name": meta["name"],
        "sector": meta["sector"],
        "source": "SYNTHETIC_OFFLINE",
        "bars": bars,
        "sessions": sessions,
        "latest_session": sessions[-1] if sessions else None,
        "ltp": bars[-1]["close"],
    }
    _cache_set(cache_key, result)
    return result


def fetch_daily_bars(symbol: str, period: str = "6mo", ttl: int = 300) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    cache_key = f"daily:{sym}:{period}"
    cached = _cache_get(cache_key, ttl)
    if cached:
        return cached

    global _DHAN_DATA_BLOCKED_UNTIL
    meta = get_symbol_meta(sym)
    dhan = DhanClient()
    if dhan.is_configured and pytime.time() > _DHAN_DATA_BLOCKED_UNTIL:
        res = dhan.get_daily_bars(sym, days_back=180)
        if res.get("ok") and res.get("bars"):
            bars = res["bars"]
            result = {"symbol": sym, "name": meta["name"], "sector": meta["sector"], "source": "DHAN_LIVE", "bars": bars, "ltp": bars[-1]["close"]}
            _cache_set(cache_key, result)
            return result
        if "Data APIs Plan" in str(res.get("error", "")):
            _DHAN_DATA_BLOCKED_UNTIL = pytime.time() + 1800

    try:
        df = yf.download(meta["yf"], period=period, interval="1d", progress=False, auto_adjust=False, threads=False)
        bars = _df_to_daily_bars(df)
        if bars:
            result = {"symbol": sym, "name": meta["name"], "sector": meta["sector"], "source": "YAHOO_NSE", "bars": bars, "ltp": bars[-1]["close"]}
            _cache_set(cache_key, result)
            return result
    except Exception:
        pass

    bars = _synthetic_daily_bars(sym, days=65)
    result = {"symbol": sym, "name": meta["name"], "sector": meta["sector"], "source": "SYNTHETIC_OFFLINE", "bars": bars, "ltp": bars[-1]["close"]}
    _cache_set(cache_key, result)
    return result


def get_session_bars(intraday_result: Dict[str, Any], session_date: str | None = None) -> Tuple[str | None, List[Dict[str, Any]]]:
    bars = intraday_result.get("bars", [])
    if not bars:
        return None, []
    sessions = intraday_result.get("sessions") or sorted(list({b["date"] for b in bars}))
    target_date = session_date if (session_date and session_date in sessions) else sessions[-1]
    sess_bars = [b for b in bars if b["date"] == target_date]
    return target_date, sess_bars


def fetch_latest_prices(symbols: List[str]) -> Dict[str, float]:
    """Quick batch fetch of latest prices for open positions & alerts."""
    prices: Dict[str, float] = {}
    unique = list({normalize_symbol(s) for s in symbols if s})
    if not unique:
        return prices

    # Use yfinance multi-ticker fast call
    yf_map = {get_symbol_meta(s)["yf"]: s for s in unique}
    try:
        df = yf.download(list(yf_map.keys()), period="2d", interval="5m", progress=False, group_by="ticker", threads=False)
        if not df.empty:
            if len(yf_map) == 1:
                ticker = next(iter(yf_map.keys()))
                sym = yf_map[ticker]
                sub = df.copy()
                if isinstance(sub.columns, pd.MultiIndex):
                    sub.columns = [c[0] for c in sub.columns]
                closes = sub["Close"].dropna()
                if len(closes):
                    prices[sym] = round(float(closes.iloc[-1]), 2)
            else:
                for ticker, sym in yf_map.items():
                    if ticker in df.columns.get_level_values(0):
                        closes = df[ticker]["Close"].dropna()
                        if len(closes):
                            prices[sym] = round(float(closes.iloc[-1]), 2)
    except Exception:
        pass

    # Fill any missing from cached intraday or fallback
    for sym in unique:
        if sym not in prices:
            res = fetch_intraday_bars(sym, period="5d", ttl=120)
            if res.get("ltp"):
                prices[sym] = float(res["ltp"])
    return prices


def fetch_nifty_index() -> Dict[str, Any]:
    """Fetch NIFTY 50 & INDIA VIX snapshot for the header strip."""
    cached = _cache_get("indices:snapshot", 120)
    if cached:
        return cached
    out: Dict[str, Any] = {
        "nifty50": {"price": None, "change": None, "change_pct": None},
        "banknifty": {"price": None, "change": None, "change_pct": None},
        "indiavix": {"price": None, "change": None, "change_pct": None},
        "source": "YAHOO_NSE",
    }
    mapping = {"^NSEI": "nifty50", "^NSEBANK": "banknifty", "^INDIAVIX": "indiavix"}
    try:
        df = yf.download(list(mapping.keys()), period="5d", interval="1d", progress=False, group_by="ticker", threads=False)
        for tk, key in mapping.items():
            try:
                sub = df[tk] if isinstance(df.columns, pd.MultiIndex) else df
                closes = sub["Close"].dropna()
                if len(closes) >= 2:
                    last = float(closes.iloc[-1])
                    prev = float(closes.iloc[-2])
                    chg = last - prev
                    out[key] = {
                        "price": round(last, 2),
                        "change": round(chg, 2),
                        "change_pct": round((chg / prev) * 100, 2) if prev else 0.0,
                    }
                elif len(closes) == 1:
                    out[key] = {"price": round(float(closes.iloc[-1]), 2), "change": 0.0, "change_pct": 0.0}
            except Exception:
                pass
    except Exception:
        out["source"] = "UNAVAILABLE"
    _cache_set("indices:snapshot", out)
    return out
