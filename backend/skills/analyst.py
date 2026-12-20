"""Skill 10: /trader-analyst — Indian Equity Fundamentals & Quarterly Results Analyst."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

import yfinance as yf

from backend.config import IST, get_symbol_meta, normalize_symbol


def _to_crores(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
        if num != num:  # NaN
            return None
        return round(num / 1e7, 2)  # 1 Crore = 10,000,000 INR
    except Exception:
        return None


def _safe_float(val: Any, digits: int = 2) -> float | None:
    try:
        num = float(val)
        if num != num:
            return None
        return round(num, digits)
    except Exception:
        return None


def analyze_fundamentals(symbol: str) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    meta = get_symbol_meta(sym)
    try:
        tk = yf.Ticker(meta["yf"])
        info = tk.info or {}

        next_earnings = None
        days_to_earnings = None
        try:
            cal = tk.calendar
            if isinstance(cal, dict) and cal.get("Earnings Date"):
                ed = cal["Earnings Date"][0]
                if hasattr(ed, "strftime"):
                    next_earnings = ed.strftime("%Y-%m-%d")
                    dt_obj = datetime(ed.year, ed.month, ed.day, tzinfo=IST)
                    days_to_earnings = (dt_obj.date() - datetime.now(IST).date()).days
        except Exception:
            pass

        quarterly: List[Dict[str, Any]] = []
        try:
            qfin = tk.quarterly_financials
            if qfin is not None and not qfin.empty:
                rev_row = next((r for r in ("Total Revenue", "Operating Revenue") if r in qfin.index), None)
                ni_row = next((r for r in ("Net Income", "Net Income Common Stockholders") if r in qfin.index), None)
                for col in list(qfin.columns)[:6]:
                    lbl = col.strftime("%b %Y") if hasattr(col, "strftime") else str(col)[:10]
                    rev = _to_crores(qfin.loc[rev_row, col]) if rev_row else None
                    ni = _to_crores(qfin.loc[ni_row, col]) if ni_row else None
                    quarterly.append({"period": lbl, "revenue_cr": rev, "net_profit_cr": ni})
                quarterly.reverse()
        except Exception:
            pass

        rev_growth = _safe_float((info.get("revenueGrowth") or 0) * 100, 1) if info.get("revenueGrowth") is not None else None
        earn_growth = _safe_float((info.get("earningsGrowth") or 0) * 100, 1) if info.get("earningsGrowth") is not None else None
        roe = _safe_float((info.get("returnOnEquity") or 0) * 100, 1) if info.get("returnOnEquity") is not None else None
        pm = _safe_float((info.get("profitMargins") or 0) * 100, 1) if info.get("profitMargins") is not None else None
        div_y = _safe_float((info.get("dividendYield") or 0) * 100, 2) if info.get("dividendYield") is not None else None
        if div_y and div_y > 15:  # yfinance occasionally returns percentage already
            div_y = round(div_y / 100.0, 2)

        return {
            "ok": True,
            "symbol": sym,
            "name": info.get("longName") or meta["name"],
            "sector": info.get("sector") or meta["sector"],
            "industry": info.get("industry") or "",
            "source": "YAHOO_FINANCE",
            "market_cap_cr": _to_crores(info.get("marketCap")),
            "pe_trailing": _safe_float(info.get("trailingPE")),
            "pe_forward": _safe_float(info.get("forwardPE")),
            "pb_ratio": _safe_float(info.get("priceToBook")),
            "eps_ttm": _safe_float(info.get("trailingEps")),
            "beta": _safe_float(info.get("beta")),
            "week_52_high": _safe_float(info.get("fiftyTwoWeekHigh")),
            "week_52_low": _safe_float(info.get("fiftyTwoWeekLow")),
            "avg_volume": int(info.get("averageVolume") or 0),
            "revenue_growth_pct": rev_growth,
            "earnings_growth_pct": earn_growth,
            "profit_margin_pct": pm,
            "roe_pct": roe,
            "dividend_yield_pct": div_y,
            "debt_to_equity": _safe_float(info.get("debtToEquity")),
            "next_earnings_date": next_earnings,
            "days_to_earnings": days_to_earnings,
            "earnings_imminent": (days_to_earnings is not None and 0 <= days_to_earnings <= 7),
            "summary": (info.get("longBusinessSummary") or "")[:420],
            "quarterly": quarterly,
            "analyst_target": _safe_float(info.get("targetMeanPrice")),
            "recommendation": (info.get("recommendationKey") or "").upper() or None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "symbol": sym,
            "name": meta["name"],
            "sector": meta["sector"],
            "error": f"Could not load fundamentals: {exc}",
            "quarterly": [],
        }
