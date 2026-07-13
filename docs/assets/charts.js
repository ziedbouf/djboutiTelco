/* =============================================================================
 * charts.js — tiny dependency-free SVG chart kit for the RA dashboard.
 * Djibouti Telecom palette. Each renderer draws into a container element.
 *   CDRCharts.bar(el, {labels, values, color, horizontal, fmt})
 *   CDRCharts.line(el, {labels, values, color, area, fmt})
 *   CDRCharts.donut(el, {labels, values, colors, fmt})
 * ========================================================================== */
(function (global) {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#f5821f", "#6db3ff", "#35c46b", "#f2b743", "#bc8cff", "#ff6f6f", "#56d4dd", "#ff9e47"];
  const AXIS = "#9fb2d6", GRID = "#213a6b";

  function el(name, attrs, txt) {
    const e = document.createElementNS(NS, name);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (txt != null) e.textContent = txt;
    return e;
  }
  function svg(w, h) { const s = el("svg", { viewBox: `0 0 ${w} ${h}`, width: "100%", height: h }); s.style.display = "block"; return s; }
  function fmtNum(v, fmt) { if (fmt === "int") return Math.round(v).toLocaleString(); if (fmt === "money") return Math.round(v).toLocaleString(); return (Math.round(v * 100) / 100).toLocaleString(); }
  function clear(host) { host.innerHTML = ""; }

  function bar(host, o) {
    clear(host);
    const labels = o.labels || [], values = (o.values || []).map(Number);
    const horizontal = !!o.horizontal, color = o.color || PALETTE[0], fmt = o.fmt;
    const W = 560, H = o.height || 260, m = horizontal ? { t: 8, r: 60, b: 24, l: 130 } : { t: 12, r: 12, b: 64, l: 56 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const s = svg(W, H); const g = el("g", { transform: `translate(${m.l},${m.t})` }); s.appendChild(g);
    const max = Math.max(1, ...values);
    if (horizontal) {
      const bh = ih / labels.length;
      labels.forEach((lb, i) => {
        const w = (values[i] / max) * iw, y = i * bh + bh * 0.15, h = bh * 0.7;
        const r = el("rect", { x: 0, y, width: Math.max(0, w), height: h, rx: 3, fill: color });
        r.appendChild(el("title", {}, `${lb}: ${fmtNum(values[i], fmt)}`)); g.appendChild(r);
        g.appendChild(el("text", { x: -8, y: y + h / 2 + 4, "text-anchor": "end", fill: AXIS, "font-size": 11 }, String(lb).slice(0, 20)));
        g.appendChild(el("text", { x: w + 6, y: y + h / 2 + 4, fill: "#fff", "font-size": 11 }, fmtNum(values[i], fmt)));
      });
    } else {
      for (let k = 0; k <= 4; k++) { const yy = ih * k / 4; g.appendChild(el("line", { x1: 0, y1: yy, x2: iw, y2: yy, stroke: GRID })); g.appendChild(el("text", { x: -8, y: yy + 3, "text-anchor": "end", fill: AXIS, "font-size": 10 }, fmtNum(max - max * k / 4, fmt))); }
      const bw = iw / labels.length;
      labels.forEach((lb, i) => {
        const h = (values[i] / max) * ih, x = i * bw + bw * 0.15, y = ih - h;
        const r = el("rect", { x, y, width: bw * 0.7, height: Math.max(0, h), rx: 3, fill: color });
        r.appendChild(el("title", {}, `${lb}: ${fmtNum(values[i], fmt)}`)); g.appendChild(r);
        const t = el("text", { x: x + bw * 0.35, y: ih + 14, "text-anchor": "end", fill: AXIS, "font-size": 10, transform: `rotate(-35 ${x + bw * 0.35} ${ih + 14})` }, String(lb).slice(0, 16));
        g.appendChild(t);
      });
    }
    host.appendChild(s);
  }

  function line(host, o) {
    clear(host);
    const labels = o.labels || [], values = (o.values || []).map(Number), color = o.color || PALETTE[1], fmt = o.fmt;
    const W = 560, H = o.height || 260, m = { t: 12, r: 14, b: 44, l: 56 };
    const iw = W - m.l - m.r, ih = H - m.t - m.b;
    const s = svg(W, H); const g = el("g", { transform: `translate(${m.l},${m.t})` }); s.appendChild(g);
    const max = Math.max(1, ...values), min = Math.min(0, ...values);
    const x = i => labels.length === 1 ? iw / 2 : iw * i / (labels.length - 1);
    const y = v => ih - (v - min) / (max - min || 1) * ih;
    for (let k = 0; k <= 4; k++) { const yy = ih * k / 4; g.appendChild(el("line", { x1: 0, y1: yy, x2: iw, y2: yy, stroke: GRID })); g.appendChild(el("text", { x: -8, y: yy + 3, "text-anchor": "end", fill: AXIS, "font-size": 10 }, fmtNum(max - (max - min) * k / 4, fmt))); }
    const pts = values.map((v, i) => [x(i), y(v)]);
    if (o.area && pts.length) g.appendChild(el("path", { d: `M${pts[0][0]},${ih} ` + pts.map(p => `L${p[0]},${p[1]}`).join(" ") + ` L${pts[pts.length - 1][0]},${ih} Z`, fill: color, "fill-opacity": .18 }));
    g.appendChild(el("polyline", { points: pts.map(p => p.join(",")).join(" "), fill: "none", stroke: color, "stroke-width": 2.5 }));
    pts.forEach((p, i) => { const c = el("circle", { cx: p[0], cy: p[1], r: 3.5, fill: color }); c.appendChild(el("title", {}, `${labels[i]}: ${fmtNum(values[i], fmt)}`)); g.appendChild(c); });
    const step = Math.ceil(labels.length / 12);
    labels.forEach((lb, i) => { if (i % step) return; g.appendChild(el("text", { x: x(i), y: ih + 16, "text-anchor": "middle", fill: AXIS, "font-size": 10 }, String(lb).slice(0, 14))); });
    host.appendChild(s);
  }

  function donut(host, o) {
    clear(host);
    const labels = o.labels || [], values = (o.values || []).map(Number), colors = o.colors || PALETTE, fmt = o.fmt;
    const W = 560, H = o.height || 260, cx = 150, cy = H / 2, R = Math.min(cy, 110) - 6, r0 = R * 0.58;
    const s = svg(W, H); const total = values.reduce((a, b) => a + b, 0) || 1; let ang = -Math.PI / 2;
    values.forEach((v, i) => {
      const a2 = ang + 2 * Math.PI * v / total, large = (a2 - ang) > Math.PI ? 1 : 0;
      const x1 = cx + R * Math.cos(ang), y1 = cy + R * Math.sin(ang), x2 = cx + R * Math.cos(a2), y2 = cy + R * Math.sin(a2);
      const xi1 = cx + r0 * Math.cos(a2), yi1 = cy + r0 * Math.sin(a2), xi2 = cx + r0 * Math.cos(ang), yi2 = cy + r0 * Math.sin(ang);
      const p = el("path", { d: `M${x1},${y1} A${R},${R} 0 ${large} 1 ${x2},${y2} L${xi1},${yi1} A${r0},${r0} 0 ${large} 0 ${xi2},${yi2} Z`, fill: colors[i % colors.length], stroke: "#071634", "stroke-width": 1.5 });
      p.appendChild(el("title", {}, `${labels[i]}: ${fmtNum(v, fmt)} (${(100 * v / total).toFixed(1)}%)`)); s.appendChild(p); ang = a2;
    });
    // legend
    labels.forEach((lb, i) => {
      const y = cy - (labels.length * 20) / 2 + i * 20 + 6;
      s.appendChild(el("rect", { x: 300, y: y - 10, width: 12, height: 12, rx: 2, fill: colors[i % colors.length] }));
      s.appendChild(el("text", { x: 318, y: y, fill: "#eaf1ff", "font-size": 12 }, `${String(lb).slice(0, 22)}  ·  ${(100 * values[i] / total).toFixed(1)}%`));
    });
    host.appendChild(s);
  }

  global.CDRCharts = { bar, line, donut, PALETTE };
})(window);
