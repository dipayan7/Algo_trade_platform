"""Skill 2: /trader-news — India News & Corporate Announcements Monitor.

Pulls newest-first headlines for NSE equities via Google News RSS (India edition)
and Yahoo Finance news, then tags each item by what moves Indian stocks:
EARNINGS/RESULTS, ORDER_WIN, SEBI/REGULATORY, DIVIDEND/BONUS, ANALYST, MACRO/RBI, INSIDER/BLOCK.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import Any, Dict, List
from urllib.parse import quote_plus

import requests
import yfinance as yf

from backend.config import get_symbol_meta, load_env_file, normalize_symbol

CATALYST_RULES = [
    ("EARNINGS", r"\b(q[1-4]|quarter|earnings|results|net profit|revenue|ebitda|pat\b|guidance)\b", "warn"),
    ("ORDER_WIN", r"\b(order|contract|bagged|wins|deal worth|awarded|tender|l1 bidder|crore order)\b", "good"),
    ("DIVIDEND", r"\b(dividend|bonus|buyback|stock split|record date|interim)\b", "good"),
    ("REGULATORY", r"\b(sebi|rbi|penalty|fine|notice|raid|probe|ban|approval|usfda|court|tax demand)\b", "bad"),
    ("INSIDER_BLOCK", r"\b(bulk deal|block deal|promoter|stake|pledge|insider|fii|dii|fund raise|qip)\b", "info"),
    ("ANALYST", r"\b(buy rating|sell rating|upgrade|downgrade|target price|brokerage|goldman|morgan|jefferies|clsa|motilal|icici sec)\b", "info"),
    ("MACRO", r"\b(nifty|sensex|repo rate|inflation|gdp|rupee|fed|crude|tariff|budget)\b", "neutral"),
]


def _tag_headline(title: str) -> Dict[str, str]:
    text = title.lower()
    for tag, pattern, tone in CATALYST_RULES:
        if re.search(pattern, text):
            return {"tag": tag, "tone": tone}
    return {"tag": "GENERAL", "tone": "neutral"}


def fetch_symbol_news(symbol: str, limit: int = 12) -> Dict[str, Any]:
    sym = normalize_symbol(symbol)
    meta = get_symbol_meta(sym)
    env = load_env_file()
    ua = env.get("TRADER_USER_AGENT", "BharatTrader/1.0")
    items: List[Dict[str, Any]] = []
    seen_titles = set()
    sources = []

    # 1. Google News RSS (India English — fast, free, NSE-specific)
    try:
        query = quote_plus(f'"{meta["name"].split()[0]}" {sym} NSE share OR stock')
        rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
        resp = requests.get(rss_url, headers={"User-Agent": ua}, timeout=8)
        if resp.status_code == 200:
            root = ET.fromstring(resp.text)
            for node in root.findall(".//item")[:limit]:
                title = (node.findtext("title") or "").strip()
                link = (node.findtext("link") or "").strip()
                pub = (node.findtext("pubDate") or "").strip()
                src_el = node.find("source")
                publisher = src_el.text.strip() if src_el is not None and src_el.text else "Google News IN"
                norm_title = title.lower()[:60]
                if not title or norm_title in seen_titles:
                    continue
                seen_titles.add(norm_title)
                tag_info = _tag_headline(title)
                items.append(
                    {
                        "title": title,
                        "publisher": publisher,
                        "link": link,
                        "published": pub,
                        "tag": tag_info["tag"],
                        "tone": tag_info["tone"],
                        "source": "GOOGLE_NEWS_IN",
                    }
                )
            if items:
                sources.append("GOOGLE_NEWS_IN")
    except Exception:
        pass

    # 2. yfinance news supplement
    if len(items) < limit:
        try:
            t = yf.Ticker(meta["yf"])
            yf_news = t.news or []
            for n in yf_news[:limit]:
                content = n.get("content", {}) if isinstance(n.get("content"), dict) else {}
                title = (content.get("title") or n.get("title") or "").strip()
                if not title or title.lower()[:60] in seen_titles:
                    continue
                seen_titles.add(title.lower()[:60])
                link = (
                    (content.get("canonicalUrl") or {}).get("url")
                    or n.get("link")
                    or ""
                )
                publisher = (
                    (content.get("provider") or {}).get("displayName")
                    or n.get("publisher")
                    or "Yahoo Finance"
                )
                pub = content.get("pubDate") or ""
                if not pub and n.get("providerPublishTime"):
                    pub = datetime.fromtimestamp(n["providerPublishTime"]).strftime("%Y-%m-%d %H:%M")
                tag_info = _tag_headline(title)
                items.append(
                    {
                        "title": title,
                        "publisher": publisher,
                        "link": link,
                        "published": pub,
                        "tag": tag_info["tag"],
                        "tone": tag_info["tone"],
                        "source": "YAHOO_NEWS",
                    }
                )
            if yf_news:
                sources.append("YAHOO_NEWS")
        except Exception:
            pass

    earnings_warning = any(i["tag"] == "EARNINGS" for i in items[:5])
    reg_warning = any(i["tag"] == "REGULATORY" for i in items[:5])
    warning_msg = None
    if earnings_warning:
        warning_msg = f"Results/earnings headlines detected for {sym}. Check result dates — intraday gaps spike around earnings."
    elif reg_warning:
        warning_msg = f"Regulatory/SEBI/legal news flagged for {sym}. Review before sizing a position."

    return {
        "symbol": sym,
        "name": meta["name"],
        "count": len(items[:limit]),
        "sources": sources or ["NONE"],
        "earnings_warning": earnings_warning,
        "regulatory_warning": reg_warning,
        "warning": warning_msg,
        "items": items[:limit],
    }
