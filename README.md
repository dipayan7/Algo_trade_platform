# BharatTrader — Indian Market Algo Trading Platform (NSE · DhanHQ v2)

An Indian-market (**NSE · IST · `₹` INR**) adaptation of the 11-skill **Day Trader Skill v2** workflow — built as a complete **Python logic engine + interactive Web UI** with **Paper Trading by default** and **DhanHQ v2 API** integration.

> **Educational software only · Not investment advice · Not a SEBI-registered adviser.**
> Most people who day trade lose money. Keep **Paper Trading Mode ON** while learning, testing, and reviewing results.

---

## Table of Contents

1. [Prerequisites](#1-prerequisites)
2. [Quick Start (Linux / macOS)](#2-quick-start-linux--macos)
3. [Manual Setup (Linux / macOS / Windows)](#3-manual-setup-linux--macos--windows)
4. [Connecting Your DhanHQ v2 API](#4-connecting-your-dhanhq-v2-api)
5. [Configuration & Risk Rules (`trader/config.json`)](#5-configuration--risk-rules-traderconfigjson)
6. [How to Use the Platform (Daily Workflow)](#6-how-to-use-the-platform-daily-workflow)
7. [Paper Trading vs Live Trading Safety](#7-paper-trading-vs-live-trading-safety)
8. [Mapping of All 11 Skills to the Indian Market](#8-mapping-of-all-11-skills-to-the-indian-market)
9. [Project Structure](#9-project-structure)
10. [Running Tests & Stopping the Server](#10-running-tests--stopping-the-server)
11. [Troubleshooting](#11-troubleshooting)

---

## 1. Prerequisites

- **Python 3.10 or newer** (tested on Python 3.12)
  ```bash
  python3 --version
  ```
- **Internet connection** (for live NSE prices via DhanHQ Data API or Yahoo Finance `.NS`, India news RSS, and Dhan scrip master sync)
- **Modern web browser** (Chrome, Edge, Firefox, Safari)
- **DhanHQ account (optional):** You do **not** need API keys to use Paper Trading, the Chart Scanner, the 10,000-replay Time Machine, or the News/Results/Alerts tools.

---

## 2. Quick Start (Linux / macOS)

Open a terminal inside this project folder (`algo_shares`):

```bash
chmod +x start.sh
./start.sh
```

What `start.sh` does automatically:
1. Creates a Python virtual environment (`.venv`) if it does not exist yet.
2. Installs all required packages from `requirements.txt`.
3. Creates `trader/config.json` from `trader/config.example.json` on first run.
4. Starts the FastAPI backend & Web UI at **`http://127.0.0.1:8000`**.

Then open **`http://127.0.0.1:8000`** in your browser.

To run on a different port:
```bash
PORT=8080 ./start.sh
```

---

## 3. Manual Setup (Linux / macOS / Windows)

If you prefer setting up the environment yourself (or are on Windows):

### Linux / macOS
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
cp -n trader/config.example.json trader/config.json
uvicorn backend.server:app --host 127.0.0.1 --port 8000
```

### Windows (PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (!(Test-Path trader\config.json)) { Copy-Item trader\config.example.json trader\config.json }
uvicorn backend.server:app --host 127.0.0.1 --port 8000
```

Then open **`http://127.0.0.1:8000`** in your browser.

---

## 4. Connecting Your DhanHQ v2 API

You can connect Dhan either from the **UI** (recommended) or by editing `trader/.env`.

### Step A: Generate Credentials on Dhan
1. Log in at **https://web.dhan.co**
2. Go to **My Profile → Access DhanHQ APIs**
3. Copy your **Client ID** and generate an **Access Token (JWT)**.

> **Important:** DhanHQ JWT access tokens expire every **24 hours**. When your token expires, generate a fresh one and paste it into the **Rules & Dhan API** tab.

### Step B: Add Credentials in BharatTrader (Recommended)
1. Open **`http://127.0.0.1:8000`** and go to the **Rules & Dhan API** tab.
2. Paste your **Dhan Client ID** and **Dhan Access Token (JWT)**.
3. Click **Save Credentials** (writes locally to `trader/.env` with `chmod 600` — git-ignored and **never** echoed back in plaintext).
4. Click **Test Connection** (verifies `GET https://api.dhan.co/v2/fundlimit` and shows your available balance).
5. Click **Sync Scrip Master** (downloads `api-scrip-master.csv` and caches **2,800+ NSE_EQ symbol → `securityId`** mappings inside `trader/dhan_scrip_cache.json`).

### Alternative: Manual `trader/.env` File
Copy `trader/.env.example` to `trader/.env` and fill in your values:
```env
DHAN_CLIENT_ID=your_client_id_here
DHAN_ACCESS_TOKEN=your_jwt_access_token_here
TRADER_USER_AGENT="BharatTrader/1.0 (personal-research)"
```
*(Never commit `trader/.env` or paste tokens into public chats/issues.)*

### Data APIs Plan Note (Free vs Paid Plan)
- Dhan's **Free Plan** supports trading endpoints (`/fundlimit`, `/orders`, `/super/orders`, `/positions`).
- Dhan's **Intraday/Historical Charts API** requires a paid **Data APIs Plan**.
- If you are on the Free Plan, BharatTrader **automatically falls back to free Yahoo Finance NSE (`.NS`) 5-minute (60-day) & daily data** and caches the Data APIs plan check for 30 minutes so scans stay fast.

### Live Order Requirement
- DhanHQ requires a **whitelisted Static IP** on your developer account for live REST order placement.

---

## 5. Configuration & Risk Rules (`trader/config.json`)

Edit these visually inside **Rules & Dhan API** (or directly in `trader/config.json`). Every order is re-checked server-side against these rules before execution.

| Setting | Default | Description |
|---|---|---|
| `paper` | `true` | **Paper Trading Mode.** Keep `true` until thoroughly tested. |
| `auto_paper_algo` | `false` | Optional background scanner that auto-enters top ORB setups **in Paper Mode only**. Disabled in Live mode. |
| `budget_inr` | `100000` | Starting paper capital / total trading budget (`₹`). |
| `max_loss_per_trade_inr` | `1000` | Max rupee loss allowed per trade (determines share quantity). |
| `max_daily_loss_inr` | `3000` | Hard daily loss cap; Risk Manager blocks new entries once reached. |
| `max_capital_per_trade_inr` | `50000` | Maximum capital allocated to any single trade (`₹`). |
| `max_trades_per_day` | `3` | Maximum new entries allowed per day. |
| `min_reward_to_risk` | `1.0` | Minimum acceptable R:R ratio. |
| `opening_range_minutes` | `30` | Opening Range length (`15`, `30`, `45`, or `60` min from `09:15 IST`). |
| `no_entries_before` / `after` | `09:45` – `14:45` | Allowed IST intraday entry window. |
| `flat_by` | `15:15` | Mandatory auto-square-off time (**before Dhan's 15:20 MIS auto square-off**). |
| `allow_short` | `false` | Enable intraday short-selling setups (`SELL`). |
| `allow_margin` | `false` | Enable intraday leverage multiplier (default `1.0×`). |
| `dhan_use_super_order` | `true` | Use DhanHQ v2 **Super Orders** (`POST /v2/super/orders`, bracket order with SL + Target). |
| `timemachine_replays` | `10000` | Number of Monte Carlo replays per trade plan. |
| `watchlist` | 30 Nifty stocks | Comma-separated NSE symbols scanned by `/trader-scanner`. |

---

## 6. How to Use the Platform (Daily Workflow)

1. **Live Desk & Active Bets**
   - Check the top header for **IST clock**, **NIFTY 50 / BANK NIFTY / INDIA VIX**, NSE session status, and **PAPER / DHAN LIVE** badge.
   - Click **Scan NSE Watchlist** to scan your watchlist for Opening-Range Breakouts (`ORB_LONG`, `ORB_SHORT`, `NEAR_OR_HIGH`).
   - Switch between **5m ORB** (with shaded Opening Range box, VWAP, volume) and **Daily** charts.
   - Watch open bets with live mark-to-market P&L, `SL → Target` visual gauge, **Equity Curve graph**, and the **Algo Brain Feed**.
2. **Chart Scanner**
   - Choose **Opening-Range Breakout (5-min)** or **Daily Setups (20D Breakout / Bull Flag / Oversold)**.
   - Filter by symbol/sector or setup type, inspect RVOL and sparklines, then click **Plan →**.
3. **Time Machine & 8-Step Plan**
   - Runs all 8 pipeline steps end-to-end: `Scanner → News → Entry → Exit → Time Machine (10,000 replays) → Budget → Risk → Broker Ticket`.
   - Inspect **Target first %**, **Stop first %**, **Still open at 15:15 IST %**, the **Monte Carlo fan chart**, **60-session historical replay**, and the Risk Manager checklist.
   - If Risk returns **`PASS`**, click **Review & Place Bracket Order →**.
   - In the confirmation modal, inspect the exact order summary & DhanHQ JSON payload, type **`YES`**, and click **Confirm & Execute Order**.
4. **Bets & History**
   - View open paper positions, closed trades with full Indian MIS charge breakdown (**brokerage, STT, NSE transaction fee, SEBI fee, stamp duty, GST**), order log, **CSV export**, **Reset Paper Account**, and live **DhanHQ Account Snapshot**.
5. **News, Results & Smart Money**
   - Catalyst-tagged India news (`/trader-news`), fundamentals + quarterly revenue/profit bar chart (`/trader-analyst`), and NSE Bulk/Block Deals + institutional/promoter ownership tracker (India equivalent of `/trader-pelosi`).
6. **Alerts & Bells**
   - Set custom `ABOVE` / `BELOW` price alerts and track IST session bells (`09:15`, `09:45`, `14:45`, `15:10`, `15:15`, `15:30`) with Web Audio chimes.

---

## 7. Paper Trading vs Live Trading Safety

- **Paper Mode is ON by default** (`"paper": true`). No real money is risked.
- **No order without your `YES`:** The backend (`POST /api/broker/execute`) rejects any order unless:
  1. The request explicitly contains `"confirm_text": "YES"`, **and**
  2. Server-side **Risk Manager** re-validation returns **`PASS`**.
- **Auto-Paper Algo** only operates when `paper: true` and the NSE entry window (`09:45–14:45 IST`) is open. It is strictly disabled in Live mode.
- **Before going live:** Confirm your Dhan static IP is whitelisted, your token is fresh, your `securityId`s are synced, and your risk limits in `trader/config.json` are tiny and comfortable.

---

## 8. Mapping of All 11 Skills to the Indian Market

| # | Original US Skill | BharatTrader (NSE / IST / `₹`) | File |
|---|---|---|---|
| 1 | `/trader-scanner` | NSE 5-min ORB & daily setup scanner | [scanner.py](backend/skills/scanner.py) |
| 2 | `/trader-news` | Google News India RSS + Yahoo Finance tagged by catalyst | [news_monitor.py](backend/skills/news_monitor.py) |
| 3 | `/trader-entry` | First 5-min close outside NSE opening range | [entry_exit.py](backend/skills/entry_exit.py) |
| 4 | `/trader-exit` | Stop/Target (`₹0.05` tick rounding), flat by `15:15 IST` | [entry_exit.py](backend/skills/entry_exit.py) |
| 5 | `/trader-timemachine` | 10,000 Monte Carlo replays + ~60-session backtest | [timemachine.py](backend/skills/timemachine.py) |
| 6 | `/trader-budget` | INR risk-based sizing + Dhan MIS statutory charge math | [budget_risk.py](backend/skills/budget_risk.py) |
| 7 | `/trader-risk` | Rule-by-rule `PASS` / `BLOCK` guardrails | [budget_risk.py](backend/skills/budget_risk.py) |
| 8 | `/trader-broker` | Paper engine + DhanHQ v2 Super Orders (`YES` gate) | [dhan_client.py](backend/broker/dhan_client.py), [paper_broker.py](backend/broker/paper_broker.py) |
| 9 | `/trader-alerts` | Stop/Target, IST session bells, custom price alerts | [alerts.py](backend/skills/alerts.py) |
| 10 | `/trader-analyst` | Market cap (₹ Cr), P/E, ROE, growth, quarterly chart | [analyst.py](backend/skills/analyst.py) |
| 11 | `/trader-pelosi` | NSE Bulk/Block Deals & institutional/promoter holdings | [deals_tracker.py](backend/skills/deals_tracker.py) |

---

## 9. Project Structure

```text
algo_shares/
├── start.sh                    # One-command launcher (Linux/macOS)
├── requirements.txt            # Python dependencies
├── README.md                   # Setup & usage guide
├── backend/
│   ├── server.py               # FastAPI server + background MTM/alert watcher
│   ├── config.py               # trader/config.json, IST market clock, MIS charge math
│   ├── storage.py              # Thread-safe JSON storage inside trader/
│   ├── pipeline.py             # 8-step end-to-end trade orchestrator
│   ├── broker/
│   │   ├── dhan_client.py      # DhanHQ v2 REST API + Scrip Master sync
│   │   └── paper_broker.py     # Paper account, SL/TGT/15:15 exits, equity curve
│   ├── data/
│   │   └── market_data.py      # DhanHQ Data -> Yahoo Finance (.NS) -> offline fallback
│   └── skills/
│       ├── scanner.py          # /trader-scanner
│       ├── news_monitor.py     # /trader-news
│       ├── entry_exit.py       # /trader-entry & /trader-exit
│       ├── timemachine.py      # /trader-timemachine (10,000 replays)
│       ├── budget_risk.py      # /trader-budget & /trader-risk
│       ├── alerts.py           # /trader-alerts
│       ├── analyst.py          # /trader-analyst
│       └── deals_tracker.py    # India /trader-pelosi
├── frontend/
│   ├── index.html              # Single-page dashboard UI
│   ├── css/styles.css          # Warm editorial + dark trading terminal theme
│   └── js/
│       ├── charts.js           # Zero-dependency HiDPI Canvas charts
│       └── app.js              # UI state, API calls, modals, Web Audio chimes
├── trader/                     # Runtime folder (config, paper ledger, logs, .env)
│   ├── config.example.json
│   └── .env.example
└── tests/
    └── test_core.py            # Core engine sanity tests
```

---

## 10. Running Tests & Stopping the Server

### Run Core Sanity Tests
```bash
.venv/bin/python tests/test_core.py
```
Expected output:
```text
ALL TESTS PASSED
```

### Check Frontend JavaScript Syntax (optional)
```bash
node --check frontend/js/charts.js && node --check frontend/js/app.js
```

### Stop the Running Server
- If started in the foreground: press **`Ctrl + C`**.
- If running in the background:
  ```bash
  pkill -f "uvicorn backend.server:app"
  ```

---

## 11. Troubleshooting

| Issue | Fix |
|---|---|
| `Address already in use` on port `8000` | Run `PORT=8080 ./start.sh` or stop the existing server with `pkill -f "uvicorn backend.server:app"`. |
| `python3: command not found` | Install Python 3.10+ from https://python.org (on Windows, check **"Add Python to PATH"** during install). |
| Dhan Test Connection fails / `401 Unauthorized` | Your DhanHQ JWT token expired (they expire every 24h). Generate a new one on `web.dhan.co` and save it in **Rules & Dhan API**. |
| `This API requires a Data APIs Plan` | Normal on Dhan's Free Plan. BharatTrader automatically uses Yahoo Finance (`.NS`) for charts/scanning while keeping Dhan order/funds/positions active. |
| Chart shows `SYNTHETIC_OFFLINE` | Both Dhan Data API and Yahoo Finance were unreachable (firewall/offline/rate-limit). Check internet connection and refresh in a minute. |
| Market shows `After Hours — Market Closed` | Normal on weekends, NSE holidays, or outside `09:15–15:30 IST`. Charts, Scanner, and Time Machine automatically analyze the most recent completed NSE session. |
| `Order rejected: you must type YES` | Intended safety gate! Type uppercase `YES` in the confirmation modal before submitting. |
| `Missing Dhan securityId` | Go to **Rules & Dhan API → Sync Scrip Master** to download the latest `NSE_EQ` symbol map. |
| NSE Bulk/Block Deals table is empty | NSE sometimes rate-limits automated requests. Ownership/holder percentages from Yahoo Finance still load, and direct `nseindia.com` links are provided. |
| Want to start fresh in Paper Mode | Open **Bets & History → Reset Paper Account** (or delete `trader/paper_account.json` and restart). |

---

## Disclaimer

This software reads public/broker market data and performs arithmetic simulations. **It cannot predict the future.** A stop-loss is a plan, not a promise — in fast markets or gaps, fills can slip past your stop price. Always verify anything that matters directly inside your broker app (Dhan).
