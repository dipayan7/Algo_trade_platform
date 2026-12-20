"""Skill 1: /trader-scanner — NSE Chart Scanner.

Scans Nifty/NSE equities for:
- Intraday Opening-Range Breakout (ORB) on 5-minute bars (09:15-09:45 IST default)
- Daily setups: 20-day breakout, Bull Flag, Oversold Bounce (RSI/mean-reversion)
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd
import yfinance as yf

from backend.config import get_symbol_meta, load_config, normalize_symbol, now_ist, round_tick
from backend.data.market_data import (
    attach_vwap,
    fetch_daily_bars,
    fetch_intraday_bars,
    get_session_bars,
    _df_to_daily_bars,
    _df_to_intraday_bars,
    _synthetic_intraday_bars,
)
from backend.storage import log_activity, save_watchlist_scan


def _compute_rsi(closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    arr = np.array(closes, dtype=float)
    deltas = np.diff(arr)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gains[-period:])
    avg_loss = np.mean(losses[-period:])
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(float(100.0 - (100.0 / (1.0 + rs))), 1)


def _compute_or_window_end(or_minutes: int) -> str:
    # Market opens at 09:15 IST
    total_min = 9 * 60 + 15 + int(or_minutes)
    hh = total_min // 60
    mm = total_min % 60
    return f"{hh:02d}:{mm:02d}"


def analyze_symbol_orb(symbol: str, bars: List[Dict[str, Any]], or_minutes: int = 30, source: str = "YAHOO_NSE") -> Dict[str, Any] | None:
    if not bars:
        return None
    sym = normalize_symbol(symbol)
    meta = get_symbol_meta(sym)
    bars = attach_vwap(bars)
    sess_date = bars[-1]["date"]
    sess_bars = [b for b in bars if b["date"] == sess_date]
    if len(sess_bars) < 6:
        return None

    or_end = _compute_or_window_end(or_minutes)
    or_bars = [b for b in sess_bars if b["time"] < or_end]
    post_bars = [b for b in sess_bars if b["time"] >= or_end]
    if not or_bars:
        or_bars = sess_bars[: max(1, or_minutes // 5)]
        post_bars = sess_bars[len(or_bars) :]

    or_high = round_tick(max(b["high"] for b in or_bars))
    or_low = round_tick(min(b["low"] for b in or_bars))
    or_mid = round_tick((or_high + or_low) / 2.0)
    or_range = round(or_high - or_low, 2)
    or_range_pct = round((or_range / or_mid) * 100, 2) if or_mid > 0 else 0.0

    day_open = sess_bars[0]["open"]
    ltp = sess_bars[-1]["close"]
    day_change = round(ltp - day_open, 2)
    day_change_pct = round((day_change / day_open) * 100, 2) if day_open else 0.0
    vwap = sess_bars[-1].get("vwap", ltp)

    # First bar closing above OR high (long) or below OR low (short)
    long_trigger = next((b for b in post_bars if b["close"] > or_high), None)
    short_trigger = next((b for b in post_bars if b["close"] < or_low), None)

    avg_vol = np.mean([b["volume"] for b in or_bars]) if or_bars else 1.0
    latest_vol = sess_bars[-1]["volume"]
    rvol = round(float(latest_vol / max(1.0, avg_vol)), 2)

    setup = "IN_RANGE"
    direction = "NEUTRAL"
    score = 45
    trigger_time = None
    trigger_price = None

    if long_trigger and (not short_trigger or long_trigger["ts"] <= short_trigger["ts"]):
        setup = "ORB_LONG"
        direction = "BUY"
        trigger_time = long_trigger["time"]
        trigger_price = long_trigger["close"]
        dist_pct = ((ltp - or_high) / or_high) * 100 if or_high else 0.0
        above_vwap = ltp >= vwap
        score = int(min(98, 62 + (14 if above_vwap else 0) + min(12, rvol * 5) + (8 if 0.05 <= dist_pct <= 1.2 else 0)))
    elif short_trigger:
        setup = "ORB_SHORT"
        direction = "SELL"
        trigger_time = short_trigger["time"]
        trigger_price = short_trigger["close"]
        dist_pct = ((or_low - ltp) / or_low) * 100 if or_low else 0.0
        below_vwap = ltp <= vwap
        score = int(min(95, 58 + (12 if below_vwap else 0) + min(10, rvol * 4) + (6 if 0.05 <= dist_pct <= 1.2 else 0)))
    else:
        # Near breakout bonus
        if or_high > 0 and (or_high - ltp) / or_high < 0.003:
            setup = "NEAR_OR_HIGH"
            direction = "WATCH_BUY"
            score = 60

    spark = [b["close"] for b in sess_bars[-30:]]
    return {
        "symbol": sym,
        "name": meta["name"],
        "sector": meta["sector"],
        "source": source,
        "session_date": sess_date,
        "ltp": ltp,
        "open": day_open,
        "change": day_change,
        "change_pct": day_change_pct,
        "vwap": vwap,
        "or_high": or_high,
        "or_low": or_low,
        "or_mid": or_mid,
        "or_range": or_range,
        "or_range_pct": or_range_pct,
        "setup": setup,
        "direction": direction,
        "trigger_time": trigger_time,
        "trigger_price": trigger_price,
        "rvol": rvol,
        "volume_total": int(sum(b["volume"] for b in sess_bars)),
        "score": score,
        "sparkline": spark,
    }


def analyze_symbol_daily(symbol: str, bars: List[Dict[str, Any]], source: str = "YAHOO_NSE") -> Dict[str, Any] | None:
    if len(bars) < 25:
        return None
    sym = normalize_symbol(symbol)
    meta = get_symbol_meta(sym)
    closes = [b["close"] for b in bars]
    highs = [b["high"] for b in bars]
    lows = [b["low"] for b in bars]
    vols = [b["volume"] for b in bars]

    ltp = closes[-1]
    prev = closes[-2]
    chg = round(ltp - prev, 2)
    chg_pct = round((chg / prev) * 100, 2) if prev else 0.0
    high_20 = max(highs[-21:-1])
    low_20 = min(lows[-21:-1])
    sma_20 = float(np.mean(closes[-20:]))
    avg_vol_20 = float(np.mean(vols[-21:-1])) if len(vols) >= 21 else float(np.mean(vols))
    rvol = round(vols[-1] / max(1.0, avg_vol_20), 2)
    rsi = _compute_rsi(closes, 14)

    # 20-day gain for bull flag detection
    ret_15d = ((closes[-5] - closes[-20]) / closes[-20]) * 100 if len(closes) >= 20 else 0.0
    pullback_5d = ((max(highs[-6:]) - ltp) / max(highs[-6:])) * 100

    setup = "CONSOLIDATING"
    direction = "NEUTRAL"
    score = 40
    if ltp > high_20:
        setup = "BREAKOUT_20D"
        direction = "BUY"
        score = int(min(96, 70 + min(16, rvol * 8) + (6 if rsi < 75 else 0)))
    elif ret_15d >= 5.0 and 1.0 <= pullback_5d <= 5.5 and ltp >= sma_20:
        setup = "BULL_FLAG"
        direction = "BUY"
        score = int(min(92, 68 + min(12, ret_15d)))
    elif rsi <= 34 and chg_pct > 0.2:
        setup = "OVERSOLD_BOUNCE"
        direction = "BUY"
        score = int(min(88, 65 + (35 - rsi) * 1.4))
    elif ltp < low_20:
        setup = "BREAKDOWN_20D"
        direction = "SELL"
        score = 62

    return {
        "symbol": sym,
        "name": meta["name"],
        "sector": meta["sector"],
        "source": source,
        "session_date": bars[-1]["date"],
        "ltp": ltp,
        "change": chg,
        "change_pct": chg_pct,
        "high_20d": round(high_20, 2),
        "low_20d": round(low_20, 2),
        "sma_20": round(sma_20, 2),
        "rsi_14": rsi,
        "rvol": rvol,
        "setup": setup,
        "direction": direction,
        "score": score,
        "sparkline": closes[-25:],
    }


def run_scanner(mode: str = "orb", symbols: List[str] | None = None, or_minutes: int | None = None) -> Dict[str, Any]:
    cfg = load_config()
    watchlist = symbols or cfg.get("watchlist", [])
    watchlist = [normalize_symbol(s) for s in watchlist][:35]
    or_mins = int(or_minutes if or_minutes is not None else cfg.get("opening_range_minutes", 30))

    results: List[Dict[str, Any]] = []
    sources_seen = set()

    if mode == "daily":
        yf_map = {get_symbol_meta(s)["yf"]: s for s in watchlist}
        downloaded = None
        try:
            downloaded = yf.download(list(yf_map.keys()), period="3mo", interval="1d", progress=False, group_by="ticker", threads=False)
        except Exception:
            downloaded = None

        for sym in watchlist:
            yf_tk = get_symbol_meta(sym)["yf"]
            bars = []
            src = "YAHOO_NSE"
            if downloaded is not None and not downloaded.empty:
                try:
                    sub = downloaded[yf_tk] if isinstance(downloaded.columns, pd.MultiIndex) else downloaded
                    bars = _df_to_daily_bars(sub)
                except Exception:
                    bars = []
            if not bars:
                fetched = fetch_daily_bars(sym, period="3mo")
                bars = fetched.get("bars", [])
                src = fetched.get("source", "YAHOO_NSE")
            res = analyze_symbol_daily(sym, bars, source=src)
            if res:
                sources_seen.add(src)
                results.append(res)
    else:
        # Intraday ORB scan — fast batch fetch via yfinance
        yf_map = {get_symbol_meta(s)["yf"]: s for s in watchlist}
        downloaded = None
        try:
            downloaded = yf.download(list(yf_map.keys()), period="5d", interval="5m", progress=False, group_by="ticker", threads=False)
        except Exception:
            downloaded = None

        for sym in watchlist:
            yf_tk = get_symbol_meta(sym)["yf"]
            bars = []
            src = "YAHOO_NSE"
            if downloaded is not None and not downloaded.empty:
                try:
                    if len(yf_map) == 1:
                        bars = _df_to_intraday_bars(downloaded)
                    elif yf_tk in downloaded.columns.get_level_values(0):
                        bars = _df_to_intraday_bars(downloaded[yf_tk])
                except Exception:
                    bars = []
            if not bars:
                bars = _synthetic_intraday_bars(sym, days=5)
                src = "SYNTHETIC_OFFLINE"
            res = analyze_symbol_orb(sym, bars, or_minutes=or_mins, source=src)
            if res:
                sources_seen.add(src)
                results.append(res)

    results.sort(key=lambda x: (x.get("score", 0), x.get("rvol", 0)), reverse=True)
    primary_source = "YAHOO_NSE" if "YAHOO_NSE" in sources_seen else ("DHAN_LIVE" if "DHAN_LIVE" in sources_seen else "SYNTHETIC_OFFLINE")
    breakouts = len([r for r in results if r["setup"] in ("ORB_LONG", "ORB_SHORT", "BREAKOUT_20D", "BULL_FLAG", "OVERSOLD_BOUNCE")])

    payload = {
        "mode": mode,
        "or_minutes": or_mins,
        "scanned_at": now_ist().strftime("%Y-%m-%d %H:%M:%S IST"),
        "total_scanned": len(results),
        "setups_found": breakouts,
        "session_date": results[0]["session_date"] if results else None,
        "source": primary_source,
        "results": results,
    }
    save_watchlist_scan(payload)
    log_activity(
        "SCANNER",
        f"Scanned {len(results)} NSE stocks ({mode.upper()}): {breakouts} actionable setup(s) found [{primary_source}].",
        level="signal" if breakouts > 0 else "info",
    )
    return payload
