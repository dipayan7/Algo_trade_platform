/* BharatTrader Frontend Controller — connects all 11 Indian-market skills & DhanHQ v2 UI */

(function () {
  const state = {
    config: null,
    dashboard: null,
    deskSymbol: "RELIANCE",
    deskInterval: "5m",
    deskChart: null,
    scanData: null,
    scanFilter: "ALL",
    pipeline: null,
    lastAlertsCount: 0,
    soundEnabled: true,
    intelData: null,
  };

  // Helpers
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  const fmtINR = (n, decimals = 2) => {
    const val = Number(n || 0);
    const sign = val < 0 ? "-" : "";
    return `${sign}₹${Math.abs(val).toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`;
  };
  const fmtSignedINR = (n) => {
    const val = Number(n || 0);
    const sign = val > 0 ? "+" : "";
    return `${sign}${fmtINR(val)}`;
  };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  async function api(url, opts = {}) {
    const res = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
      ...opts,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok && !data.risk) {
      throw new Error(data.detail || data.error || `HTTP ${res.status}`);
    }
    return { ok: res.ok, status: res.status, data };
  }

  function toast(msg, type = "info") {
    const stack = $("#toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.innerHTML = `<span>${esc(msg)}</span>`;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 250);
    }, 4200);
  }

  function playChime() {
    if (!state.soundEnabled) return;
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(660, ctx.currentTime);
      osc.frequency.exponentialRampToValueAtTime(880, ctx.currentTime + 0.14);
      gain.gain.setValueAtTime(0.08, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.35);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.36);
    } catch (_) {}
  }

  // Live IST Clock
  function startClock() {
    const tick = () => {
      const now = new Date();
      const fmt = new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hour12: false,
      }).format(now);
      const dayFmt = new Intl.DateTimeFormat("en-IN", {
        timeZone: "Asia/Kolkata",
        day: "2-digit",
        month: "short",
      }).format(now);
      $("#ist-clock").textContent = `${dayFmt} · ${fmt} IST`;
    };
    tick();
    setInterval(tick, 1000);
  }

  // Navigation
  function switchTab(tabId) {
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    $$(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabId}`));
    setTimeout(() => redrawVisibleCharts(), 60);
    if (tabId === "intel" && !state.intelData) loadIntel();
    if (tabId === "alerts") loadAlerts();
    if (tabId === "orders") renderOrdersTab();
    if (tabId === "scanner" && state.scanData) renderScannerTable();
  }

  function redrawVisibleCharts() {
    const activeTab = $(".tab-panel.active")?.id;
    if (activeTab === "tab-desk") {
      if (state.deskChart) drawDeskChart();
      if (state.dashboard?.paper) {
        BharatCharts.drawEquityCurve(
          $("#equity-canvas"),
          state.dashboard.paper.equity_curve,
          state.dashboard.paper.starting_capital
        );
      }
    } else if (activeTab === "tab-pipeline" && state.pipeline) {
      drawPipelineCharts();
    } else if (activeTab === "tab-intel" && state.intelData?.analyst) {
      BharatCharts.drawQuarterlyBars($("#intel-qtr-canvas"), state.intelData.analyst.quarterly);
    }
  }

  function populateSymbolSelects(watchlist) {
    const list = watchlist && watchlist.length ? watchlist : ["RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK", "SBIN"];
    ["#desk-symbol-select", "#pipe-symbol", "#intel-symbol", "#alert-symbol"].forEach((sel) => {
      const el = $(sel);
      if (!el) return;
      const cur = el.value;
      el.innerHTML = list.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");
      if (cur && list.includes(cur)) el.value = cur;
    });
  }

  // Dashboard Hydration
  async function loadDashboard() {
    try {
      const { data } = await api("/api/dashboard");
      state.dashboard = data;
      state.config = data.config;
      populateSymbolSelects(data.config.watchlist);
      renderHeader(data);
      renderSidebar(data);
      renderDeskKPIs(data.paper, data.config);
      renderActiveBets(data.paper.open_positions);
      renderActivityFeed(data.activity);
      renderDeskTopTable(data.scan_summary);
      renderConfigForm(data.config, data.dhan);

      // Equity curve
      if ($("#tab-desk").classList.contains("active")) {
        BharatCharts.drawEquityCurve($("#equity-canvas"), data.paper.equity_curve, data.paper.starting_capital);
      }
      $("#eq-drawdown").textContent = `Max DD: ${fmtINR(data.paper.metrics.max_drawdown, 0)}`;

      // Alert chime when new fired alerts appear
      const firedCount = (data.alerts?.fired_alerts || []).length;
      if (state.lastAlertsCount > 0 && firedCount > state.lastAlertsCount) {
        const newest = data.alerts.fired_alerts[0];
        toast(newest.message, newest.tone === "error" ? "error" : "warn");
        playChime();
      }
      state.lastAlertsCount = firedCount;

      if ($("#tab-orders").classList.contains("active")) renderOrdersTab();
      if ($("#tab-alerts").classList.contains("active")) renderAlerts(data.alerts);
    } catch (err) {
      console.error("Dashboard load error:", err);
    }
  }

  function renderHeader(data) {
    const mkt = data.market_status;
    const pill = $("#market-status-pill");
    pill.className = "status-pill";
    if (mkt.is_open && mkt.in_entry_window) pill.classList.add("open");
    else if (mkt.is_open || mkt.status === "PRE_OPEN") pill.classList.add("warn");
    $("#market-status-text").textContent = mkt.label;

    const isPaper = Boolean(data.config.paper);
    const modeBtn = $("#mode-badge-btn");
    modeBtn.className = `mode-pill ${isPaper ? "paper" : "live"}`;
    $("#mode-badge-text").textContent = isPaper ? "PAPER MODE" : "DHAN LIVE";

    const idx = data.indices || {};
    const setIdx = (valSel, chgSel, obj) => {
      if (!obj || obj.price == null) {
        $(valSel).textContent = "—";
        $(chgSel).textContent = "";
        return;
      }
      $(valSel).textContent = Number(obj.price).toLocaleString("en-IN", { maximumFractionDigits: 1 });
      const pct = Number(obj.change_pct || 0);
      $(chgSel).textContent = `${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`;
      $(chgSel).className = `idx-chg ${pct >= 0 ? "text-profit" : "text-loss"}`;
    };
    setIdx("#idx-nifty", "#idx-nifty-chg", idx.nifty50);
    setIdx("#idx-bank", "#idx-bank-chg", idx.banknifty);
    setIdx("#idx-vix", "#idx-vix-chg", idx.indiavix);
  }

  function renderSidebar(data) {
    const stats = data.paper.stats;
    const cfg = data.config;
    const maxLoss = Number(cfg.max_daily_loss_inr || 3000);
    const usedLoss = Math.abs(Math.min(0, Number(stats.total_pnl_today || 0)));
    const pct = Math.min(100, (usedLoss / Math.max(1, maxLoss)) * 100);
    $("#sb-trades-count").textContent = `${stats.trades_today}/${cfg.max_trades_per_day}`;
    $("#sb-loss-text").textContent = `${fmtINR(usedLoss, 0)} / ${fmtINR(maxLoss, 0)}`;
    $("#sb-loss-fill").style.width = `${pct}%`;
    $("#nav-setups-badge").textContent = data.scan_summary?.setups_found || 0;
    $("#nav-open-badge").textContent = stats.open_count || 0;

    const autoToggle = $("#toggle-auto-algo");
    autoToggle.checked = Boolean(cfg.auto_paper_algo && cfg.paper);
    autoToggle.disabled = !cfg.paper;
    $("#sb-auto-status").textContent = !cfg.paper
      ? "Disabled in Live mode"
      : cfg.auto_paper_algo
      ? "Active · Paper auto-ORB"
      : "Off · Manual approval";
    $("#watcher-status").textContent = `Watcher: ${data.watcher_last_tick ? "tick " + data.watcher_last_tick : "starting"}`;
  }

  function renderDeskKPIs(paper, cfg) {
    const s = paper.stats;
    const m = paper.metrics;
    $("#kpi-equity").textContent = fmtINR(paper.equity, 0);
    $("#kpi-cash").textContent = `Cash: ${fmtINR(paper.cash, 0)} · Start: ${fmtINR(paper.starting_capital, 0)}`;
    const pnlEl = $("#kpi-pnl");
    pnlEl.textContent = fmtSignedINR(s.total_pnl_today);
    pnlEl.className = `kpi-value mono ${s.total_pnl_today > 0 ? "text-profit" : s.total_pnl_today < 0 ? "text-loss" : ""}`;
    $("#kpi-pnl-split").textContent = `Realized ${fmtSignedINR(s.realized_pnl_today)} · Open ${fmtSignedINR(s.unrealized_pnl)}`;
    $("#kpi-open").textContent = s.open_count;
    $("#kpi-margin").textContent = `Margin Used: ${fmtINR(paper.used_margin, 0)}`;
    $("#kpi-winrate").textContent = m.total_trades > 0 ? `${m.win_rate}%` : "—";
    $("#kpi-pf").textContent = `${m.total_trades} closed · PF ${m.total_trades > 0 ? m.profit_factor : "—"}`;
    $("#kpi-trades").textContent = `${s.trades_today} / ${cfg.max_trades_per_day}`;
    $("#kpi-charges").textContent = `Est. Charges: ${fmtINR(s.total_charges)}`;
  }

  function renderActiveBets(positions) {
    const list = $("#active-bets-list");
    $("#active-bets-count").textContent = `${positions.length} open`;
    if (!positions || !positions.length) {
      list.innerHTML = `<div class="empty-state">No active bets right now.<br/>Click <strong>Plan Trade →</strong> or run the <strong>Chart Scanner</strong> to analyze NSE setups.</div>`;
      return;
    }
    list.innerHTML = positions
      .map((p) => {
        const pnl = Number(p.unrealized_pnl || 0);
        const cls = pnl > 0 ? "text-profit" : pnl < 0 ? "text-loss" : "";
        const sl = Number(p.stop_price);
        const tgt = Number(p.target_price);
        const cur = Number(p.current_price);
        const span = Math.max(0.01, Math.abs(tgt - sl));
        const pinPct = Math.max(2, Math.min(98, p.side === "BUY" ? ((cur - sl) / span) * 100 : ((sl - cur) / span) * 100));
        return `
        <div class="bet-card">
          <div class="bet-top">
            <div class="bet-sym">${esc(p.symbol)} <span class="chip ${p.side === "BUY" ? "profit" : "loss"}">${esc(p.side)} ${p.quantity}</span></div>
            <div class="bet-pnl ${cls}">${fmtSignedINR(pnl)}</div>
          </div>
          <div class="bet-meta">
            <span>Ent ₹${Number(p.entry_price).toFixed(2)}</span>
            <span>LTP ₹${cur.toFixed(2)}</span>
            <span>${Number(p.r_multiple || 0).toFixed(2)}R</span>
          </div>
          <div class="bet-gauge" title="SL ₹${sl} → Target ₹${tgt}">
            <div class="bet-gauge-pin" style="left:${pinPct.toFixed(1)}%"></div>
          </div>
          <div class="bet-foot">
            <span class="mono">SL ₹${sl.toFixed(1)} · TGT ₹${tgt.toFixed(1)}</span>
            <button class="btn sm danger-outline" data-close-pos="${esc(p.position_id)}">Square Off</button>
          </div>
        </div>`;
      })
      .join("");
  }

  function renderActivityFeed(items) {
    const el = $("#activity-feed");
    if (!items || !items.length) {
      el.innerHTML = `<div class="empty-state">No activity yet.</div>`;
      return;
    }
    el.innerHTML = items
      .slice(0, 20)
      .map(
        (a) => `
      <div class="act-item">
        <span class="act-skill ${esc(a.level)}">${esc(a.skill)}</span>
        <span>${esc(a.message)}</span>
        <span class="act-time">${esc(a.time)}</span>
      </div>`
      )
      .join("");
  }

  function setupChip(setup) {
    const map = {
      ORB_LONG: ["profit", "ORB LONG"],
      ORB_SHORT: ["loss", "ORB SHORT"],
      NEAR_OR_HIGH: ["warn", "NEAR OR HI"],
      BREAKOUT_20D: ["profit", "20D BREAKOUT"],
      BULL_FLAG: ["info", "BULL FLAG"],
      OVERSOLD_BOUNCE: ["warn", "OVERSOLD"],
      BREAKDOWN_20D: ["loss", "20D BREAKDN"],
    };
    const [cls, label] = map[setup] || ["", setup.replace(/_/g, " ")];
    return `<span class="chip ${cls}">${esc(label)}</span>`;
  }

  function renderDeskTopTable(summary) {
    const tbody = $("#desk-top-table tbody");
    if (summary?.scanned_at) {
      $("#desk-scan-meta").textContent = `Last scan: ${summary.scanned_at} · ${summary.total_scanned} stocks · ${summary.setups_found} setups [${summary.source}]`;
    }
    const rows = summary?.top_results || [];
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="text-muted" style="text-align:center;padding:18px;">Click <strong>Scan NSE Watchlist</strong> to populate live Opening-Range Breakouts.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map(
        (r) => `
      <tr>
        <td><strong>${esc(r.symbol)}</strong></td>
        <td>${setupChip(r.setup)}</td>
        <td class="mono">₹${Number(r.ltp).toFixed(2)}</td>
        <td class="mono ${r.change_pct >= 0 ? "text-profit" : "text-loss"}">${r.change_pct >= 0 ? "+" : ""}${r.change_pct.toFixed(2)}%</td>
        <td class="mono">${r.or_low ? `₹${r.or_low.toFixed(1)}–${r.or_high.toFixed(1)}` : r.high_20d ? `20D: ₹${r.high_20d.toFixed(1)}` : "—"}</td>
        <td class="mono">${Number(r.rvol || 0).toFixed(2)}×</td>
        <td class="mono"><strong>${r.score}</strong></td>
        <td>
          <button class="btn sm secondary" data-view-sym="${esc(r.symbol)}">Chart</button>
          <button class="btn sm accent-outline" data-plan-sym="${esc(r.symbol)}">Plan</button>
        </td>
      </tr>`
      )
      .join("");
  }

  // Desk Chart
  async function loadDeskChart(symbol = state.deskSymbol, interval = state.deskInterval) {
    state.deskSymbol = symbol;
    state.deskInterval = interval;
    $("#desk-symbol-select").value = symbol;
    $("#desk-chart-symbol").textContent = symbol;
    $("#desk-chart-source").textContent = "LOADING…";
    try {
      const { data } = await api(`/api/chart/${encodeURIComponent(symbol)}?interval=${interval}`);
      state.deskChart = data;
      $("#desk-chart-source").textContent = data.source;
      $("#desk-chart-source").className = `chip ${data.source === "SYNTHETIC_OFFLINE" ? "warn" : "info"}`;
      $("#desk-chart-session").textContent =
        interval === "1d" ? "Daily · 6 months" : `5-min · ${data.session_date || "Latest"}`;
      if (data.bars && data.bars.length) {
        const last = data.bars[data.bars.length - 1];
        $("#desk-chart-ohlc").textContent = `O ₹${last.open}  H ₹${last.high}  L ₹${last.low}  C ₹${last.close}  V ${Number(last.volume).toLocaleString("en-IN")}${last.vwap ? `  VWAP ₹${last.vwap}` : ""}`;
      }
      drawDeskChart();
    } catch (err) {
      toast(`Chart error for ${symbol}: ${err.message}`, "error");
    }
  }

  function drawDeskChart() {
    const data = state.deskChart;
    if (!data) return;
    const openPos = (state.dashboard?.paper?.open_positions || []).find((p) => p.symbol === data.symbol);
    BharatCharts.drawCandles($("#desk-candle-canvas"), data.bars, {
      or_levels: data.or_levels,
      entry_price: openPos?.entry_price || null,
      stop_price: openPos?.stop_price || null,
      target_price: openPos?.target_price || null,
      onHover: (b) => {
        $("#desk-chart-ohlc").textContent = `${b.time || b.date}  O ₹${b.open}  H ₹${b.high}  L ₹${b.low}  C ₹${b.close}  V ${Number(b.volume).toLocaleString("en-IN")}${b.vwap ? `  VWAP ₹${b.vwap}` : ""}`;
      },
    });
  }

  // Scanner
  async function runScanner() {
    const mode = $("#scan-mode").value;
    const orMins = $("#scan-or-mins").value;
    const btn = $("#btn-run-scan");
    const deskBtn = $("#btn-desk-scan");
    [btn, deskBtn].forEach((b) => {
      if (b) {
        b.disabled = true;
        b.dataset.orig = b.textContent;
        b.textContent = "Scanning NSE…";
      }
    });
    try {
      const { data } = await api(`/api/scanner/run?mode=${mode}&or_minutes=${orMins}`, { method: "POST" });
      state.scanData = data;
      renderScannerTable();
      await loadDashboard();
      toast(`Scanned ${data.total_scanned} NSE stocks: ${data.setups_found} setup(s) found.`, "success");
    } catch (err) {
      toast(`Scan failed: ${err.message}`, "error");
    } finally {
      [btn, deskBtn].forEach((b) => {
        if (b) {
          b.disabled = false;
          b.textContent = b.dataset.orig || "Run NSE Scan";
        }
      });
    }
  }

  async function loadCachedScan() {
    try {
      const { data } = await api("/api/scanner");
      if (data && data.results && data.results.length) {
        state.scanData = data;
        renderScannerTable();
      }
    } catch (_) {}
  }

  function renderScannerTable() {
    const data = state.scanData;
    const tbody = $("#scanner-table tbody");
    if (!data || !data.results || !data.results.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="text-muted" style="text-align:center;padding:24px;">Click <strong>Run NSE Scan</strong> to scan Nifty stocks.</td></tr>`;
      return;
    }
    $("#scan-meta-text").textContent = `${data.scanned_at} · ${data.setups_found}/${data.total_scanned} setups [${data.source}]`;
    $("#scan-col-range").textContent = data.mode === "daily" ? "20D High / RSI" : "OR Low – High";

    const q = ($("#scan-filter-text").value || "").trim().toLowerCase();
    const f = state.scanFilter;
    const actionable = ["ORB_LONG", "ORB_SHORT", "BREAKOUT_20D", "BULL_FLAG", "OVERSOLD_BOUNCE", "BREAKDOWN_20D"];

    const filtered = data.results.filter((r) => {
      if (q && !r.symbol.toLowerCase().includes(q) && !(r.sector || "").toLowerCase().includes(q)) return false;
      if (f === "ACTIONABLE" && !actionable.includes(r.setup)) return false;
      if (f === "LONG" && r.direction !== "BUY" && r.direction !== "WATCH_BUY") return false;
      if (f === "SHORT" && r.direction !== "SELL") return false;
      return true;
    });

    tbody.innerHTML = filtered
      .map(
        (r) => `
      <tr>
        <td><strong title="${esc(r.name)}">${esc(r.symbol)}</strong></td>
        <td><span class="chip">${esc(r.sector)}</span></td>
        <td>${setupChip(r.setup)}</td>
        <td class="mono">₹${Number(r.ltp).toFixed(2)}</td>
        <td class="mono ${r.change_pct >= 0 ? "text-profit" : "text-loss"}">${r.change_pct >= 0 ? "+" : ""}${r.change_pct.toFixed(2)}%</td>
        <td class="mono">${
          data.mode === "daily"
            ? `₹${Number(r.high_20d || 0).toFixed(1)} / RSI ${r.rsi_14}`
            : `₹${Number(r.or_low || 0).toFixed(1)}–${Number(r.or_high || 0).toFixed(1)}`
        }</td>
        <td class="mono">${Number(r.rvol || 0).toFixed(2)}×</td>
        <td class="mono"><strong>${r.score}</strong></td>
        <td>${BharatCharts.sparklineSVG(r.sparkline, r.change_pct >= 0)}</td>
        <td>
          <button class="btn sm accent-outline" data-plan-sym="${esc(r.symbol)}">Plan →</button>
        </td>
      </tr>`
      )
      .join("");
  }

  // 8-Step Pipeline & 10,000-Replay Time Machine
  async function runPipeline(symbolOverride = null) {
    if (symbolOverride) $("#pipe-symbol").value = symbolOverride;
    const sym = $("#pipe-symbol").value || "RELIANCE";
    const btn = $("#btn-run-pipeline");
    btn.disabled = true;
    btn.textContent = `Replaying ${sym} 10,000×…`;

    const body = {
      symbol: sym,
      side_preference: $("#pipe-side").value,
      stop_mode: $("#pipe-stop-mode").value,
      target_r: Number($("#pipe-target-r").value),
      replays: Number($("#pipe-replays").value),
      seed: Number($("#pipe-seed").value || 19),
      include_news: true,
      ignore_market_window: Boolean(state.config?.paper ?? true),
    };
    const ml = $("#pipe-max-loss").value;
    if (ml && Number(ml) > 0) body.override_max_loss = Number(ml);

    try {
      const { data } = await api("/api/pipeline/build", { method: "POST", body: JSON.stringify(body) });
      state.pipeline = data;
      renderPipeline(data);
      loadDashboard();
      toast(`Time Machine completed ${data.steps.timemachine.replays.toLocaleString("en-IN")} replays for ${sym}.`, "success");
    } catch (err) {
      toast(`Pipeline error: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "⟳ Run 8-Step Pipeline & 10,000 Replays";
    }
  }

  function renderPipeline(pipe) {
    const { scanner, news, entry, exit, timemachine: tm, budget, risk, broker } = pipe.steps;

    // Time Machine bars
    $("#tm-title").innerHTML = `${esc(pipe.symbol)} Time <em>Machine.</em>`;
    $("#tm-meta-badge").textContent = `${tm.replays.toLocaleString("en-IN")} replays · seed ${tm.seed}`;
    $("#tm-target-pct").textContent = `${tm.target_first_pct}%`;
    $("#tm-stop-pct").textContent = `${tm.stop_first_pct}%`;
    $("#tm-open-pct").textContent = `${tm.still_open_pct}%`;
    $("#tm-target-fill").style.width = `${tm.target_first_pct}%`;
    $("#tm-stop-fill").style.width = `${tm.stop_first_pct}%`;
    $("#tm-open-fill").style.width = `${tm.still_open_pct}%`;

    const h = tm.historical;
    $("#tm-hist-title").textContent = `Same rule, ${h.sessions_checked} real sessions — fired ${h.fired_count} time(s)`;
    $("#tm-hist-tgt").textContent = `${h.target_count} hit target`;
    $("#tm-hist-stp").textContent = `${h.stop_count} hit stop`;
    $("#tm-hist-nei").textContent = `${h.neither_count} neither`;
    $("#tm-hist-ev").textContent = `Avg ${h.avg_r >= 0 ? "+" : ""}${h.avg_r}R`;

    $("#tm-verdict-text").textContent = tm.verdict;
    $("#tm-verdict-detail").textContent = tm.verdict_detail;
    $("#tm-ev-badge").textContent = `EV: ${tm.expected_r >= 0 ? "+" : ""}${tm.expected_r}R`;
    $("#tm-ev-badge").className = `chip mono ${tm.expected_r >= 0.05 ? "profit" : tm.expected_r <= -0.1 ? "loss" : "warn"}`;

    // 8-Step Timeline
    const stepsHtml = [
      { n: 1, cmd: "/trader-scanner", chip: pipe.session_date, desc: `OR ${scanner.or_range} · Setup: ${scanner.setup} [${scanner.source}]` },
      { n: 2, cmd: "/trader-news", chip: `${news.count || 0} headlines`, desc: news.warning || (news.items?.[0]?.title ? `Latest: "${news.items[0].title}"` : "No urgent warnings detected.") },
      { n: 3, cmd: "/trader-entry", chip: `${entry.entry_time} IST`, desc: `${entry.triggered ? "TRIGGERED" : "PLANNED"} (${entry.side}) @ ₹${entry.entry_price.toFixed(2)} — ${entry.reason}` },
      { n: 4, cmd: "/trader-exit", chip: `${exit.reward_to_risk}R plan`, desc: `Stop ₹${exit.stop_price.toFixed(2)} (${exit.stop_label}) · Target ₹${exit.target_price.toFixed(2)} · Flat by ${exit.flat_by} IST.` },
      { n: 5, cmd: "/trader-timemachine", chip: `${tm.replays.toLocaleString("en-IN")} replays`, desc: `Target ${tm.target_first_pct}% · Stop ${tm.stop_first_pct}% · Open ${tm.still_open_pct}% · Verdict: ${tm.verdict}.` },
      { n: 6, cmd: "/trader-budget", chip: `${budget.quantity} shares`, desc: `Risk ₹${budget.loss_at_stop_inr.toFixed(2)} (cap ₹${budget.max_loss_limit_inr.toFixed(0)}) · Margin ₹${budget.margin_required_inr.toFixed(0)} · Est. charges ₹${budget.charges_at_target.total.toFixed(2)}.` },
      { n: 7, cmd: "/trader-risk", chip: risk.verdict, desc: risk.can_execute ? "All hard guardrails passed." : `BLOCKED: ${risk.blocking_reasons.join(" | ")}` },
      { n: 8, cmd: "/trader-broker", chip: broker.mode, desc: "Ready for your explicit YES confirmation before sending order." },
    ];
    $("#pipeline-steps-list").innerHTML = stepsHtml
      .map(
        (s) => `
      <li class="p-step">
        <span class="p-num">${s.n}</span>
        <div class="p-body">
          <div class="p-head"><span class="p-cmd">${esc(s.cmd)}</span> <span class="chip">${esc(s.chip)}</span></div>
          <div class="p-detail">${esc(s.desc)}</div>
        </div>
      </li>`
      )
      .join("");

    $("#pipe-risk-pill").textContent = `RISK ${risk.verdict}`;
    $("#pipe-risk-pill").className = `chip ${risk.verdict === "PASS" ? "profit" : "loss"}`;
    $("#ticket-mode-chip").textContent = broker.mode;
    $("#ticket-mode-chip").className = `chip ${broker.mode === "PAPER" ? "profit" : "loss"}`;
    $("#ticket-summary").textContent = broker.ticket_text;
    $("#risk-checks-list").innerHTML = risk.checks
      .map(
        (c) => `
      <div class="r-check">
        <span class="r-icon ${c.passed ? "pass" : c.severity === "soft" ? "warn" : "fail"}">${c.passed ? "✓" : c.severity === "soft" ? "!" : "✕"}</span>
        <strong>${esc(c.rule)}:</strong>
        <span class="text-muted">${esc(c.detail)}</span>
      </div>`
      )
      .join("");
    $("#btn-open-confirm").disabled = !risk.can_execute;
    $("#btn-open-confirm").textContent = risk.can_execute
      ? `Review & Place ${broker.mode} Bracket Order →`
      : `Order Blocked by Risk Manager`;

    // Historical sessions table
    const hBody = $("#tm-hist-table tbody");
    hBody.innerHTML = (h.recent_sessions || []).length
      ? h.recent_sessions
          .map(
            (s) => `
          <tr>
            <td class="mono">${esc(s.date)}</td>
            <td class="mono">${esc(s.entry_time)}</td>
            <td class="mono">₹${s.entry.toFixed(2)}</td>
            <td class="mono text-loss">₹${s.stop.toFixed(2)}</td>
            <td class="mono text-profit">₹${s.target.toFixed(2)}</td>
            <td class="mono">₹${s.exit.toFixed(2)}</td>
            <td class="mono">${esc(s.exit_time)}</td>
            <td><span class="chip ${s.outcome === "TARGET" ? "profit" : s.outcome === "STOP" ? "loss" : ""}">${esc(s.outcome)}</span></td>
            <td class="mono ${s.r_multiple > 0 ? "text-profit" : s.r_multiple < 0 ? "text-loss" : ""}">${s.r_multiple >= 0 ? "+" : ""}${s.r_multiple.toFixed(2)}R</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="9" class="text-muted" style="text-align:center;padding:14px;">No historical ORB triggers found for this configuration.</td></tr>`;

    drawPipelineCharts();
  }

  function drawPipelineCharts() {
    if (!state.pipeline) return;
    const { entry, exit, timemachine } = state.pipeline.steps;
    BharatCharts.drawFanChart($("#tm-fan-canvas"), timemachine.fan_chart);
    BharatCharts.drawCandles($("#pipe-candle-canvas"), state.pipeline.chart_bars, {
      or_levels: entry,
      entry_price: exit.entry_price,
      stop_price: exit.stop_price,
      target_price: exit.target_price,
    });
  }

  // Order Confirmation Modal (Explicit YES gate)
  function openConfirmModal() {
    if (!state.pipeline) return;
    const { broker, risk } = state.pipeline.steps;
    if (!risk.can_execute) return;
    const isPaper = broker.mode === "PAPER";
    const banner = $("#modal-mode-banner");
    banner.className = `modal-mode-banner ${isPaper ? "" : "live"}`;
    banner.textContent = isPaper
      ? "PAPER TRADING ACCOUNT — NO REAL MONEY AT RISK"
      : "⚠ DHAN LIVE ACCOUNT — REAL MONEY ORDER EXECUTION";
    $("#modal-ticket-text").textContent = broker.ticket_text;
    $("#modal-payload-pre").textContent = JSON.stringify(broker.dhan_preview, null, 2);
    $("#modal-yes-input").value = "";
    $("#modal-error").style.display = "none";
    $("#btn-confirm-execute").disabled = true;
    $("#order-modal").hidden = false;
    $("#modal-yes-input").focus();
  }

  async function executeConfirmedOrder() {
    if (!state.pipeline) return;
    const { entry, exit, budget, timemachine } = state.pipeline.steps;
    const confirmText = $("#modal-yes-input").value.trim();
    const btn = $("#btn-confirm-execute");
    btn.disabled = true;
    btn.textContent = "Submitting…";
    $("#modal-error").style.display = "none";
    try {
      const { ok, data } = await api("/api/broker/execute", {
        method: "POST",
        body: JSON.stringify({
          symbol: state.pipeline.symbol,
          side: exit.side,
          quantity: budget.quantity,
          entry_price: exit.entry_price,
          stop_price: exit.stop_price,
          target_price: exit.target_price,
          setup: entry.setup,
          verdict: timemachine.verdict,
          timemachine_summary: {
            target_first_pct: timemachine.target_first_pct,
            stop_first_pct: timemachine.stop_first_pct,
            expected_r: timemachine.expected_r,
          },
          confirm_text: confirmText,
          ignore_market_window: Boolean(state.config?.paper ?? true),
          notes: `Placed from 8-step pipeline (${timemachine.replays} replays)`,
        }),
      });
      if (!ok || data.ok === false) {
        $("#modal-error").textContent = data.error || "Order rejected.";
        $("#modal-error").style.display = "block";
        btn.disabled = false;
        btn.textContent = "Confirm & Execute Order";
        return;
      }
      $("#order-modal").hidden = true;
      playChime();
      toast(`Bracket order placed: ${exit.side} ${budget.quantity} ${state.pipeline.symbol}!`, "success");
      await loadDashboard();
      switchTab("desk");
    } catch (err) {
      $("#modal-error").textContent = err.message;
      $("#modal-error").style.display = "block";
    } finally {
      btn.textContent = "Confirm & Execute Order";
      btn.disabled = $("#modal-yes-input").value.trim().toUpperCase() !== "YES";
    }
  }

  // Orders & History Tab
  function renderOrdersTab() {
    const p = state.dashboard?.paper;
    if (!p) return;
    $("#orders-open-count").textContent = p.open_positions.length;
    $("#orders-closed-count").textContent = p.trades.length;

    $("#positions-table tbody").innerHTML = p.open_positions.length
      ? p.open_positions
          .map(
            (pos) => `
          <tr>
            <td><strong>${esc(pos.symbol)}</strong></td>
            <td><span class="chip ${pos.side === "BUY" ? "profit" : "loss"}">${esc(pos.side)}</span></td>
            <td class="mono">${pos.quantity}</td>
            <td class="mono">₹${Number(pos.entry_price).toFixed(2)}</td>
            <td class="mono">₹${Number(pos.current_price).toFixed(2)}</td>
            <td class="mono">₹${Number(pos.stop_price).toFixed(1)} / ₹${Number(pos.target_price).toFixed(1)}</td>
            <td class="mono ${pos.unrealized_pnl >= 0 ? "text-profit" : "text-loss"}">${fmtSignedINR(pos.unrealized_pnl)}</td>
            <td class="mono">${Number(pos.r_multiple || 0).toFixed(2)}R</td>
            <td><button class="btn sm danger-outline" data-close-pos="${esc(pos.position_id)}">Exit</button></td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="9" class="text-muted" style="text-align:center;padding:16px;">No open positions.</td></tr>`;

    $("#trades-table tbody").innerHTML = p.trades.length
      ? p.trades
          .map(
            (t) => `
          <tr>
            <td><strong>${esc(t.symbol)}</strong></td>
            <td>${esc(t.side)}</td>
            <td class="mono">${t.quantity}</td>
            <td class="mono">₹${Number(t.entry_price).toFixed(2)}</td>
            <td class="mono">₹${Number(t.exit_price).toFixed(2)}</td>
            <td><span class="chip ${t.exit_reason === "TARGET" ? "profit" : t.exit_reason === "STOP" ? "loss" : ""}">${esc(t.exit_reason)}</span></td>
            <td class="mono">${fmtSignedINR(t.gross_pnl)}</td>
            <td class="mono text-muted">₹${Number(t.charges).toFixed(2)}</td>
            <td class="mono ${t.net_pnl >= 0 ? "text-profit" : "text-loss"}"><strong>${fmtSignedINR(t.net_pnl)}</strong></td>
            <td class="mono">${Number(t.r_multiple || 0).toFixed(2)}R</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="10" class="text-muted" style="text-align:center;padding:16px;">No closed trades yet.</td></tr>`;

    $("#orders-table tbody").innerHTML = p.orders.length
      ? p.orders
          .slice(0, 40)
          .map(
            (o) => `
          <tr>
            <td class="mono">${esc(o.order_id)}</td>
            <td class="mono">${esc(o.created_at)}</td>
            <td><span class="chip">${esc(o.mode)}</span></td>
            <td>${esc(o.purpose)}</td>
            <td><strong>${esc(o.symbol)}</strong></td>
            <td>${esc(o.side)}</td>
            <td class="mono">${o.quantity}</td>
            <td class="mono">₹${Number(o.fill_price || o.requested_price || 0).toFixed(2)}</td>
            <td><span class="chip ${o.status === "OPEN" ? "info" : o.status === "COMPLETE" ? "profit" : ""}">${esc(o.status)}</span></td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="9" class="text-muted" style="text-align:center;padding:16px;">No orders placed yet.</td></tr>`;
  }

  function exportTradesCSV() {
    const trades = state.dashboard?.paper?.trades || [];
    if (!trades.length) return toast("No trades to export yet.", "warn");
    const cols = ["trade_id", "symbol", "side", "quantity", "entry_price", "exit_price", "entry_time", "exit_time", "exit_reason", "gross_pnl", "charges", "net_pnl", "r_multiple"];
    const lines = [cols.join(","), ...trades.map((t) => cols.map((c) => JSON.stringify(t[c] ?? "")).join(","))];
    const blob = new Blob([lines.join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `bharattrader_trades_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    toast("Exported trades CSV.", "success");
  }

  // Intelligence Tab (News, Results, NSE Deals)
  async function loadIntel() {
    const sym = $("#intel-symbol").value || state.deskSymbol || "RELIANCE";
    $("#btn-load-intel").disabled = true;
    $("#btn-load-intel").textContent = "Loading…";
    try {
      const [newsR, analystR, dealsR] = await Promise.all([
        api(`/api/news/${encodeURIComponent(sym)}`),
        api(`/api/analyst/${encodeURIComponent(sym)}`),
        api(`/api/deals?symbol=${encodeURIComponent(sym)}`),
      ]);
      state.intelData = { news: newsR.data, analyst: analystR.data, deals: dealsR.data };
      renderIntel(state.intelData);
    } catch (err) {
      toast(`Intel error: ${err.message}`, "error");
    } finally {
      $("#btn-load-intel").disabled = false;
      $("#btn-load-intel").textContent = "↻ Load Intel";
    }
  }

  function renderIntel({ news, analyst, deals }) {
    // News
    $("#intel-news-warning").innerHTML = news.warning
      ? `<div class="callout warn-callout" style="margin-bottom:10px;">⚠ ${esc(news.warning)}</div>`
      : "";
    $("#intel-news-list").innerHTML = (news.items || []).length
      ? news.items
          .map(
            (n) => `
          <a class="news-item" href="${esc(n.link || "#")}" target="_blank" rel="noopener">
            <div class="news-title">${esc(n.title)}</div>
            <div class="news-meta">
              <span class="chip ${n.tone === "good" ? "profit" : n.tone === "bad" ? "loss" : n.tone === "warn" ? "warn" : "info"}">${esc(n.tag)}</span>
              <span>${esc(n.publisher)}</span>
              <span>${esc((n.published || "").slice(0, 22))}</span>
            </div>
          </a>`
          )
          .join("")
      : `<div class="empty-state">No recent headlines found.</div>`;

    // Fundamentals
    $("#intel-analyst-sub").textContent = `${analyst.name || analyst.symbol} · ${analyst.sector || ""}`;
    $("#intel-earn-badge").textContent = analyst.next_earnings_date ? `Next Results: ${analyst.next_earnings_date}` : "Results date N/A";
    $("#intel-earn-badge").className = `chip ${analyst.earnings_imminent ? "warn" : ""}`;
    const kpis = [
      ["Market Cap", analyst.market_cap_cr ? `₹${analyst.market_cap_cr.toLocaleString("en-IN")} Cr` : "—"],
      ["P/E (TTM)", analyst.pe_trailing ?? "—"],
      ["P/B Ratio", analyst.pb_ratio ?? "—"],
      ["ROE %", analyst.roe_pct != null ? `${analyst.roe_pct}%` : "—"],
      ["Rev Growth", analyst.revenue_growth_pct != null ? `${analyst.revenue_growth_pct}%` : "—"],
      ["Net Margin", analyst.profit_margin_pct != null ? `${analyst.profit_margin_pct}%` : "—"],
      ["Beta", analyst.beta ?? "—"],
      ["52W High", analyst.week_52_high ? `₹${analyst.week_52_high}` : "—"],
    ];
    $("#intel-fund-grid").innerHTML = kpis
      .map(([l, v]) => `<div class="fund-cell"><div class="fund-lbl">${esc(l)}</div><div class="fund-val">${esc(v)}</div></div>`)
      .join("");
    $("#intel-summary").textContent = analyst.summary || "";
    BharatCharts.drawQuarterlyBars($("#intel-qtr-canvas"), analyst.quarterly || []);

    // Smart Money Deals
    $("#intel-deals-note").textContent = deals.note || "";
    $("#intel-deals-source").textContent = deals.source || "";
    $("#intel-deals-table tbody").innerHTML = (deals.deals || []).length
      ? deals.deals
          .slice(0, 15)
          .map(
            (d) => `
          <tr>
            <td><span class="chip">${esc(d.type)}</span></td>
            <td class="mono">${esc(d.date)}</td>
            <td><strong>${esc(d.symbol)}</strong></td>
            <td title="${esc(d.client_name)}">${esc(String(d.client_name).slice(0, 26))}</td>
            <td><span class="chip ${d.action === "BUY" ? "profit" : "loss"}">${esc(d.action)}</span></td>
            <td class="mono">${Number(d.quantity).toLocaleString("en-IN")}</td>
            <td class="mono">₹${Number(d.avg_price).toFixed(2)}</td>
            <td class="mono">₹${Number(d.value_cr).toFixed(2)}</td>
          </tr>`
          )
          .join("")
      : `<tr><td colspan="8" class="text-muted" style="text-align:center;padding:16px;">No live bulk/block rows returned (NSE may throttle automated requests).</td></tr>`;

    const own = deals.ownership || {};
    $("#intel-ownership-kpis").innerHTML = `
      <div class="fund-cell"><div class="fund-lbl">Promoter / Insider</div><div class="fund-val">${own.promoter_insider_pct != null ? own.promoter_insider_pct + "%" : "—"}</div></div>
      <div class="fund-cell"><div class="fund-lbl">Institutions</div><div class="fund-val">${own.institutional_pct != null ? own.institutional_pct + "%" : "—"}</div></div>`;
    $("#intel-holders-table tbody").innerHTML = (own.top_holders || []).length
      ? own.top_holders
          .map((h) => `<tr><td>${esc(h.holder)}</td><td class="mono">${Number(h.shares).toLocaleString("en-IN")}</td><td class="mono">${h.pct_out}%</td></tr>`)
          .join("")
      : `<tr><td colspan="3" class="text-muted" style="text-align:center;padding:12px;">Holder breakdown unavailable.</td></tr>`;
  }

  // Alerts Tab
  async function loadAlerts() {
    const { data } = await api("/api/alerts");
    renderAlerts(data);
  }

  function renderAlerts(ov) {
    $("#session-schedule-list").innerHTML = (ov.schedule || [])
      .map(
        (s) => `
      <div class="sched-row">
        <div><span class="sched-time">${esc(s.time)}</span> <strong>${esc(s.label)}</strong></div>
        <span class="sub-muted">${esc(s.desc)}</span>
      </div>`
      )
      .join("");

    $("#price-alerts-list").innerHTML = (ov.price_alerts || []).length
      ? ov.price_alerts
          .map(
            (a) => `
          <div class="alert-row">
            <div>
              <strong>${esc(a.symbol)}</strong> ${esc(a.condition)} <span class="mono">₹${Number(a.price).toFixed(2)}</span>
              <div class="sub-muted">${esc(a.note)} ${a.active ? "" : `· Hit @ ${esc(a.triggered_at || "")}`}</div>
            </div>
            <div style="display:flex;gap:6px;align-items:center;">
              <span class="chip ${a.active ? "info" : "profit"}">${a.active ? "ACTIVE" : "FIRED"}</span>
              <button class="btn sm secondary" data-del-alert="${esc(a.id)}">✕</button>
            </div>
          </div>`
          )
          .join("")
      : `<div class="empty-state">No custom price alerts yet.</div>`;

    $("#fired-alerts-list").innerHTML = (ov.fired_alerts || []).length
      ? ov.fired_alerts
          .slice(0, 15)
          .map(
            (f) => `
          <div class="alert-row">
            <div><span class="chip ${f.tone === "success" ? "profit" : f.tone === "error" ? "loss" : "warn"}">${esc(f.kind)}</span> ${esc(f.message)}</div>
            <span class="mono sub-muted">${esc(f.time)}</span>
          </div>`
          )
          .join("")
      : `<div class="empty-state">No alerts fired yet today.</div>`;
  }

  // Config & Dhan Form
  function renderConfigForm(cfg, dhan) {
    // Only fill inputs when not actively focused to avoid overwriting edits during background poll
    if (document.activeElement && $("#config-form").contains(document.activeElement)) return;
    $("#cfg-budget").value = cfg.budget_inr;
    $("#cfg-max-loss").value = cfg.max_loss_per_trade_inr;
    $("#cfg-daily-loss").value = cfg.max_daily_loss_inr;
    $("#cfg-max-cap").value = cfg.max_capital_per_trade_inr;
    $("#cfg-max-trades").value = cfg.max_trades_per_day;
    $("#cfg-min-rr").value = cfg.min_reward_to_risk;
    $("#cfg-entry-start").value = cfg.no_entries_before;
    $("#cfg-entry-end").value = cfg.no_entries_after;
    $("#cfg-flat-by").value = cfg.flat_by;
    $("#cfg-or-mins").value = cfg.opening_range_minutes;
    $("#cfg-paper").checked = Boolean(cfg.paper);
    $("#cfg-short").checked = Boolean(cfg.allow_short);
    $("#cfg-margin").checked = Boolean(cfg.allow_margin);
    $("#cfg-super-order").checked = Boolean(cfg.dhan_use_super_order);
    $("#cfg-watchlist").value = (cfg.watchlist || []).join(", ");

    if (dhan) {
      $("#dhan-status-chip").textContent = dhan.configured ? "Configured" : "Not configured";
      $("#dhan-status-chip").className = `chip ${dhan.configured ? "profit" : "warn"}`;
      $("#dhan-cid-saved").textContent = dhan.has_client_id ? `Saved: ${dhan.client_id_masked}` : "";
      $("#dhan-tok-saved").textContent = dhan.has_access_token ? `Saved: ${dhan.access_token_masked}` : "";
      if (dhan.scrip_cache) {
        $("#dhan-scrip-info").textContent = dhan.scrip_cache.synced
          ? `${dhan.scrip_cache.count.toLocaleString("en-IN")} NSE symbols (${dhan.scrip_cache.synced_at})`
          : `Default top ${dhan.scrip_cache.count} IDs (click Sync)`;
      }
    }
  }

  // Event Wiring
  function bindEvents() {
    $$(".nav-item").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.tab)));
    $$("[data-goto]").forEach((btn) => btn.addEventListener("click", () => switchTab(btn.dataset.goto)));

    $("#btn-theme").addEventListener("click", () => {
      const cur = document.documentElement.dataset.theme;
      document.documentElement.dataset.theme = cur === "dark" ? "light" : "dark";
      localStorage.setItem("bt-theme", document.documentElement.dataset.theme);
      redrawVisibleCharts();
    });
    const savedTheme = localStorage.getItem("bt-theme");
    if (savedTheme) document.documentElement.dataset.theme = savedTheme;

    $("#btn-sound").addEventListener("click", () => {
      state.soundEnabled = !state.soundEnabled;
      $("#btn-sound").textContent = state.soundEnabled ? "🔔" : "🔕";
      toast(`Sound alerts ${state.soundEnabled ? "ON" : "MUTED"}.`, "info");
    });

    $("#mode-badge-btn").addEventListener("click", () => switchTab("config"));

    $("#toggle-auto-algo").addEventListener("change", async (e) => {
      const checked = e.target.checked;
      await api("/api/config", { method: "POST", body: JSON.stringify({ updates: { auto_paper_algo: checked } }) });
      toast(`Auto-Paper Algo turned ${checked ? "ON (paper mode only)" : "OFF"}.`, "info");
      loadDashboard();
    });

    // Desk controls
    $("#desk-symbol-select").addEventListener("change", (e) => loadDeskChart(e.target.value, state.deskInterval));
    $$("[data-interval]").forEach((b) =>
      b.addEventListener("click", () => {
        $$("[data-interval]").forEach((x) => x.classList.toggle("active", x === b));
        loadDeskChart(state.deskSymbol, b.dataset.interval);
      })
    );
    $("#btn-desk-refresh").addEventListener("click", async () => {
      await api("/api/paper/refresh", { method: "POST" });
      await loadDashboard();
      toast("Positions marked to market.", "info");
    });
    $("#btn-desk-scan").addEventListener("click", runScanner);
    $("#btn-run-scan").addEventListener("click", runScanner);
    $("#btn-refresh-feed").addEventListener("click", loadDashboard);
    $("#btn-send-to-pipeline").addEventListener("click", () => {
      switchTab("pipeline");
      runPipeline(state.deskSymbol);
    });

    // Scanner filters
    $("#scan-filter-text").addEventListener("input", renderScannerTable);
    $$("#scan-setup-filters .pill-btn").forEach((b) =>
      b.addEventListener("click", () => {
        $$("#scan-setup-filters .pill-btn").forEach((x) => x.classList.toggle("active", x === b));
        state.scanFilter = b.dataset.filter;
        renderScannerTable();
      })
    );

    // Delegated table & bet actions
    document.body.addEventListener("click", async (e) => {
      const viewBtn = e.target.closest("[data-view-sym]");
      if (viewBtn) {
        switchTab("desk");
        loadDeskChart(viewBtn.dataset.viewSym, "5m");
        return;
      }
      const planBtn = e.target.closest("[data-plan-sym]");
      if (planBtn) {
        switchTab("pipeline");
        runPipeline(planBtn.dataset.planSym);
        return;
      }
      const closeBtn = e.target.closest("[data-close-pos]");
      if (closeBtn) {
        const pid = closeBtn.dataset.closePos;
        try {
          await api("/api/paper/close", { method: "POST", body: JSON.stringify({ position_id: pid, reason: "MANUAL" }) });
          toast("Position squared off.", "info");
          await loadDashboard();
        } catch (err) {
          toast(err.message, "error");
        }
        return;
      }
      const delAlertBtn = e.target.closest("[data-del-alert]");
      if (delAlertBtn) {
        await api(`/api/alerts/${delAlertBtn.dataset.delAlert}`, { method: "DELETE" });
        loadAlerts();
      }
    });

    // Pipeline & Modal
    $("#btn-run-pipeline").addEventListener("click", () => runPipeline());
    $("#btn-open-confirm").addEventListener("click", openConfirmModal);
    $("#btn-close-modal").addEventListener("click", () => ($("#order-modal").hidden = true));
    $("#btn-cancel-modal").addEventListener("click", () => ($("#order-modal").hidden = true));
    $("#modal-yes-input").addEventListener("input", (e) => {
      $("#btn-confirm-execute").disabled = e.target.value.trim().toUpperCase() !== "YES";
    });
    $("#btn-confirm-execute").addEventListener("click", executeConfirmedOrder);

    // Orders Tab
    $("#btn-export-csv").addEventListener("click", exportTradesCSV);
    $("#btn-orders-refresh").addEventListener("click", async () => {
      await api("/api/paper/refresh", { method: "POST" });
      await loadDashboard();
    });
    $("#btn-reset-paper").addEventListener("click", async () => {
      if (!confirm("Reset paper account trades, positions, and cash back to your configured budget?")) return;
      await api("/api/paper/reset", { method: "POST", body: JSON.stringify({}) });
      await loadDashboard();
      toast("Paper account reset.", "info");
    });
    $("#btn-fetch-dhan-live").addEventListener("click", async () => {
      const { data } = await api("/api/dhan/account");
      const box = $("#dhan-live-content");
      if (!data.ok) {
        box.innerHTML = `<span class="text-warn">${esc(data.error)}</span>`;
        return;
      }
      box.innerHTML = `<pre style="font-size:11px;font-family:var(--mono);background:var(--bg-elev);padding:10px;border-radius:8px;overflow:auto;">${esc(JSON.stringify(data, null, 2))}</pre>`;
    });

    // Intel
    $("#btn-load-intel").addEventListener("click", loadIntel);
    $("#intel-symbol").addEventListener("change", loadIntel);

    // Alerts
    $("#alert-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await api("/api/alerts", {
          method: "POST",
          body: JSON.stringify({
            symbol: $("#alert-symbol").value,
            condition: $("#alert-cond").value,
            price: Number($("#alert-price").value),
            note: $("#alert-note").value,
          }),
        });
        $("#alert-price").value = "";
        $("#alert-note").value = "";
        toast("Price alert added.", "success");
        loadAlerts();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    // Config save
    $("#config-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const watchlist = $("#cfg-watchlist")
        .value.split(",")
        .map((s) => s.trim().toUpperCase())
        .filter(Boolean);
      const isLiveSelected = !$("#cfg-paper").checked;
      if (isLiveSelected && !confirm("Switch to DHAN LIVE TRADING mode? Every order will still require Risk PASS + typed YES confirmation.")) {
        $("#cfg-paper").checked = true;
        return;
      }
      const updates = {
        budget_inr: Number($("#cfg-budget").value),
        max_loss_per_trade_inr: Number($("#cfg-max-loss").value),
        max_daily_loss_inr: Number($("#cfg-daily-loss").value),
        max_capital_per_trade_inr: Number($("#cfg-max-cap").value),
        max_trades_per_day: Number($("#cfg-max-trades").value),
        min_reward_to_risk: Number($("#cfg-min-rr").value),
        no_entries_before: $("#cfg-entry-start").value.trim(),
        no_entries_after: $("#cfg-entry-end").value.trim(),
        flat_by: $("#cfg-flat-by").value.trim(),
        opening_range_minutes: Number($("#cfg-or-mins").value),
        paper: $("#cfg-paper").checked,
        allow_short: $("#cfg-short").checked,
        allow_margin: $("#cfg-margin").checked,
        dhan_use_super_order: $("#cfg-super-order").checked,
        watchlist,
      };
      await api("/api/config", { method: "POST", body: JSON.stringify({ updates }) });
      toast("Rules saved to trader/config.json.", "success");
      loadDashboard();
    });

    // Dhan credentials
    $("#dhan-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      await api("/api/dhan/credentials", {
        method: "POST",
        body: JSON.stringify({
          client_id: $("#dhan-client-id").value,
          access_token: $("#dhan-access-token").value,
        }),
      });
      $("#dhan-access-token").value = "";
      toast("DhanHQ credentials saved securely to trader/.env.", "success");
      loadDashboard();
    });
    $("#btn-test-dhan").addEventListener("click", async () => {
      const box = $("#dhan-test-result");
      box.style.display = "block";
      box.className = "status-box";
      box.textContent = "Testing connection to api.dhan.co/v2/fundlimit…";
      const { data } = await api("/api/dhan/test", { method: "POST" });
      if (data.ok) {
        box.className = "status-box ok";
        box.textContent = `✓ Connected! Available Balance: ${fmtINR(data.funds.available_balance)} | Utilized: ${fmtINR(data.funds.utilized_amount)}`;
      } else {
        box.className = "status-box err";
        box.textContent = `✕ ${data.error}`;
      }
    });
    $("#btn-sync-scrips").addEventListener("click", async () => {
      const box = $("#dhan-test-result");
      box.style.display = "block";
      box.className = "status-box";
      box.textContent = "Downloading Dhan api-scrip-master.csv…";
      const { data } = await api("/api/dhan/sync-scrips", { method: "POST" });
      if (data.ok) {
        box.className = "status-box ok";
        box.textContent = `✓ Synced ${data.count.toLocaleString("en-IN")} NSE_EQ securityIds!`;
        loadDashboard();
      } else {
        box.className = "status-box err";
        box.textContent = `✕ ${data.error}`;
      }
    });

    window.addEventListener("resize", () => redrawVisibleCharts());
  }

  // Boot
  async function init() {
    startClock();
    bindEvents();
    await loadDashboard();
    await Promise.all([loadDeskChart(state.deskSymbol, "5m"), loadCachedScan()]);
    // Periodic dashboard refresh
    setInterval(loadDashboard, 18000);
  }

  document.addEventListener("DOMContentLoaded", init);
})();
