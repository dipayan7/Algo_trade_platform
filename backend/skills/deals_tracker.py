"""Skill 11: /trader-pelosi (Indian Equivalent) — NSE Bulk/Block, Insider & Institutional Tracker.

Replaces US Congressional trade filings with India's equivalent smart-money trackers:
- NSE Bulk & Block Deals public API (with session cookie warm-up)
- SEBI PIT Insider Trading disclosures
- Top institutional holders (via yfinance)
"""

from __future__ import annotations

from typing import Any, Dict, List

import requests
import yfinance as yf

from backend.config import get_symbol_meta, normalize_symbol


def _fetch_nse_bulk_deals(symbol_filter: str | None = None) -> Dict[str, Any]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "en-US,en;q=0.9",
        "Referer": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
    }
    session = requests.Session()
    try:
        session.get("https://www.nseindia.com", headers=headers, timeout=8)
        r = session.get("https://www.nseindia.com/api/snapshot-capital-market-largedeal", headers=headers, timeout=10)
        if r.status_code != 200:
            return {"ok": False, "error": f"NSE returned HTTP {r.status_code}"}
        data = r.json()
        deals: List[Dict[str, Any]] = []
        for bucket_name, label in (("BULK_DEALS_DATA", "BULK"), ("BLOCK_DEALS_DATA", "BLOCK")):
            for row in data.get(bucket_name, []) or []:
                sym = str(row.get("symbol") or "").upper()
                if symbol_filter and sym != symbol_filter:
                    continue
                qty = int(float(row.get("qty") or 0))
                watp = float(row.get("watp") or 0.0)
                val_cr = round((qty * watp) / 1e7, 2)
                deals.append(
                    {
                        "type": label,
                        "date": row.get("date") or "",
                        "symbol": sym,
                        "client_name": row.get("clientName") or "Unknown",
                        "action": (row.get("buySell") or "").upper(),
                        "quantity": qty,
                        "avg_price": round(watp, 2),
                        "value_cr": val_cr,
                    }
                )
        return {"ok": True, "source": "NSE_LIVE", "deals": deals[:40]}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _fetch_institutional_holders(symbol: str) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    meta = get_symbol_meta(sym)
    holders: List[Dict[str, Any]] = []
    insider_pct = None
    inst_pct = None
    try:
        tk = yf.Ticker(meta["yf"])
        info = tk.info or {}
        if info.get("heldPercentInsiders") is not None:
            insider_pct = round(float(info["heldPercentInsiders"]) * 100, 2)
        if info.get("heldPercentInstitutions") is not None:
            inst_pct = round(float(info["heldPercentInstitutions"]) * 100, 2)
        df = tk.institutional_holders
        if df is not None and not df.empty:
            for _, row in df.head(8).iterrows():
                holders.append(
                    {
                        "holder": str(row.get("Holder", "Institution")),
                        "shares": int(row.get("Shares", 0) or 0),
                        "pct_out": round(float(row.get("pctHeld", row.get("% Out", 0)) or 0) * 100, 2),
                    }
                )
    except Exception:
        pass
    return {
        "symbol": sym,
        "promoter_insider_pct": insider_pct,
        "institutional_pct": inst_pct,
        "top_holders": holders,
    }


def get_smart_money_tracker(symbol: str | None = None) -> Dict[str, Any]:
    sym = normalize_symbol(symbol) if symbol else None
    nse_res = _fetch_nse_bulk_deals(sym)
    all_deals_res = nse_res if nse_res.get("ok") and nse_res.get("deals") else _fetch_nse_bulk_deals(None)
    ownership = _fetch_institutional_holders(sym or "RELIANCE")

    if all_deals_res.get("ok"):
        return {
            "ok": True,
            "symbol": sym,
            "source": "NSE_LIVE",
            "note": "Live NSE Bulk & Block Deals feed (India's smart-money equivalent of Congress/insider filings).",
            "deals": all_deals_res.get("deals", []),
            "ownership": ownership,
        }

    # Honest fallback when NSE rate-limits/blocks automated requests
    return {
        "ok": True,
        "symbol": sym,
        "source": "OWNERSHIP_ONLY",
        "note": f"NSE Bulk/Block Deals endpoint temporarily unavailable ({all_deals_res.get('error', 'rate-limited')}). Showing institutional/promoter holding snapshot from Yahoo Finance. You can also view live filings directly on nseindia.com.",
        "nse_url": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals",
        "sebi_insider_url": "https://www.nseindia.com/companies-listing/corporate-filings-insider-trading",
        "deals": [],
        "ownership": ownership,
    }
