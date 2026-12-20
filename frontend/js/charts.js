/* Zero-dependency HiDPI HTML5 Canvas Charting Engine for BharatTrader */

window.BharatCharts = (function () {
  function themeColors() {
    const cs = getComputedStyle(document.documentElement);
    const v = (k, fb) => (cs.getPropertyValue(k).trim() || fb);
    return {
      bg: v("--surface", "#ffffff"),
      grid: v("--border", "#e6ddd0"),
      text: v("--text-muted", "#696057"),
      textStrong: v("--text", "#1b1917"),
      accent: v("--accent", "#c2553a"),
      profit: v("--profit", "#158057"),
      loss: v("--loss", "#c53939"),
      info: v("--info", "#2d5f8b"),
      warn: v("--warn", "#b4690e"),
      mono: v("--mono", "monospace"),
    };
  }

  function prepCanvas(canvas) {
    if (!canvas) return null;
    const rect = canvas.parentElement.getBoundingClientRect();
    const w = Math.max(200, Math.floor(rect.width));
    const h = Math.max(120, Math.floor(rect.height));
    const dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h, dpr };
  }

  function drawBadgeRight(ctx, x, y, text, bgColor, fgColor, font) {
    ctx.save();
    ctx.font = font;
    const padX = 6;
    const tw = ctx.measureText(text).width + padX * 2;
    const th = 17;
    ctx.fillStyle = bgColor;
    ctx.beginPath();
    ctx.roundRect(x, y - th / 2, tw, th, 4);
    ctx.fill();
    ctx.fillStyle = fgColor;
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.fillText(text, x + padX, y + 0.5);
    ctx.restore();
  }

  /* ----------------------------------------------------------------
   * 1. Interactive Candlestick Chart (OR box + VWAP + SL/TGT/Entry)
   * ---------------------------------------------------------------- */
  function drawCandles(canvas, bars, opts = {}) {
    const setup = prepCanvas(canvas);
    if (!setup) return;
    const { ctx, w, h } = setup;
    const c = themeColors();

    ctx.clearRect(0, 0, w, h);
    if (!bars || !bars.length) {
      ctx.fillStyle = c.text;
      ctx.font = `13px ${c.mono}`;
      ctx.textAlign = "center";
      ctx.fillText("No chart data loaded", w / 2, h / 2);
      return;
    }

    const pad = { top: 14, right: 86, bottom: 26, left: 14 };
    const cw = w - pad.left - pad.right;
    const volH = Math.min(48, h * 0.17);
    const ch = h - pad.top - pad.bottom - volH - 6;

    // Price bounds including overlays
    let minP = Math.min(...bars.map((b) => b.low));
    let maxP = Math.max(...bars.map((b) => b.high));
    const orL = opts.or_levels;
    if (orL && orL.or_high && orL.or_low) {
      minP = Math.min(minP, orL.or_low);
      maxP = Math.max(maxP, orL.or_high);
    }
    if (opts.stop_price) minP = Math.min(minP, opts.stop_price);
    if (opts.target_price) maxP = Math.max(maxP, opts.target_price);
    if (opts.entry_price) {
      minP = Math.min(minP, opts.entry_price);
      maxP = Math.max(maxP, opts.entry_price);
    }
    const span = Math.max(0.5, maxP - minP);
    minP -= span * 0.08;
    maxP += span * 0.08;

    const maxVol = Math.max(1, ...bars.map((b) => b.volume || 0));
    const xOf = (i) => pad.left + ((i + 0.5) / bars.length) * cw;
    const yOf = (p) => pad.top + ((maxP - p) / (maxP - minP)) * ch;

    // Precompute overlay badge Y positions so gray axis ticks don't collide with SL/TGT/ENT pills
    const badgeYs = [];
    if (opts.stop_price && opts.stop_price >= minP && opts.stop_price <= maxP) badgeYs.push(yOf(opts.stop_price));
    if (opts.target_price && opts.target_price >= minP && opts.target_price <= maxP) badgeYs.push(yOf(opts.target_price));
    if (opts.entry_price && opts.entry_price >= minP && opts.entry_price <= maxP) badgeYs.push(yOf(opts.entry_price));

    // Horizontal gridlines & labels
    ctx.strokeStyle = c.grid;
    ctx.lineWidth = 1;
    ctx.font = `10.5px ${c.mono}`;
    ctx.fillStyle = c.text;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    const ticks = 5;
    for (let i = 0; i <= ticks; i++) {
      const p = minP + ((maxP - minP) * i) / ticks;
      const y = yOf(p);
      ctx.beginPath();
      ctx.setLineDash([2, 3]);
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (!badgeYs.some((by) => Math.abs(by - y) < 15)) {
        ctx.fillText("₹" + p.toFixed(1), w - pad.right + 6, y);
      }
    }

    // Opening range shaded box
    if (orL && orL.or_high && orL.or_low) {
      const yHi = yOf(orL.or_high);
      const yLo = yOf(orL.or_low);
      ctx.fillStyle = "rgba(194, 85, 58, 0.08)";
      ctx.fillRect(pad.left, yHi, cw, Math.max(2, yLo - yHi));

      ctx.strokeStyle = c.accent;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.left, yHi);
      ctx.lineTo(w - pad.right, yHi);
      ctx.moveTo(pad.left, yLo);
      ctx.lineTo(w - pad.right, yLo);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Volume bars
    const volTop = pad.top + ch + 6;
    const bodyW = Math.max(2, Math.min(11, (cw / bars.length) * 0.66));
    bars.forEach((b, i) => {
      const x = xOf(i);
      const vh = ((b.volume || 0) / maxVol) * volH;
      const bull = b.close >= b.open;
      ctx.fillStyle = bull ? "rgba(21,128,87,0.28)" : "rgba(197,57,57,0.28)";
      ctx.fillRect(x - bodyW / 2, volTop + volH - vh, bodyW, vh);
    });

    // Candlesticks
    bars.forEach((b, i) => {
      const x = xOf(i);
      const bull = b.close >= b.open;
      const color = bull ? c.profit : c.loss;
      const yH = yOf(b.high);
      const yL = yOf(b.low);
      const yO = yOf(b.open);
      const yC = yOf(b.close);

      ctx.strokeStyle = color;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.moveTo(x, yH);
      ctx.lineTo(x, yL);
      ctx.stroke();

      ctx.fillStyle = color;
      const top = Math.min(yO, yC);
      const bh = Math.max(1.5, Math.abs(yC - yO));
      ctx.fillRect(x - bodyW / 2, top, bodyW, bh);
    });

    // VWAP line
    if (bars.some((b) => b.vwap)) {
      ctx.strokeStyle = c.info;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      let started = false;
      bars.forEach((b, i) => {
        if (!b.vwap) return;
        const x = xOf(i);
        const y = yOf(b.vwap);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      });
      ctx.stroke();
    }

    // Horizontal trade level overlays
    const drawLevel = (price, color, label) => {
      if (!price || price < minP || price > maxP) return;
      const y = yOf(price);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      drawBadgeRight(ctx, w - pad.right + 4, y, `${label} ${price.toFixed(1)}`, color, "#fff", `bold 9.5px ${c.mono}`);
    };
    if (opts.stop_price) drawLevel(opts.stop_price, c.loss, "SL");
    if (opts.target_price) drawLevel(opts.target_price, c.profit, "TGT");
    if (opts.entry_price) drawLevel(opts.entry_price, c.accent, "ENT");

    // Entry marker triangle if triggered
    if (orL && orL.triggered && orL.entry_time) {
      const idx = bars.findIndex((b) => b.time === orL.entry_time);
      if (idx >= 0) {
        const x = xOf(idx);
        const y = yOf(bars[idx].low) + 12;
        ctx.fillStyle = c.accent;
        ctx.beginPath();
        ctx.moveTo(x, y - 6);
        ctx.lineTo(x - 5, y + 3);
        ctx.lineTo(x + 5, y + 3);
        ctx.closePath();
        ctx.fill();
      }
    }

    // X-axis time labels (adaptive spacing, never clipped/overlapping)
    ctx.fillStyle = c.text;
    ctx.font = `10px ${c.mono}`;
    ctx.textBaseline = "top";
    const maxLabels = Math.max(3, Math.floor(cw / 62));
    const step = Math.max(1, Math.ceil(bars.length / maxLabels));
    for (let i = 0; i < bars.length; i += step) {
      const lbl = bars[i].time || (bars[i].date || "").slice(5);
      const tx = xOf(i);
      ctx.textAlign = i === 0 ? "left" : i + step >= bars.length ? "right" : "center";
      ctx.fillText(lbl, i === 0 ? Math.max(pad.left, tx - 14) : tx, h - pad.bottom + 8);
    }

    // Interactive crosshair listener
    canvas._chartState = { bars, pad, cw, ch, volTop, volH, minP, maxP, xOf, yOf, opts };
    if (!canvas._hoverBound) {
      canvas._hoverBound = true;
      canvas.addEventListener("mousemove", (ev) => {
        const st = canvas._chartState;
        if (!st || !st.bars.length) return;
        const rect = canvas.getBoundingClientRect();
        const mx = ev.clientX - rect.left;
        if (mx < st.pad.left || mx > rect.width - st.pad.right) return;
        const idx = Math.max(0, Math.min(st.bars.length - 1, Math.floor(((mx - st.pad.left) / st.cw) * st.bars.length)));
        const b = st.bars[idx];
        if (st.opts.onHover) st.opts.onHover(b);
      });
    }
  }

  /* ----------------------------------------------------------------
   * 2. Time Machine 10,000-Replay Monte Carlo Fan Chart
   * ---------------------------------------------------------------- */
  function drawFanChart(canvas, fan) {
    const setup = prepCanvas(canvas);
    if (!setup) return;
    const { ctx, w, h } = setup;
    const c = themeColors();
    ctx.clearRect(0, 0, w, h);

    if (!fan || !fan.labels || !fan.labels.length) {
      ctx.fillStyle = c.text;
      ctx.font = `13px ${c.mono}`;
      ctx.textAlign = "center";
      ctx.fillText("Run Time Machine to simulate 10,000 replays", w / 2, h / 2);
      return;
    }

    const pad = { top: 16, right: 86, bottom: 26, left: 14 };
    const cw = w - pad.left - pad.right;
    const ch = h - pad.top - pad.bottom;
    const n = fan.labels.length;

    let allVals = [...fan.p10, ...fan.p90, fan.target, fan.stop, fan.entry];
    let minP = Math.min(...allVals);
    let maxP = Math.max(...allVals);
    const span = Math.max(0.5, maxP - minP);
    minP -= span * 0.08;
    maxP += span * 0.08;

    const xOf = (i) => pad.left + (i / Math.max(1, n - 1)) * cw;
    const yOf = (p) => pad.top + ((maxP - p) / (maxP - minP)) * ch;

    // Gridlines (skip gray ticks that collide with TGT/SL/ENT pills)
    const fanBadgeYs = [yOf(fan.target), yOf(fan.stop), yOf(fan.entry)];
    ctx.strokeStyle = c.grid;
    ctx.font = `10.5px ${c.mono}`;
    ctx.fillStyle = c.text;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const p = minP + ((maxP - minP) * i) / 4;
      const y = yOf(p);
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      if (!fanBadgeYs.some((by) => Math.abs(by - y) < 15)) {
        ctx.fillText("₹" + p.toFixed(1), w - pad.right + 6, y);
      }
    }

    // Quantile bands (P10-P90, P25-P75)
    const fillBand = (upper, lower, fill) => {
      ctx.fillStyle = fill;
      ctx.beginPath();
      upper.forEach((v, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(v)) : ctx.lineTo(xOf(i), yOf(v))));
      for (let i = lower.length - 1; i >= 0; i--) ctx.lineTo(xOf(i), yOf(lower[i]));
      ctx.closePath();
      ctx.fill();
    };
    fillBand(fan.p90, fan.p10, "rgba(194, 85, 58, 0.11)");
    fillBand(fan.p75, fan.p25, "rgba(194, 85, 58, 0.18)");

    // Sampled Monte Carlo paths
    (fan.sample_paths || []).forEach((sp) => {
      ctx.strokeStyle =
        sp.outcome === "TARGET"
          ? "rgba(21,128,87,0.22)"
          : sp.outcome === "STOP"
          ? "rgba(197,57,57,0.22)"
          : "rgba(120,110,100,0.16)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      sp.values.forEach((v, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(v)) : ctx.lineTo(xOf(i), yOf(v))));
      ctx.stroke();
    });

    // Median line (P50)
    ctx.strokeStyle = c.accent;
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    fan.p50.forEach((v, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(v)) : ctx.lineTo(xOf(i), yOf(v))));
    ctx.stroke();

    // Target / Stop / Entry lines
    const hLine = (p, color, lbl) => {
      const y = yOf(p);
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      drawBadgeRight(ctx, w - pad.right + 4, y, `${lbl} ${p.toFixed(1)}`, color, "#fff", `bold 9.5px ${c.mono}`);
    };
    hLine(fan.target, c.profit, "TGT");
    hLine(fan.stop, c.loss, "SL");
    hLine(fan.entry, c.textStrong, "ENT");

    // X-axis times (adaptive spacing, clamp edges)
    ctx.fillStyle = c.text;
    ctx.font = `10px ${c.mono}`;
    ctx.textBaseline = "top";
    const maxLabels = Math.max(3, Math.floor(cw / 64));
    const step = Math.max(1, Math.ceil(n / maxLabels));
    for (let i = 0; i < n; i += step) {
      ctx.textAlign = i === 0 ? "left" : i + step >= n ? "right" : "center";
      ctx.fillText(fan.labels[i], xOf(i), h - pad.bottom + 8);
    }
  }

  /* ----------------------------------------------------------------
   * 3. Equity Curve Area Chart
   * ---------------------------------------------------------------- */
  function drawEquityCurve(canvas, curve, startingCapital = 100000) {
    const setup = prepCanvas(canvas);
    if (!setup) return;
    const { ctx, w, h } = setup;
    const c = themeColors();
    ctx.clearRect(0, 0, w, h);

    const pts = curve && curve.length ? curve : [{ label: "Start", equity: startingCapital }, { label: "Now", equity: startingCapital }];
    const vals = pts.map((p) => Number(p.equity || startingCapital));
    let minV = Math.min(...vals, startingCapital);
    let maxV = Math.max(...vals, startingCapital);
    const padSpan = Math.max(250, (maxV - minV) * 0.2);
    minV -= padSpan;
    maxV += padSpan;

    const pad = { top: 14, right: 78, bottom: 24, left: 16 };
    const cw = w - pad.left - pad.right;
    const ch = h - pad.top - pad.bottom;
    const xOf = (i) => pad.left + (i / Math.max(1, pts.length - 1)) * cw;
    const yOf = (v) => pad.top + ((maxV - v) / (maxV - minV)) * ch;

    // Grid
    ctx.strokeStyle = c.grid;
    ctx.font = `10px ${c.mono}`;
    ctx.fillStyle = c.text;
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 4; i++) {
      const v = minV + ((maxV - minV) * i) / 4;
      const y = yOf(v);
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.fillText("₹" + Math.round(v).toLocaleString("en-IN"), w - pad.right + 6, y);
    }

    // Baseline (starting capital)
    const yBase = yOf(startingCapital);
    ctx.strokeStyle = c.text;
    ctx.globalAlpha = 0.35;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(pad.left, yBase);
    ctx.lineTo(w - pad.right, yBase);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.globalAlpha = 1;

    const lastVal = vals[vals.length - 1];
    const strokeColor = lastVal >= startingCapital ? c.profit : c.loss;
    const fillColor = lastVal >= startingCapital ? "rgba(21,128,87,0.13)" : "rgba(197,57,57,0.13)";

    ctx.fillStyle = fillColor;
    ctx.beginPath();
    ctx.moveTo(xOf(0), yBase);
    vals.forEach((v, i) => ctx.lineTo(xOf(i), yOf(v)));
    ctx.lineTo(xOf(vals.length - 1), yBase);
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    vals.forEach((v, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(v)) : ctx.lineTo(xOf(i), yOf(v))));
    ctx.stroke();

    // End dot
    ctx.fillStyle = strokeColor;
    ctx.beginPath();
    ctx.arc(xOf(vals.length - 1), yOf(lastVal), 4, 0, Math.PI * 2);
    ctx.fill();

    // X labels (clamp first/last so edges never clip)
    ctx.fillStyle = c.text;
    ctx.textBaseline = "top";
    const maxLabels = Math.max(2, Math.floor(cw / 68));
    const step = Math.max(1, Math.ceil(pts.length / maxLabels));
    for (let i = 0; i < pts.length; i += step) {
      ctx.textAlign = i === 0 ? "left" : i + step >= pts.length ? "right" : "center";
      ctx.fillText(pts[i].label || "", xOf(i), h - pad.bottom + 7);
    }
  }

  /* ----------------------------------------------------------------
   * 4. Quarterly Revenue & Net Profit Bar Chart
   * ---------------------------------------------------------------- */
  function drawQuarterlyBars(canvas, quarterly) {
    const setup = prepCanvas(canvas);
    if (!setup) return;
    const { ctx, w, h } = setup;
    const c = themeColors();
    ctx.clearRect(0, 0, w, h);

    if (!quarterly || !quarterly.length) {
      ctx.fillStyle = c.text;
      ctx.font = `12px ${c.mono}`;
      ctx.textAlign = "center";
      ctx.fillText("No quarterly data available", w / 2, h / 2);
      return;
    }

    const pad = { top: 22, right: 14, bottom: 26, left: 54 };
    const cw = w - pad.left - pad.right;
    const ch = h - pad.top - pad.bottom;
    const maxV = Math.max(10, ...quarterly.map((q) => Math.max(q.revenue_cr || 0, q.net_profit_cr || 0)));

    // Header legend
    ctx.font = `10.5px ${c.mono}`;
    ctx.fillStyle = c.accent;
    ctx.fillRect(pad.left, 5, 9, 9);
    ctx.fillStyle = c.text;
    ctx.fillText("Revenue (₹ Cr)", pad.left + 13, 13);
    ctx.fillStyle = c.profit;
    ctx.fillRect(pad.left + 115, 5, 9, 9);
    ctx.fillStyle = c.text;
    ctx.fillText("Net Profit (₹ Cr)", pad.left + 128, 13);

    const grpW = cw / quarterly.length;
    const barW = Math.min(24, grpW * 0.34);

    // Axis ticks
    ctx.strokeStyle = c.grid;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (let i = 0; i <= 3; i++) {
      const v = (maxV * i) / 3;
      const y = pad.top + ch - (v / maxV) * ch;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.fillStyle = c.text;
      ctx.fillText(Math.round(v).toLocaleString("en-IN"), pad.left - 6, y);
    }

    quarterly.forEach((q, i) => {
      const cx = pad.left + grpW * i + grpW / 2;
      const rh = Math.max(2, ((q.revenue_cr || 0) / maxV) * ch);
      const nh = Math.max(2, (Math.max(0, q.net_profit_cr || 0) / maxV) * ch);

      ctx.fillStyle = c.accent;
      ctx.fillRect(cx - barW - 2, pad.top + ch - rh, barW, rh);

      ctx.fillStyle = (q.net_profit_cr || 0) >= 0 ? c.profit : c.loss;
      ctx.fillRect(cx + 2, pad.top + ch - nh, barW, nh);

      ctx.fillStyle = c.text;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      ctx.fillText(q.period, cx, h - pad.bottom + 8);
    });
  }

  /* ----------------------------------------------------------------
   * 5. Inline SVG Sparkline for Scanner Rows
   * ---------------------------------------------------------------- */
  function sparklineSVG(values, up = true) {
    if (!values || values.length < 2) return "";
    const w = 78;
    const h = 22;
    const min = Math.min(...values);
    const max = Math.max(...values);
    const span = Math.max(0.01, max - min);
    const pts = values
      .map((v, i) => {
        const x = (i / (values.length - 1)) * w;
        const y = h - 2 - ((v - min) / span) * (h - 4);
        return `${x.toFixed(1)},${y.toFixed(1)}`;
      })
      .join(" ");
    const col = up ? "var(--profit)" : "var(--loss)";
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><polyline fill="none" stroke="${col}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" points="${pts}"/></svg>`;
  }

  return {
    drawCandles,
    drawFanChart,
    drawEquityCurve,
    drawQuarterlyBars,
    sparklineSVG,
  };
})();
