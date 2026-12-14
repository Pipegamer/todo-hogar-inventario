(function () {
  function readJsonScript(id) {
    var el = document.getElementById(id);
    if (!el) return null;
    try {
      return JSON.parse(el.textContent);
    } catch (e) {
      return null;
    }
  }

  function formatClp(num) {
    return "$" + Math.round(num).toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  }

  function getPalette() {
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    return {
      text: dark ? "#f8fafc" : "#0f172a",
      muted: dark ? "#94a3b8" : "#475569",
      grid: dark ? "rgba(148,163,184,0.16)" : "rgba(15,23,42,0.08)",
      surface: dark ? "#111827" : "#ffffff",
      accent: dark ? "#f97316" : "#ea580c",
      slate: dark ? "#64748b" : "#475569",
      danger: "#dc2626",
      warn: "#d97706",
      ok: "#16a34a",
      categories: ["#ea580c", "#1e293b", "#2563eb", "#16a34a", "#d97706"]
    };
  }

  function setupCanvas(canvas) {
    var dpr = window.devicePixelRatio || 1;
    var rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx: ctx, w: rect.width, h: rect.height };
  }

  function roundRect(ctx, x, y, w, h, r) {
    if (h <= 0 || w <= 0) return;
    var rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h);
    ctx.lineTo(x, y + h);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
    ctx.fill();
  }

  /* 1. Barras verticales: Stock Físico vs. Stock Mínimo por Sucursal */
  function drawBranchChart() {
    var canvas = document.getElementById("chartSucursales");
    var data = readJsonScript("data-sucursales");
    if (!canvas || !data || !data.length) return;

    var pal = getPalette();
    var c = setupCanvas(canvas);
    var ctx = c.ctx, w = c.w, h = c.h;
    var pad = { top: 26, right: 16, bottom: 44, left: 44 };
    var chartW = w - pad.left - pad.right;
    var chartH = h - pad.top - pad.bottom;

    var maxVal = Math.max.apply(null, data.map(function (d) { return Math.max(d.stock, d.minimo, 10); }));
    maxVal = Math.ceil(maxVal / 10) * 10;

    ctx.clearRect(0, 0, w, h);
    ctx.font = "11px system-ui, sans-serif";

    for (var i = 0; i <= 4; i++) {
      var val = Math.round((maxVal / 4) * i);
      var y = pad.top + chartH - (chartH * (i / 4));
      ctx.strokeStyle = pal.grid;
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(w - pad.right, y);
      ctx.stroke();
      ctx.fillStyle = pal.muted;
      ctx.textAlign = "right";
      ctx.fillText(val, pad.left - 8, y + 4);
    }

    var groupW = chartW / data.length;
    var barW = Math.min(34, groupW * 0.28);

    data.forEach(function (d, idx) {
      var cx = pad.left + groupW * idx + groupW / 2;
      var hStock = (d.stock / maxVal) * chartH;
      var hMin = (d.minimo / maxVal) * chartH;

      ctx.fillStyle = pal.accent;
      roundRect(ctx, cx - barW - 3, pad.top + chartH - hStock, barW, hStock, 6);

      ctx.fillStyle = pal.slate;
      roundRect(ctx, cx + 3, pad.top + chartH - hMin, barW, hMin, 6);

      ctx.fillStyle = pal.text;
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(d.stock, cx - barW / 2 - 3, pad.top + chartH - hStock - 6);
      ctx.fillStyle = pal.muted;
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillText(d.minimo, cx + barW / 2 + 3, pad.top + chartH - hMin - 6);

      var shortName = d.nombre.length > 18 ? d.nombre.slice(0, 17) + "…" : d.nombre;
      ctx.fillStyle = pal.text;
      ctx.fillText(shortName, cx, h - 14);
    });
  }

  /* 2. Donut: Valorización por Categoría ($ CLP) */
  function drawCategoryDonut() {
    var canvas = document.getElementById("chartCategorias");
    var data = readJsonScript("data-categorias");
    if (!canvas || !data || !data.length) return;

    var pal = getPalette();
    var c = setupCanvas(canvas);
    var ctx = c.ctx, w = c.w, h = c.h;
    var total = data.reduce(function (acc, d) { return acc + d.valor; }, 0);
    if (total <= 0) return;

    var cx = w * 0.34;
    var cy = h * 0.5;
    var radius = Math.min(w * 0.28, h * 0.4);
    var inner = radius * 0.62;
    var start = -Math.PI / 2;

    ctx.clearRect(0, 0, w, h);

    data.forEach(function (d, idx) {
      var angle = (d.valor / total) * Math.PI * 2;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.arc(cx, cy, radius, start, start + angle);
      ctx.closePath();
      ctx.fillStyle = pal.categories[idx % pal.categories.length];
      ctx.fill();
      start += angle;
    });

    ctx.beginPath();
    ctx.arc(cx, cy, inner, 0, Math.PI * 2);
    ctx.fillStyle = pal.surface;
    ctx.fill();

    ctx.fillStyle = pal.muted;
    ctx.font = "11px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Valor Total", cx, cy - 6);
    ctx.fillStyle = pal.text;
    ctx.font = "bold 12px system-ui, sans-serif";
    ctx.fillText(formatClp(total), cx, cy + 12);

    var legX = w * 0.65;
    var legY = Math.max(24, cy - (data.length * 36) / 2);
    data.forEach(function (d, idx) {
      var pct = Math.round((d.valor / total) * 100);
      var y = legY + idx * 42;
      ctx.fillStyle = pal.categories[idx % pal.categories.length];
      roundRect(ctx, legX, y, 10, 10, 3);
      ctx.fillStyle = pal.text;
      ctx.font = "bold 11.5px system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(d.nombre, legX + 16, y + 9);
      ctx.fillStyle = pal.muted;
      ctx.font = "11px system-ui, sans-serif";
      ctx.fillText(formatClp(d.valor) + " (" + pct + "%)", legX + 16, y + 24);
    });
  }

  /* 3. Barras horizontales: Cobertura de Stock (Riesgo de Quiebre) */
  function drawRiskChart() {
    var canvas = document.getElementById("chartRiesgo");
    var data = readJsonScript("data-riesgo");
    if (!canvas || !data || !data.length) return;

    var pal = getPalette();
    var c = setupCanvas(canvas);
    var ctx = c.ctx, w = c.w, h = c.h;
    var padLeft = 148, padRight = 54, padTop = 10, padBottom = 10;
    var availW = Math.max(60, w - padLeft - padRight);
    var rowH = (h - padTop - padBottom) / data.length;
    var maxPct = 200;

    ctx.clearRect(0, 0, w, h);

    data.forEach(function (d, idx) {
      var yCenter = padTop + rowH * idx + rowH / 2;
      var barH = Math.min(18, rowH * 0.52);
      var pctClamped = Math.min(d.cobertura_pct, maxPct);
      var fillW = Math.max(6, (pctClamped / maxPct) * availW);

      ctx.fillStyle = pal.text;
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.textAlign = "right";
      ctx.fillText(d.etiqueta, padLeft - 10, yCenter + 4);

      ctx.fillStyle = pal.grid;
      roundRect(ctx, padLeft, yCenter - barH / 2, availW, barH, 6);

      var barColor = d.cobertura_pct <= 100 ? pal.danger : (d.cobertura_pct <= 150 ? pal.warn : pal.ok);
      ctx.fillStyle = barColor;
      roundRect(ctx, padLeft, yCenter - barH / 2, fillW, barH, 6);

      ctx.fillStyle = pal.muted;
      ctx.font = "bold 11px system-ui, sans-serif";
      ctx.textAlign = "left";
      ctx.fillText(d.stock + "/" + d.minimo, padLeft + availW + 8, yCenter + 4);
    });
  }

  function renderAll() {
    drawBranchChart();
    drawCategoryDonut();
    drawRiskChart();
  }

  document.addEventListener("DOMContentLoaded", renderAll);
  window.addEventListener("resize", renderAll);
  window.addEventListener("todohogar:themechange", renderAll);
})();