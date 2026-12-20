"""Core sanity tests for BharatTrader Indian-market algo platform."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.broker.dhan_client import DhanClient
from backend.broker.paper_broker import close_paper_position, place_paper_bracket_order, reset_paper_account
from backend.config import calculate_intraday_charges, get_market_status, round_tick
from backend.data.market_data import _synthetic_intraday_bars, attach_vwap
from backend.skills.budget_risk import evaluate_risk_guards, size_trade_budget
from backend.skills.entry_exit import plan_entry, plan_exit
from backend.skills.timemachine import run_time_machine


def test_tick_rounding():
    assert round_tick(1285.03) == 1285.05
    assert round_tick(1285.01) == 1285.00
    assert round_tick(100.075) == 100.10


def test_indian_charges():
    ch = calculate_intraday_charges(1000.0, 1020.0, 50, side="BUY")
    assert ch["brokerage"] > 0
    assert ch["stt"] > 0
    assert ch["gst"] > 0
    assert ch["total"] > ch["brokerage"]


def test_entry_exit_and_timemachine():
    bars = attach_vwap(_synthetic_intraday_bars("RELIANCE", days=25))
    latest_date = bars[-1]["date"]
    sess = [b for b in bars if b["date"] == latest_date]
    entry = plan_entry("RELIANCE", sess, or_minutes=30)
    assert entry["ok"]
    assert entry["or_high"] > entry["or_low"]

    ex = plan_exit(entry, stop_mode="or-mid", target_r=1.5)
    assert ex["valid"], f"Exit plan invalid: {ex['errors']}"
    if ex["side"] == "BUY":
        assert ex["stop_price"] < ex["entry_price"] < ex["target_price"]
    else:
        assert ex["target_price"] < ex["entry_price"] < ex["stop_price"]

    tm = run_time_machine(
        "RELIANCE",
        bars,
        entry_price=ex["entry_price"],
        stop_price=ex["stop_price"],
        target_price=ex["target_price"],
        side=ex["side"],
        entry_time=entry["entry_time"],
        replays=2000,
        seed=19,
    )
    total_pct = tm["target_first_pct"] + tm["stop_first_pct"] + tm["still_open_pct"]
    assert 99.5 <= total_pct <= 100.5, f"Probabilities should sum to 100%, got {total_pct}"
    assert len(tm["fan_chart"]["p50"]) == len(tm["fan_chart"]["labels"])
    assert len(tm["fan_chart"]["sample_paths"]) > 0


def test_budget_risk_and_dhan_payload():
    bars = attach_vwap(_synthetic_intraday_bars("HDFCBANK", days=5))
    sess = [b for b in bars if b["date"] == bars[-1]["date"]]
    entry = plan_entry("HDFCBANK", sess, or_minutes=30)
    ex = plan_exit(entry, stop_mode="or-mid", target_r=1.5)
    cfg = {
        "paper": True,
        "budget_inr": 100000,
        "max_loss_per_trade_inr": 1000,
        "max_daily_loss_inr": 3000,
        "max_capital_per_trade_inr": 50000,
        "max_trades_per_day": 3,
        "min_reward_to_risk": 1.0,
        "allow_short": False,
        "allow_margin": False,
        "flat_by": "15:15",
        "no_entries_before": "09:45",
        "no_entries_after": "14:45",
        "dhan_use_super_order": True,
        "dhan_product_type": "INTRADAY",
        "dhan_exchange_segment": "NSE_EQ",
    }
    budget = size_trade_budget("HDFCBANK", ex, cfg=cfg)
    assert budget["loss_at_stop_inr"] <= 1000.5
    assert budget["dhan_order_preview"]["endpoint"] == "/super/orders"
    assert budget["dhan_order_preview"]["payload"]["securityId"] == "1333"

    risk = evaluate_risk_guards("HDFCBANK", ex, budget, cfg=cfg, ignore_market_window=True)
    assert risk["verdict"] in ("PASS", "BLOCK")

    # Market status check
    mkt = get_market_status(cfg)
    assert "IST" in mkt["now_ist"]

    # Dhan payload builder (without network)
    dc = DhanClient(client_id="TEST", access_token="TEST")
    built = dc.build_order_payload("RELIANCE", "BUY", 5, 1300.0, 1285.0, 1322.5, use_super_order=True)
    assert built["endpoint"] == "/super/orders"
    assert built["payload"]["targetPrice"] == 1322.5
    assert built["payload"]["stopLossPrice"] == 1285.0


def test_paper_lifecycle():
    reset_paper_account(100000)
    res = place_paper_bracket_order("TCS", "BUY", 5, 4000.0, 3960.0, 4080.0, setup="ORB_LONG")
    assert res["ok"]
    pid = res["position"]["position_id"]
    closed = close_paper_position(pid, 4080.0, reason="TARGET")
    assert closed["ok"]
    assert closed["trade"]["net_pnl"] > 0
    # Restore clean paper account
    reset_paper_account(100000)


if __name__ == "__main__":
    test_tick_rounding()
    test_indian_charges()
    test_entry_exit_and_timemachine()
    test_budget_risk_and_dhan_payload()
    test_paper_lifecycle()
    print("ALL TESTS PASSED")
