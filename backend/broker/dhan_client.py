"""DhanHQ v2 REST API client (direct HTTP, zero fragile SDK breakage).

Supports:
- Fund limit & account health check (GET /v2/fundlimit)
- Orders list, placement, cancellation (/v2/orders)
- Super Orders / Bracket Orders (POST /v2/super/orders)
- Positions (GET /v2/positions)
- Historical & Intraday charts (/v2/charts/historical, /v2/charts/intraday)
- Dynamic Scrip Master CSV sync (NSE_EQ symbol -> securityId mapping)
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import requests

from backend.config import (
    IST,
    NSE_UNIVERSE,
    TRADER_DIR,
    get_symbol_meta,
    load_env_file,
    normalize_symbol,
)

DHAN_BASE_URL = "https://api.dhan.co/v2"
SCRIP_MASTER_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
SCRIP_CACHE_FILE = TRADER_DIR / "dhan_scrip_cache.json"


class DhanClient:
    def __init__(self, client_id: str | None = None, access_token: str | None = None):
        env = load_env_file()
        self.client_id = (client_id if client_id is not None else env.get("DHAN_CLIENT_ID", "")).strip()
        self.access_token = (access_token if access_token is not None else env.get("DHAN_ACCESS_TOKEN", "")).strip()
        self.timeout = 15
        self._scrip_map: Optional[Dict[str, str]] = None

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id and self.access_token)

    def _headers(self) -> Dict[str, str]:
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "access-token": self.access_token,
            "client-id": self.client_id,
        }

    def _request(self, method: str, path: str, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        if not self.is_configured:
            return {"ok": False, "error": "DhanHQ credentials not configured. Add Client ID and Access Token in Config & Dhan API."}
        url = f"{DHAN_BASE_URL}{path}"
        try:
            resp = requests.request(
                method,
                url,
                headers=self._headers(),
                json=payload if payload is not None else None,
                timeout=self.timeout,
            )
            try:
                data = resp.json()
            except Exception:
                data = {"raw": resp.text[:500]}

            if resp.status_code in (200, 201, 202):
                return {"ok": True, "status_code": resp.status_code, "data": data}
            err_msg = (
                data.get("errorMessage")
                or data.get("remarks")
                or data.get("message")
                or f"HTTP {resp.status_code}"
            )
            return {
                "ok": False,
                "status_code": resp.status_code,
                "error": str(err_msg),
                "data": data,
            }
        except requests.RequestException as exc:
            return {"ok": False, "error": f"Network error reaching DhanHQ API: {exc}"}

    # ------------------------------------------------------------------
    # Scrip Master (symbol -> securityId)
    # ------------------------------------------------------------------
    def load_scrip_map(self) -> Dict[str, str]:
        if self._scrip_map is not None:
            return self._scrip_map
        mapping = {sym: meta["dhan_id"] for sym, meta in NSE_UNIVERSE.items() if meta.get("dhan_id")}
        if SCRIP_CACHE_FILE.exists():
            try:
                cached = json.loads(SCRIP_CACHE_FILE.read_text(encoding="utf-8"))
                if isinstance(cached, dict) and cached.get("map"):
                    mapping.update(cached["map"])
            except Exception:
                pass
        self._scrip_map = mapping
        return mapping

    def resolve_security_id(self, symbol: str) -> str:
        sym = normalize_symbol(symbol)
        mapping = self.load_scrip_map()
        if sym in mapping and mapping[sym]:
            return str(mapping[sym])
        # Legacy alias check
        if sym == "TMPV" and "TATAMOTORS" in mapping:
            return str(mapping["TATAMOTORS"])
        return str(get_symbol_meta(sym).get("dhan_id", ""))

    def sync_scrip_master(self) -> Dict[str, Any]:
        """Download Dhan's public scrip master CSV and cache NSE_EQ mappings."""
        try:
            resp = requests.get(SCRIP_MASTER_URL, timeout=45)
            resp.raise_for_status()
            reader = csv.DictReader(io.StringIO(resp.text))
            mapping: Dict[str, str] = {}
            for row in reader:
                exch = (row.get("SEM_EXM_EXCH_ID") or "").strip().upper()
                seg = (row.get("SEM_SEGMENT") or "").strip().upper()
                instr = (row.get("SEM_INSTRUMENT_NAME") or "").strip().upper()
                series = (row.get("SEM_SERIES") or "").strip().upper()
                if exch == "NSE" and seg == "E" and instr == "EQUITY" and series in ("EQ", ""):
                    tsym = (row.get("SEM_TRADING_SYMBOL") or "").strip().upper()
                    sec_id = (row.get("SEM_SMST_SECURITY_ID") or "").strip()
                    if tsym and sec_id:
                        # Clean trailing -EQ if present
                        clean = tsym[:-3] if tsym.endswith("-EQ") else tsym
                        mapping[clean] = sec_id
            TRADER_DIR.mkdir(parents=True, exist_ok=True)
            SCRIP_CACHE_FILE.write_text(
                json.dumps(
                    {
                        "synced_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST"),
                        "count": len(mapping),
                        "map": mapping,
                    }
                ),
                encoding="utf-8",
            )
            self._scrip_map = mapping
            return {"ok": True, "count": len(mapping), "synced_at": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")}
        except Exception as exc:
            return {"ok": False, "error": f"Failed to sync Dhan scrip master: {exc}"}

    def get_scrip_cache_info(self) -> Dict[str, Any]:
        if SCRIP_CACHE_FILE.exists():
            try:
                cached = json.loads(SCRIP_CACHE_FILE.read_text(encoding="utf-8"))
                return {
                    "synced": True,
                    "count": cached.get("count", len(cached.get("map", {}))),
                    "synced_at": cached.get("synced_at"),
                }
            except Exception:
                pass
        return {"synced": False, "count": len(self.load_scrip_map()), "synced_at": None}

    # ------------------------------------------------------------------
    # Account, Funds, Positions, Orders
    # ------------------------------------------------------------------
    def get_fund_limit(self) -> Dict[str, Any]:
        res = self._request("GET", "/fundlimit")
        if not res["ok"]:
            return res
        d = res["data"]
        # Dhan API historically spells it `availabelBalance`
        available = d.get("availabelBalance", d.get("availableBalance", 0.0))
        return {
            "ok": True,
            "data": {
                "dhan_client_id": d.get("dhanClientId", ""),
                "available_balance": round(float(available or 0.0), 2),
                "sod_limit": round(float(d.get("sodLimit", 0.0) or 0.0), 2),
                "collateral_amount": round(float(d.get("collateralAmount", 0.0) or 0.0), 2),
                "utilized_amount": round(float(d.get("utilizedAmount", 0.0) or 0.0), 2),
                "withdrawable_balance": round(float(d.get("withdrawableBalance", 0.0) or 0.0), 2),
                "raw": d,
            },
        }

    def test_connection(self) -> Dict[str, Any]:
        res = self.get_fund_limit()
        if not res["ok"]:
            return res
        return {
            "ok": True,
            "message": "Connected to DhanHQ v2 API",
            "funds": res["data"],
        }

    def get_orders(self) -> Dict[str, Any]:
        return self._request("GET", "/orders")

    def get_positions(self) -> Dict[str, Any]:
        return self._request("GET", "/positions")

    def cancel_order(self, order_id: str) -> Dict[str, Any]:
        return self._request("DELETE", f"/orders/{order_id}")

    def build_order_payload(
        self,
        symbol: str,
        side: str,
        quantity: int,
        entry_price: float,
        stop_price: float | None = None,
        target_price: float | None = None,
        order_type: str = "LIMIT",
        product_type: str = "INTRADAY",
        exchange_segment: str = "NSE_EQ",
        use_super_order: bool = True,
        trailing_jump: float = 0.0,
    ) -> Dict[str, Any]:
        sec_id = self.resolve_security_id(symbol)
        corr_id = f"BT-{uuid.uuid4().hex[:10]}"
        if use_super_order and stop_price and target_price:
            return {
                "endpoint": "/super/orders",
                "payload": {
                    "dhanClientId": self.client_id or "<YOUR_DHAN_CLIENT_ID>",
                    "correlationId": corr_id,
                    "transactionType": side.upper(),
                    "exchangeSegment": exchange_segment,
                    "productType": product_type,
                    "orderType": order_type.upper(),
                    "validity": "DAY",
                    "securityId": sec_id or "<SECURITY_ID>",
                    "quantity": int(quantity),
                    "price": round(float(entry_price), 2) if order_type.upper() == "LIMIT" else 0.0,
                    "targetPrice": round(float(target_price), 2),
                    "stopLossPrice": round(float(stop_price), 2),
                    "trailingJump": round(float(trailing_jump), 2),
                },
            }
        return {
            "endpoint": "/orders",
            "payload": {
                "dhanClientId": self.client_id or "<YOUR_DHAN_CLIENT_ID>",
                "correlationId": corr_id,
                "transactionType": side.upper(),
                "exchangeSegment": exchange_segment,
                "productType": product_type,
                "orderType": order_type.upper(),
                "validity": "DAY",
                "securityId": sec_id or "<SECURITY_ID>",
                "quantity": int(quantity),
                "disclosedQuantity": 0,
                "price": round(float(entry_price), 2) if order_type.upper() == "LIMIT" else 0.0,
                "triggerPrice": 0.0,
            },
        }

    def place_order(
        self,
        symbol: str,
        side: str,
        quantity: int,
        entry_price: float,
        stop_price: float | None = None,
        target_price: float | None = None,
        order_type: str = "LIMIT",
        product_type: str = "INTRADAY",
        exchange_segment: str = "NSE_EQ",
        use_super_order: bool = True,
        trailing_jump: float = 0.0,
    ) -> Dict[str, Any]:
        sec_id = self.resolve_security_id(symbol)
        if not sec_id:
            return {"ok": False, "error": f"No Dhan securityId found for {symbol}. Run 'Sync Scrip Master' in Config."}
        built = self.build_order_payload(
            symbol=symbol,
            side=side,
            quantity=quantity,
            entry_price=entry_price,
            stop_price=stop_price,
            target_price=target_price,
            order_type=order_type,
            product_type=product_type,
            exchange_segment=exchange_segment,
            use_super_order=use_super_order,
            trailing_jump=trailing_jump,
        )
        res = self._request("POST", built["endpoint"], built["payload"])
        res["endpoint"] = built["endpoint"]
        res["payload_sent"] = {**built["payload"], "dhanClientId": "***" if self.client_id else ""}
        return res

    # ------------------------------------------------------------------
    # Historical & Intraday Candles
    # ------------------------------------------------------------------
    def get_intraday_bars(self, symbol: str, interval: str = "5", days_back: int = 30) -> Dict[str, Any]:
        if not self.is_configured:
            return {"ok": False, "error": "DhanHQ credentials not configured"}
        sec_id = self.resolve_security_id(symbol)
        if not sec_id:
            return {"ok": False, "error": f"Missing securityId for {symbol}"}
        now = datetime.now(IST)
        start = now - timedelta(days=min(85, days_back))
        payload = {
            "securityId": sec_id,
            "exchangeSegment": "NSE_EQ",
            "instrument": "EQUITY",
            "interval": str(interval),
            "oi": False,
            "fromDate": start.strftime("%Y-%m-%d 09:15:00"),
            "toDate": now.strftime("%Y-%m-%d 15:30:00"),
        }
        res = self._request("POST", "/charts/intraday", payload)
        if not res["ok"]:
            return res
        d = res["data"]
        ts_list = d.get("timestamp") or []
        opens = d.get("open") or []
        highs = d.get("high") or []
        lows = d.get("low") or []
        closes = d.get("close") or []
        vols = d.get("volume") or []
        bars: List[Dict[str, Any]] = []
        for i in range(min(len(ts_list), len(opens), len(highs), len(lows), len(closes))):
            dt = datetime.fromtimestamp(float(ts_list[i]), tz=IST)
            bars.append(
                {
                    "ts": int(ts_list[i]),
                    "datetime": dt.strftime("%Y-%m-%d %H:%M"),
                    "date": dt.strftime("%Y-%m-%d"),
                    "time": dt.strftime("%H:%M"),
                    "open": round(float(opens[i]), 2),
                    "high": round(float(highs[i]), 2),
                    "low": round(float(lows[i]), 2),
                    "close": round(float(closes[i]), 2),
                    "volume": int(vols[i]) if i < len(vols) else 0,
                }
            )
        return {"ok": True, "bars": bars, "source": "DHAN_LIVE"}

    def get_daily_bars(self, symbol: str, days_back: int = 120) -> Dict[str, Any]:
        if not self.is_configured:
            return {"ok": False, "error": "DhanHQ credentials not configured"}
        sec_id = self.resolve_security_id(symbol)
        if not sec_id:
            return {"ok": False, "error": f"Missing securityId for {symbol}"}
        now = datetime.now(IST)
        start = now - timedelta(days=days_back)
        payload = {
            "securityId": sec_id,
            "exchangeSegment": "NSE_EQ",
            "instrument": "EQUITY",
            "expiryCode": 0,
            "oi": False,
            "fromDate": start.strftime("%Y-%m-%d"),
            "toDate": now.strftime("%Y-%m-%d"),
        }
        res = self._request("POST", "/charts/historical", payload)
        if not res["ok"]:
            return res
        d = res["data"]
        ts_list = d.get("timestamp") or []
        opens = d.get("open") or []
        highs = d.get("high") or []
        lows = d.get("low") or []
        closes = d.get("close") or []
        vols = d.get("volume") or []
        bars: List[Dict[str, Any]] = []
        for i in range(min(len(ts_list), len(opens), len(highs), len(lows), len(closes))):
            dt = datetime.fromtimestamp(float(ts_list[i]), tz=IST)
            bars.append(
                {
                    "ts": int(ts_list[i]),
                    "date": dt.strftime("%Y-%m-%d"),
                    "open": round(float(opens[i]), 2),
                    "high": round(float(highs[i]), 2),
                    "low": round(float(lows[i]), 2),
                    "close": round(float(closes[i]), 2),
                    "volume": int(vols[i]) if i < len(vols) else 0,
                }
            )
        return {"ok": True, "bars": bars, "source": "DHAN_LIVE"}
