"""Skill 5: /trader-timemachine — 10,000-Replay Monte Carlo Simulator + Historical Backtest.

Mirrors page 10 of the attached plan, adapted to NSE IST hours (09:15–15:15 IST):
- Bootstraps 10,000 simulated paths from the stock's OWN 5-minute intraday returns
  over the last ~60 trading sessions (preserving intraday volatility structure!).
- Replays the exact same ORB rule across every past session in the dataset.
- Computes Target first %, Stop first %, Still open at flat-by %, EV in R & ₹,
  quantile fan-chart bands (P10/P25/P50/P75/P90) + 32 sample paths for visualization.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from backend.config import round_tick


def _or_end_time(or_minutes: int) -> str:
    total = 9 * 60 + 15 + int(or_minutes)
    return f"{total // 60:02d}:{total % 60:02d}"


def run_time_machine(
    symbol: str,
    all_intraday_bars: List[Dict[str, Any]],
    entry_price: float,
    stop_price: float,
    target_price: float,
    side: str = "BUY",
    entry_time: str = "09:45",
    flat_by: str = "15:15",
    or_minutes: int = 30,
    target_r: float = 1.5,
    stop_mode: str = "or-mid",
    replays: int = 10000,
    seed: int = 19,
) -> Dict[str, Any]:
    replays = int(min(25000, max(500, replays)))
    side = side.upper()
    entry_price = float(entry_price)
    stop_price = float(stop_price)
    target_price = float(target_price)
    risk_per_share = max(0.05, abs(entry_price - stop_price))

    # Group bars by trading session
    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for b in all_intraday_bars:
        by_date.setdefault(b["date"], []).append(b)
    session_dates = sorted(by_date.keys())
    or_end = _or_end_time(or_minutes)

    # Collect per-bar log returns across past sessions for bootstrapping
    # Also map by time bucket (e.g. "10:15") for time-of-day volatility realism
    all_returns: List[float] = []
    returns_by_time: Dict[str, List[float]] = {}
    for d in session_dates:
        sess = by_date[d]
        for i in range(1, len(sess)):
            prev_c = sess[i - 1]["close"]
            if prev_c <= 0:
                continue
            r = (sess[i]["close"] - prev_c) / prev_c
            # Clip extreme data spikes (> 4% in a single 5-min bar)
            r = float(np.clip(r, -0.04, 0.04))
            all_returns.append(r)
            returns_by_time.setdefault(sess[i]["time"], []).append(r)

    if len(all_returns) < 20:
        # Safe minimal noise pool if data was super short
        all_returns = list(np.random.default_rng(seed).normal(0.0, 0.0022, 300))

    # Build remaining 5-minute clock labels from entry_time -> flat_by
    def _to_min(hhmm: str) -> int:
        p = hhmm.split(":")
        return int(p[0]) * 60 + int(p[1])

    start_m = _to_min(entry_time)
    end_m = _to_min(flat_by)
    if end_m <= start_m:
        end_m = start_m + 30
    steps = max(6, min(72, (end_m - start_m) // 5))
    time_labels = [f"{(start_m + 5 * k) // 60:02d}:{(start_m + 5 * k) % 60:02d}" for k in range(steps + 1)]

    # Vectorized Monte Carlo simulation (10,000 replays in ~15ms!)
    rng = np.random.default_rng(int(seed))
    all_ret_arr = np.array(all_returns, dtype=np.float64)
    # Build return matrix (replays x steps) sampled from matching time-of-day buckets
    ret_matrix = np.empty((replays, steps), dtype=np.float64)
    for step_idx in range(steps):
        t_lbl = time_labels[step_idx + 1]
        bucket = returns_by_time.get(t_lbl)
        pool = np.array(bucket, dtype=np.float64) if (bucket and len(bucket) >= 12) else all_ret_arr
        ret_matrix[:, step_idx] = rng.choice(pool, size=replays, replace=True)

    # Price paths: (replays x steps + 1)
    factors = np.cumprod(1.0 + ret_matrix, axis=1)
    paths = np.empty((replays, steps + 1), dtype=np.float64)
    paths[:, 0] = entry_price
    paths[:, 1:] = entry_price * factors

    # Estimate intrabar high/low wick factor from median bar range
    bar_ranges = []
    for d in session_dates[-20:]:
        for b in by_date[d]:
            if b["close"] > 0:
                bar_ranges.append((b["high"] - b["low"]) / b["close"])
    half_wick = float(np.median(bar_ranges) * 0.35) if bar_ranges else 0.0007

    if side == "BUY":
        hit_tgt = paths[:, 1:] * (1.0 + half_wick) >= target_price
        hit_stp = paths[:, 1:] * (1.0 - half_wick) <= stop_price
    else:
        hit_tgt = paths[:, 1:] * (1.0 - half_wick) <= target_price
        hit_stp = paths[:, 1:] * (1.0 + half_wick) >= stop_price

    # First hit index (steps + 1 means never hit)
    sentinel = steps + 1
    tgt_idx = np.where(hit_tgt.any(axis=1), np.argmax(hit_tgt, axis=1), sentinel)
    stp_idx = np.where(hit_stp.any(axis=1), np.argmax(hit_stp, axis=1), sentinel)

    target_first = (tgt_idx < stp_idx)
    stop_first = (stp_idx < tgt_idx)
    # Conservative tie-breaker: if both hit in same 5-min bar, count as stop first
    same_bar = (tgt_idx == stp_idx) & (tgt_idx < sentinel)
    stop_first = stop_first | same_bar
    still_open = ~(target_first | stop_first)

    tgt_pct = round(float(np.mean(target_first) * 100), 1)
    stp_pct = round(float(np.mean(stop_first) * 100), 1)
    open_pct = round(float(np.mean(still_open) * 100), 1)

    # Expected R-multiple at flat-by
    final_prices = paths[:, -1]
    open_r = ((final_prices - entry_price) if side == "BUY" else (entry_price - final_prices)) / risk_per_share
    tgt_r_val = abs(target_price - entry_price) / risk_per_share
    outcome_r = np.where(target_first, tgt_r_val, np.where(stop_first, -1.0, open_r))
    expected_r = round(float(np.mean(outcome_r)), 3)
    median_final = round(float(np.median(final_prices)), 2)

    # Quantiles along time axis for fan chart
    p10 = [round(float(x), 2) for x in np.percentile(paths, 10, axis=0)]
    p25 = [round(float(x), 2) for x in np.percentile(paths, 25, axis=0)]
    p50 = [round(float(x), 2) for x in np.percentile(paths, 50, axis=0)]
    p75 = [round(float(x), 2) for x in np.percentile(paths, 75, axis=0)]
    p90 = [round(float(x), 2) for x in np.percentile(paths, 90, axis=0)]

    # 30 representative sample paths for visual flair
    sample_idx = rng.choice(replays, size=min(30, replays), replace=False)
    sample_paths = []
    for i in sample_idx:
        status = "TARGET" if target_first[i] else ("STOP" if stop_first[i] else "OPEN")
        sample_paths.append(
            {
                "outcome": status,
                "values": [round(float(v), 2) for v in paths[i]],
            }
        )

    # Exact historical replay across every past session in the dataset
    hist_sessions = []
    hist_fired = 0
    hist_target = 0
    hist_stop = 0
    hist_neither = 0
    hist_total_r = 0.0

    for d in session_dates:
        sess = by_date[d]
        or_bars = [b for b in sess if b["time"] < or_end]
        post_bars = [b for b in sess if b["time"] >= or_end and b["time"] <= flat_by]
        if len(or_bars) < 2 or len(post_bars) < 3:
            continue
        oh = max(b["high"] for b in or_bars)
        ol = min(b["low"] for b in or_bars)
        om = (oh + ol) / 2.0

        trig_i = next((idx for idx, b in enumerate(post_bars) if (b["close"] > oh if side == "BUY" else b["close"] < ol)), None)
        if trig_i is None:
            continue
        trig_bar = post_bars[trig_i]
        e = trig_bar["close"]
        if stop_mode == "or-mid":
            s = om
        elif stop_mode in ("or-bound", "or-low", "or-high"):
            s = ol if side == "BUY" else oh
        else:
            s = om
        rps = abs(e - s)
        if rps <= 0.05:
            continue
        t = e + rps * target_r if side == "BUY" else e - rps * target_r

        outcome = "NEITHER"
        exit_px = post_bars[-1]["close"]
        exit_t = post_bars[-1]["time"]
        for b in post_bars[trig_i + 1 :]:
            if side == "BUY":
                if b["low"] <= s:
                    outcome = "STOP"
                    exit_px = s
                    exit_t = b["time"]
                    break
                if b["high"] >= t:
                    outcome = "TARGET"
                    exit_px = t
                    exit_t = b["time"]
                    break
            else:
                if b["high"] >= s:
                    outcome = "STOP"
                    exit_px = s
                    exit_t = b["time"]
                    break
                if b["low"] <= t:
                    outcome = "TARGET"
                    exit_px = t
                    exit_t = b["time"]
                    break

        r_res = ((exit_px - e) if side == "BUY" else (e - exit_px)) / rps
        hist_fired += 1
        hist_total_r += r_res
        if outcome == "TARGET":
            hist_target += 1
        elif outcome == "STOP":
            hist_stop += 1
        else:
            hist_neither += 1

        hist_sessions.append(
            {
                "date": d,
                "entry_time": trig_bar["time"],
                "entry": round_tick(e),
                "stop": round_tick(s),
                "target": round_tick(t),
                "exit": round_tick(exit_px),
                "exit_time": exit_t,
                "outcome": outcome,
                "r_multiple": round(float(r_res), 2),
            }
        )

    hist_sessions.reverse()  # Newest first
    hist_win_rate = round((hist_target / hist_fired) * 100, 1) if hist_fired > 0 else 0.0

    # Human-readable verdict matching the PDF spirit
    resolved = tgt_pct + stp_pct
    win_share = (tgt_pct / resolved) if resolved > 0 else 0.5
    if expected_r >= 0.18 and win_share >= 0.52:
        verdict = "Historical edge"
        verdict_tone = "good"
        verdict_detail = f"Positive expectancy ({expected_r:+.2f}R/trade) across {replays:,} replays. Manage size strictly."
    elif expected_r >= 0.05:
        verdict = "Mild edge"
        verdict_tone = "good"
        verdict_detail = f"Slight tilt toward target ({expected_r:+.2f}R/trade), though slippage & NSE charges can erase thin edges."
    elif expected_r <= -0.10:
        verdict = "Unfavorable odds"
        verdict_tone = "bad"
        verdict_detail = f"Stop hits dominate in this setup ({expected_r:+.2f}R/trade). Consider skipping or adjusting R:R."
    else:
        verdict = "Close to a coin flip"
        verdict_tone = "neutral"
        verdict_detail = f"Target ({tgt_pct}%) and stop ({stp_pct}%) are tightly balanced ({expected_r:+.2f}R/trade). Trade selectively."

    return {
        "symbol": symbol,
        "side": side,
        "replays": replays,
        "seed": int(seed),
        "entry_price": round_tick(entry_price),
        "stop_price": round_tick(stop_price),
        "target_price": round_tick(target_price),
        "entry_time": entry_time,
        "flat_by": flat_by,
        "sessions_analyzed": len(session_dates),
        "target_first_pct": tgt_pct,
        "stop_first_pct": stp_pct,
        "still_open_pct": open_pct,
        "expected_r": expected_r,
        "median_close_price": median_final,
        "verdict": verdict,
        "verdict_tone": verdict_tone,
        "verdict_detail": verdict_detail,
        "fan_chart": {
            "labels": time_labels,
            "p10": p10,
            "p25": p25,
            "p50": p50,
            "p75": p75,
            "p90": p90,
            "target": round_tick(target_price),
            "stop": round_tick(stop_price),
            "entry": round_tick(entry_price),
            "sample_paths": sample_paths,
        },
        "historical": {
            "sessions_checked": len(session_dates),
            "fired_count": hist_fired,
            "target_count": hist_target,
            "stop_count": hist_stop,
            "neither_count": hist_neither,
            "target_rate_pct": hist_win_rate,
            "avg_r": round(hist_total_r / hist_fired, 2) if hist_fired > 0 else 0.0,
            "recent_sessions": hist_sessions[:25],
        },
        "disclaimer": "A simulation, not a prediction. The future can do things the last 60 sessions never did. Treat these odds as a reality check, never a promise.",
    }
