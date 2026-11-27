/* SE-Charts: a tiny dependency-free interactive chart library (canvas).
   Why own library? The exam room may have no internet - no CDN = charts ALWAYS render.
   Features: hover crosshair + tooltip, drag-to-zoom (x), double-click reset, legend toggle,
   clickable markers, uncertainty bands, stacked areas, bars, heatmaps. */
(function () {
  "use strict";
  const DPR = () => window.devicePixelRatio || 1;
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const TH = ["อา", "จ", "อ", "พ", "พฤ", "ศ", "ส"];
  const MON = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."];

  function fmtTime(t, span) {
    const d = new Date(t * 1000);
    const dd = d.getUTCDate(), mm = MON[d.getUTCMonth()], hh = String(d.getUTCHours()).padStart(2, "0");
    if (span !== undefined && span > 120 * 86400) return `${mm} ${String(d.getUTCFullYear()).slice(2)}`;
    if (span !== undefined && span > 3 * 86400) return `${dd} ${mm}`;
    return `${dd} ${mm} ${hh}:00`;
  }
  function fmtFull(t) {
    const d = new Date(t * 1000);
    return `${TH[d.getUTCDay()]} ${d.getUTCDate()} ${MON[d.getUTCMonth()]} ${d.getUTCFullYear()} ${String(d.getUTCHours()).padStart(2, "0")}:${String(d.getUTCMinutes()).padStart(2, "0")}`;
  }
  function niceTicks(lo, hi, n) {
    if (!(hi > lo)) { hi = lo + 1; }
    const span = hi - lo, step0 = span / Math.max(n, 1), mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || 10 * mag;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  function timeTicks(lo, hi, n) {
    const span = hi - lo;
    const steps = [3600, 3 * 3600, 6 * 3600, 12 * 3600, 86400, 2 * 86400, 7 * 86400, 14 * 86400, 30 * 86400, 61 * 86400, 91 * 86400, 182 * 86400];
    const step = steps.find((s) => span / s <= n) || 365 * 86400;
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v);
    return out;
  }
  function el(tag, cls, parent) { const e = document.createElement(tag); if (cls) e.className = cls; if (parent) parent.appendChild(e); return e; }
  function esc(s) { return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]); }

  /* ------------------------------------------------------------------ base */
  class Base {
    constructor(host, opt) {
      this.host = typeof host === "string" ? document.querySelector(host) : host;
      this.host.innerHTML = "";
      this.host.classList.add("sec-wrap");
      this.opt = opt;
      this.legendEl = opt.legend === false ? null : el("div", "sec-legend", this.host);
      this.box = el("div", "sec-box", this.host);
      this.cv = el("canvas", "sec-canvas", this.box);
      this.tip = el("div", "sec-tip", this.box);
      this.tip.hidden = true;
      this.ctx = this.cv.getContext("2d");
      this.h = opt.height || 280;
      this.box.style.height = this.h + "px";
      this.hidden = new Set();
      this.ro = new ResizeObserver(() => this.draw());
      this.ro.observe(this.box);
      this.cv.setAttribute("role", "img");
      this.cv.setAttribute("aria-label", opt.ariaLabel || opt.title || "chart");
    }
    size() {
      const w = this.box.clientWidth, h = this.box.clientHeight, r = DPR();
      if (this.cv.width !== Math.round(w * r) || this.cv.height !== Math.round(h * r)) {
        this.cv.width = Math.round(w * r); this.cv.height = Math.round(h * r);
        this.cv.style.width = w + "px"; this.cv.style.height = h + "px";
      }
      this.ctx.setTransform(r, 0, 0, r, 0, 0);
      return [w, h];
    }
    theme() {
      return { grid: css("--grid"), axis: css("--axis"), muted: css("--text-muted"), text: css("--text-2"), surface: css("--surface") };
    }
    legend(items) {
      if (!this.legendEl) return;
      this.legendEl.innerHTML = "";
      items.forEach((it) => {
        const b = el("button", "sec-leg" + (this.hidden.has(it.key) ? " off" : ""), this.legendEl);
        b.type = "button";
        b.innerHTML = `<i class="sw ${it.kind || "line"}" style="--c:${it.color}"></i>${esc(it.name)}`;
        b.title = "คลิกเพื่อซ่อน/แสดง";
        b.onclick = () => { this.hidden.has(it.key) ? this.hidden.delete(it.key) : this.hidden.add(it.key); this.draw(); };
      });
    }
    showTip(x, y, html) {
      this.tip.innerHTML = html; this.tip.hidden = false;
      const bw = this.box.clientWidth, tw = this.tip.offsetWidth, th = this.tip.offsetHeight;
      let lx = x + 14; if (lx + tw > bw) lx = x - tw - 14; if (lx < 0) lx = 4;
      let ly = y - th / 2; ly = Math.max(2, Math.min(ly, this.box.clientHeight - th - 2));
      this.tip.style.left = lx + "px"; this.tip.style.top = ly + "px";
    }
    hideTip() { this.tip.hidden = true; }
    destroy() { this.ro.disconnect(); }
  }

  /* ------------------------------------------------------------------ line / area / band */
  class Line extends Base {
    constructor(host, opt) {
      super(host, opt);
      this.x = opt.x; this.view = null;
      this.pad = { l: 48, r: 14, t: 10, b: 28 };
      this.bind();
      this.draw();
    }
    update(opt) { Object.assign(this.opt, opt); if (opt.x) { this.x = opt.x; this.view = null; } this.draw(); }
    xr() {
      const x = this.x; if (!x.length) return [0, 1];
      return this.view || [x[0], x[x.length - 1]];
    }
    series() { return (this.opt.series || []).filter((s) => !this.hidden.has(s.name)); }
    yr(i0, i1) {
      if (this.opt.yRange) return this.opt.yRange;
      let lo = Infinity, hi = -Infinity;
      const upd = (v) => { if (v != null && isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; } };
      const ss = this.series();
      if (this.opt.stacked) {
        for (let i = i0; i <= i1; i++) { let s = 0; ss.forEach((se) => { s += se.data[i] || 0; }); upd(s); }
      } else ss.forEach((se) => { for (let i = i0; i <= i1; i++) upd(se.data[i]); });
      (this.opt.bands || []).filter((b) => !this.hidden.has(b.name)).forEach((b) => { for (let i = i0; i <= i1; i++) { upd(b.lo[i]); upd(b.hi[i]); } });
      (this.opt.hlines || []).forEach((h) => upd(h.y));
      if (lo === Infinity) { lo = 0; hi = 1; }
      if (this.opt.zero !== false) lo = Math.min(0, lo);
      const p = (hi - lo) * 0.06 || 0.5;
      return [lo, hi + p];
    }
    idxRange(x0, x1) {
      const x = this.x; let i0 = 0, i1 = x.length - 1;
      while (i0 < x.length - 1 && x[i0] < x0) i0++;
      while (i1 > 0 && x[i1] > x1) i1--;
      return [Math.max(0, i0 - 1), Math.min(x.length - 1, i1 + 1)];
    }
    draw() {
      const [W, H] = this.size(); const c = this.ctx, t = this.theme(), o = this.opt, P = this.pad;
      P.t = o.yLabel ? 22 : 10;
      c.clearRect(0, 0, W, H);
      const leg = [];
      (o.bands || []).forEach((b) => leg.push({ key: b.name, name: b.name, color: b.color, kind: "band" }));
      (o.series || []).forEach((s) => leg.push({ key: s.name, name: s.name, color: s.color, kind: s.area || o.stacked ? "area" : s.dash ? "dash" : "line" }));
      (o.markerLegend || []).forEach((m) => leg.push({ key: m.name, name: m.name, color: m.color, kind: "dot" }));
      if (leg.length > 1 || o.alwaysLegend) this.legend(leg); else if (this.legendEl) this.legendEl.innerHTML = "";
      if (!this.x.length) { c.fillStyle = t.muted; c.font = "13px var(--font)"; c.fillText("ไม่มีข้อมูลในช่วงนี้", W / 2 - 50, H / 2); return; }
      const [x0, x1] = this.xr(); const [i0, i1] = this.idxRange(x0, x1); const [y0, y1] = this.yr(i0, i1);
      const X = (v) => P.l + ((v - x0) / (x1 - x0 || 1)) * (W - P.l - P.r);
      const Y = (v) => H - P.b - ((v - y0) / (y1 - y0 || 1)) * (H - P.t - P.b);
      this.X = X; this.Y = Y; this.dims = [W, H];
      c.font = "11px " + css("--font");
      // grid + y ticks
      c.strokeStyle = t.grid; c.lineWidth = 1; c.fillStyle = t.muted; c.textAlign = "right"; c.textBaseline = "middle";
      niceTicks(y0, y1, Math.max(3, Math.floor((H - 40) / 45))).forEach((v) => {
        const y = Math.round(Y(v)) + 0.5; c.beginPath(); c.moveTo(P.l, y); c.lineTo(W - P.r, y); c.stroke();
        c.fillText((o.yFmt || ((x) => +x.toFixed(2)))(v), P.l - 6, y);
      });
      // x ticks
      c.textAlign = "center"; c.textBaseline = "top";
      const span = x1 - x0;
      const ticks = o.xType === "num" ? niceTicks(x0, x1, Math.floor(W / 80)) : timeTicks(x0, x1, Math.floor(W / 90));
      ticks.forEach((v) => { const x = X(v); if (x < P.l || x > W - P.r) return; c.fillText(o.xType === "num" ? (o.xFmt ? o.xFmt(v) : v) : fmtTime(v, span), x, H - P.b + 6); });
      c.strokeStyle = t.axis; c.beginPath(); c.moveTo(P.l, H - P.b + 0.5); c.lineTo(W - P.r, H - P.b + 0.5); c.stroke();
      if (o.yLabel) { c.textAlign = "left"; c.textBaseline = "top"; c.fillStyle = t.muted; c.fillText(o.yLabel, 4, 2); }
      c.save(); c.beginPath(); c.rect(P.l, P.t - 2, W - P.l - P.r, H - P.t - P.b + 2); c.clip();
      // vertical spans (e.g. test period, anomalies)
      (o.vspans || []).forEach((s) => {
        c.fillStyle = s.color; const a = X(Math.max(s.x0, x0)), b = X(Math.min(s.x1, x1));
        if (b > a) c.fillRect(a, P.t, Math.max(b - a, 2), H - P.t - P.b);
        if (s.label && b - a > 40) { c.fillStyle = t.muted; c.textAlign = "left"; c.fillText(s.label, a + 4, P.t + 2); }
      });
      // bands
      (o.bands || []).forEach((b) => {
        if (this.hidden.has(b.name)) return;
        c.fillStyle = b.color; c.beginPath(); let started = false, seg = [];
        const flush = () => {
          if (seg.length < 2) { seg = []; return; }
          c.beginPath(); seg.forEach(([x, lo], k) => (k ? c.lineTo(x, Y(lo)) : c.moveTo(x, Y(lo))));
          for (let k = seg.length - 1; k >= 0; k--) c.lineTo(seg[k][0], Y(seg[k][2]));
          c.closePath(); c.fill(); seg = [];
        };
        for (let i = i0; i <= i1; i++) {
          if (b.lo[i] == null || b.hi[i] == null) { flush(); continue; }
          seg.push([X(this.x[i]), b.lo[i], b.hi[i]]);
        }
        flush(); void started;
      });
      // hlines
      (o.hlines || []).forEach((hl) => {
        c.strokeStyle = hl.color; c.setLineDash([6, 4]); c.lineWidth = 1.5; const y = Y(hl.y);
        c.beginPath(); c.moveTo(P.l, y); c.lineTo(W - P.r, y); c.stroke(); c.setLineDash([]);
        c.fillStyle = hl.color; c.textAlign = "right"; c.textBaseline = "bottom"; c.fillText(hl.label || "", W - P.r - 4, y - 3);
      });
      // series
      const ss = o.series || [];
      const stackBase = new Array(this.x.length).fill(0);
      ss.forEach((s) => {
        if (this.hidden.has(s.name)) return;
        c.strokeStyle = s.color; c.lineWidth = s.width || 2; c.lineJoin = "round";
        c.setLineDash(s.dash ? [5, 4] : []);
        if (o.stacked) {
          const top = [];
          for (let i = i0; i <= i1; i++) top.push([X(this.x[i]), stackBase[i] + (s.data[i] || 0), stackBase[i], s.data[i] == null]);
          c.fillStyle = s.color; c.globalAlpha = 0.85; c.beginPath();
          top.forEach(([x, v], k) => (k ? c.lineTo(x, Y(v)) : c.moveTo(x, Y(v))));
          for (let k = top.length - 1; k >= 0; k--) c.lineTo(top[k][0], Y(top[k][2]));
          c.closePath(); c.fill(); c.globalAlpha = 1;
          c.strokeStyle = t.surface; c.lineWidth = 1; c.beginPath(); top.forEach(([x, v], k) => (k ? c.lineTo(x, Y(v)) : c.moveTo(x, Y(v)))); c.stroke();
          for (let i = i0; i <= i1; i++) stackBase[i] += s.data[i] || 0;
          return;
        }
        c.beginPath(); let pen = false, pts = 0;
        for (let i = i0; i <= i1; i++) {
          const v = s.data[i]; if (v == null) { pen = false; continue; }
          const x = X(this.x[i]), y = Y(v);
          if (!pen) { c.moveTo(x, y); pen = true; } else c.lineTo(x, y); pts++;
        }
        c.stroke(); c.setLineDash([]);
        if (s.area) {
          c.globalAlpha = 0.12; c.fillStyle = s.color; c.beginPath(); let first = null, last = null;
          for (let i = i0; i <= i1; i++) { const v = s.data[i]; if (v == null) continue; const x = X(this.x[i]); if (first == null) { first = x; c.moveTo(x, Y(y0)); } c.lineTo(x, Y(v)); last = x; }
          if (last != null) { c.lineTo(last, Y(y0)); c.closePath(); c.fill(); } c.globalAlpha = 1;
        }
        if (pts < 40 && s.points !== false) { c.fillStyle = s.color; for (let i = i0; i <= i1; i++) { const v = s.data[i]; if (v == null) continue; c.beginPath(); c.arc(X(this.x[i]), Y(v), 2.5, 0, 7); c.fill(); } }
      });
      // markers (clickable)
      this.mk = [];
      (o.markers || []).forEach((m) => {
        if (m.x < x0 || m.x > x1 || m.y == null) return;
        if (m.group && this.hidden.has(m.group)) return;
        const x = X(m.x), y = Y(m.y);
        c.fillStyle = m.color; c.strokeStyle = t.surface; c.lineWidth = 2;
        c.beginPath(); c.arc(x, y, m.r || 5, 0, 7); c.fill(); c.stroke();
        this.mk.push({ x, y, m });
      });
      c.restore();
      // drag selection
      if (this.drag && Math.abs(this.drag.x1 - this.drag.x0) > 3) {
        c.fillStyle = css("--sel"); const a = Math.min(this.drag.x0, this.drag.x1), b = Math.max(this.drag.x0, this.drag.x1);
        c.fillRect(a, P.t, b - a, H - P.t - P.b);
      }
      // hover crosshair
      if (this.hover != null) {
        const x = X(this.x[this.hover]); c.strokeStyle = t.axis; c.lineWidth = 1; c.beginPath(); c.moveTo(x + 0.5, P.t); c.lineTo(x + 0.5, H - P.b); c.stroke();
        let acc = 0;
        ss.forEach((s) => {
          if (this.hidden.has(s.name)) return; let v = s.data[this.hover]; if (v == null) return;
          if (o.stacked) { acc += v; v = acc; }
          c.fillStyle = s.color; c.strokeStyle = t.surface; c.lineWidth = 2; c.beginPath(); c.arc(x, Y(v), 4.5, 0, 7); c.fill(); c.stroke();
        });
      }
      if (this.view && this.opt.onZoomInfo !== false) {
        c.fillStyle = t.muted; c.textAlign = "right"; c.textBaseline = "top"; c.font = "11px " + css("--font");
        c.fillText("ดับเบิลคลิกเพื่อรีเซ็ตการซูม", W - P.r, P.t);
      }
    }
    nearest(px) {
      const x = this.x; if (!x.length) return null; const [x0, x1] = this.xr(); const [W] = this.dims;
      const v = x0 + ((px - this.pad.l) / (W - this.pad.l - this.pad.r)) * (x1 - x0);
      let lo = 0, hi = x.length - 1;
      while (hi - lo > 1) { const m = (lo + hi) >> 1; if (x[m] < v) lo = m; else hi = m; }
      return Math.abs(x[lo] - v) < Math.abs(x[hi] - v) ? lo : hi;
    }
    bind() {
      const cv = this.cv;
      cv.addEventListener("mousemove", (e) => {
        const r = cv.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
        if (this.drag) { this.drag.x1 = px; this.draw(); return; }
        const hitM = (this.mk || []).find((k) => Math.hypot(k.x - px, k.y - py) < 9);
        cv.style.cursor = hitM ? "pointer" : "crosshair";
        if (hitM && hitM.m.tip) { this.hover = null; this.draw(); this.showTip(px, py, hitM.m.tip); return; }
        const i = this.nearest(px); if (i == null) return; this.hover = i; this.draw();
        const o = this.opt; const xs = this.x[i];
        let html = `<b>${o.xType === "num" ? (o.xFmt ? o.xFmt(xs) : xs) : fmtFull(xs)}</b>`;
        (o.bands || []).forEach((b) => { if (!this.hidden.has(b.name) && b.lo[i] != null) html += `<div class="r"><i class="sw band" style="--c:${b.color}"></i>${esc(b.name)}<span>${(o.fmt || fmtNum)(b.lo[i])} – ${(o.fmt || fmtNum)(b.hi[i])}</span></div>`; });
        let tot = 0;
        (o.series || []).forEach((s) => { if (this.hidden.has(s.name)) return; const v = s.data[i]; if (v == null) return; tot += v; html += `<div class="r"><i class="sw ${o.stacked ? "area" : "line"}" style="--c:${s.color}"></i>${esc(s.name)}<span>${(o.fmt || fmtNum)(v)}</span></div>`; });
        if (o.stacked) html += `<div class="r tot">รวม<span>${(o.fmt || fmtNum)(tot)}</span></div>`;
        if (o.extraTip) html += o.extraTip(i) || "";
        this.showTip(px, py, html);
      });
      cv.addEventListener("mouseleave", () => { this.hover = null; this.hideTip(); if (!this.drag) this.draw(); });
      cv.addEventListener("mousedown", (e) => { const r = cv.getBoundingClientRect(); this.drag = { x0: e.clientX - r.left, x1: e.clientX - r.left }; });
      window.addEventListener("mouseup", () => {
        if (!this.drag) return; const d = this.drag; this.drag = null;
        if (Math.abs(d.x1 - d.x0) > 8) {
          const [x0, x1] = this.xr(); const [W] = this.dims; const f = (px) => x0 + ((px - this.pad.l) / (W - this.pad.l - this.pad.r)) * (x1 - x0);
          const a = f(Math.min(d.x0, d.x1)), b = f(Math.max(d.x0, d.x1));
          this.view = [a, b]; if (this.opt.onZoom) this.opt.onZoom(a, b);
        }
        this.draw();
      });
      cv.addEventListener("click", (e) => {
        const r = cv.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top;
        const hit = (this.mk || []).find((k) => Math.hypot(k.x - px, k.y - py) < 9);
        if (hit && hit.m.onClick) hit.m.onClick(hit.m);
        else if (this.opt.onClickX && this.hover != null) this.opt.onClickX(this.x[this.hover], this.hover);
      });
      cv.addEventListener("dblclick", () => { this.view = null; if (this.opt.onZoom) this.opt.onZoom(null, null); this.draw(); });
    }
  }
  function fmtNum(v) { return v == null ? "–" : Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2); }

  /* ------------------------------------------------------------------ bars */
  class Bar extends Base {
    constructor(host, opt) { super(host, opt); this.bind(); this.draw(); }
    update(opt) { Object.assign(this.opt, opt); this.draw(); }
    draw() {
      const [W, H] = this.size(); const c = this.ctx, t = this.theme(), o = this.opt;
      c.clearRect(0, 0, W, H);
      const ss = o.series.filter((s) => !this.hidden.has(s.name));
      if (o.series.length > 1) this.legend(o.series.map((s) => ({ key: s.name, name: s.name, color: s.color, kind: "area" })));
      const n = o.labels.length; const hz = !!o.horizontal;
      const P = hz ? { l: o.labelWidth || 150, r: 50, t: 6, b: 22 } : { l: 46, r: 10, t: 12, b: o.rotate ? 60 : 30 };
      let lo = 0, hi = 0;
      for (let i = 0; i < n; i++) {
        if (o.stacked) { let s = 0; ss.forEach((se) => (s += se.data[i] || 0)); hi = Math.max(hi, s); }
        else ss.forEach((se) => { const v = se.data[i]; if (v != null) { hi = Math.max(hi, v); lo = Math.min(lo, v); } });
      }
      if (o.max != null) hi = o.max; if (o.min != null) lo = o.min; else hi *= 1.08;
      c.font = "11px " + css("--font");
      const len = hz ? W - P.l - P.r : H - P.t - P.b, cross = hz ? H - P.t - P.b : W - P.l - P.r;
      const V = (v) => ((v - lo) / (hi - lo || 1)) * len;
      const band = cross / n, groupW = band * 0.72, k = o.stacked ? 1 : ss.length, bw = Math.max(2, groupW / k - (k > 1 ? 2 : 0));
      // grid
      c.strokeStyle = t.grid; c.fillStyle = t.muted; c.lineWidth = 1;
      niceTicks(lo, hi, hz ? Math.floor(W / 90) : 5).forEach((v) => {
        if (hz) { const x = P.l + V(v) + 0.5; c.beginPath(); c.moveTo(x, P.t); c.lineTo(x, H - P.b); c.stroke(); c.textAlign = "center"; c.textBaseline = "top"; c.fillText((o.fmt || fmtNum)(v), x, H - P.b + 5); }
        else { const y = H - P.b - V(v) + 0.5; c.beginPath(); c.moveTo(P.l, y); c.lineTo(W - P.r, y); c.stroke(); c.textAlign = "right"; c.textBaseline = "middle"; c.fillText((o.fmt || fmtNum)(v), P.l - 6, y); }
      });
      this.rects = [];
      for (let i = 0; i < n; i++) {
        const base = (hz ? P.t : P.l) + band * i + (band - groupW) / 2; let acc = 0;
        ss.forEach((s, j) => {
          const v = s.data[i]; if (v == null) return;
          const a = o.stacked ? V(acc) - V(0) : 0; const L = V(v) - V(0);
          const pos = o.stacked ? base : base + j * (bw + 2);
          const col = typeof s.color === "function" ? s.color(i, v) : s.color;
          c.fillStyle = (o.highlight != null && o.highlight !== i) ? col + "66" : col;
          let rx, ry, rw, rh;
          if (hz) { rx = P.l + V(0) + a + (o.stacked && acc ? 1 : 0); ry = pos; rw = L - (o.stacked && acc ? 1 : 0); rh = o.stacked ? groupW : bw; }
          else { rx = pos; ry = H - P.b - V(0) - a - L; rw = o.stacked ? groupW : bw; rh = L - (o.stacked && acc ? 2 : 0); }
          if (rw < 0) { rx += rw; rw = -rw; } if (rh < 0) { ry += rh; rh = -rh; }
          roundRect(c, rx, ry, rw, rh, Math.min(4, rw / 2, rh / 2), hz ? "r" : "t"); c.fill();
          this.rects.push({ rx, ry, rw, rh, i, s, v });
          acc += v;
          if (o.valueLabels && !o.stacked) {
            c.fillStyle = t.text; c.textBaseline = "middle"; c.textAlign = hz ? "left" : "center";
            if (hz) c.fillText((o.fmt || fmtNum)(v), rx + rw + 4, ry + rh / 2); else c.fillText((o.fmt || fmtNum)(v), rx + rw / 2, ry - 7);
          }
        });
        c.fillStyle = t.text; const lab = o.labels[i];
        if (hz) { c.textAlign = "right"; c.textBaseline = "middle"; c.fillText(trunc(c, lab, P.l - 8), P.l - 6, base + groupW / 2); }
        else if (o.rotate) { c.save(); c.translate(base + groupW / 2, H - P.b + 6); c.rotate(-Math.PI / 4); c.textAlign = "right"; c.textBaseline = "middle"; c.fillText(trunc(c, lab, 70), 0, 0); c.restore(); }
        else if (n <= Math.floor(W / 28) || i % Math.ceil(n / (W / 40)) === 0) { c.textAlign = "center"; c.textBaseline = "top"; c.fillText(lab, base + groupW / 2, H - P.b + 6); }
      }
      if (this.hoverR) { c.strokeStyle = t.text; c.lineWidth = 1.5; const r = this.hoverR; c.strokeRect(r.rx - 1, r.ry - 1, r.rw + 2, r.rh + 2); }
    }
    bind() {
      this.cv.addEventListener("mousemove", (e) => {
        const b = this.cv.getBoundingClientRect(), px = e.clientX - b.left, py = e.clientY - b.top;
        const r = (this.rects || []).find((q) => px >= q.rx - 3 && px <= q.rx + q.rw + 3 && py >= q.ry - 3 && py <= q.ry + q.rh + 3);
        if (r !== this.hoverR) { this.hoverR = r; this.draw(); }
        this.cv.style.cursor = r && this.opt.onClick ? "pointer" : "default";
        if (r) {
          const o = this.opt; let html = `<b>${esc(o.labels[r.i])}</b>`;
          o.series.forEach((s) => { if (s.data[r.i] != null && !this.hidden.has(s.name)) html += `<div class="r"><i class="sw area" style="--c:${typeof s.color === "function" ? s.color(r.i, s.data[r.i]) : s.color}"></i>${esc(s.name)}<span>${(o.fmt || fmtNum)(s.data[r.i])}</span></div>`; });
          if (o.extraTip) html += o.extraTip(r.i) || "";
          this.showTip(px, py, html);
        } else this.hideTip();
      });
      this.cv.addEventListener("mouseleave", () => { this.hoverR = null; this.hideTip(); this.draw(); });
      this.cv.addEventListener("click", () => { if (this.hoverR && this.opt.onClick) this.opt.onClick(this.hoverR.i); });
    }
  }
  function trunc(c, s, w) { s = String(s); if (c.measureText(s).width <= w) return s; while (s.length > 2 && c.measureText(s + "…").width > w) s = s.slice(0, -1); return s + "…"; }
  function roundRect(c, x, y, w, h, r, side) {
    r = Math.max(0, r); c.beginPath();
    if (side === "r") { c.moveTo(x, y); c.lineTo(x + w - r, y); c.quadraticCurveTo(x + w, y, x + w, y + r); c.lineTo(x + w, y + h - r); c.quadraticCurveTo(x + w, y + h, x + w - r, y + h); c.lineTo(x, y + h); }
    else { c.moveTo(x, y + h); c.lineTo(x, y + r); c.quadraticCurveTo(x, y, x + r, y); c.lineTo(x + w - r, y); c.quadraticCurveTo(x + w, y, x + w, y + r); c.lineTo(x + w, y + h); }
    c.closePath();
  }

  /* ------------------------------------------------------------------ heatmap */
  class Heat extends Base {
    constructor(host, opt) { opt.legend = false; super(host, opt); this.bind(); this.draw(); }
    update(opt) { Object.assign(this.opt, opt); this.draw(); }
    draw() {
      const [W, H] = this.size(); const c = this.ctx, t = this.theme(), o = this.opt;
      c.clearRect(0, 0, W, H);
      const P = { l: 34, r: 8, t: 6, b: 34 }; const R = o.z.length, C = o.z[0] ? o.z[0].length : 0;
      let lo = Infinity, hi = -Infinity; o.z.forEach((r) => r.forEach((v) => { if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } }));
      if (o.min != null) lo = o.min; if (o.max != null) hi = o.max;
      const cw = (W - P.l - P.r) / C, ch = (H - P.t - P.b) / R; const ramp = o.ramp || RAMP;
      this.geo = { P, cw, ch, R, C };
      c.font = "11px " + css("--font");
      for (let i = 0; i < R; i++) for (let j = 0; j < C; j++) {
        const v = o.z[i][j]; const x = P.l + j * cw, y = P.t + i * ch;
        c.fillStyle = v == null ? t.grid : ramp[Math.min(ramp.length - 1, Math.floor(((v - lo) / (hi - lo || 1)) * ramp.length))];
        roundRect(c, x + 1, y + 1, cw - 2, ch - 2, 3, "t"); c.fill();
        if (this.hc && this.hc[0] === i && this.hc[1] === j) { c.strokeStyle = t.text; c.lineWidth = 2; c.strokeRect(x + 1, y + 1, cw - 2, ch - 2); }
      }
      c.fillStyle = t.muted; c.textAlign = "right"; c.textBaseline = "middle";
      (o.yLabels || []).forEach((l, i) => c.fillText(l, P.l - 6, P.t + i * ch + ch / 2));
      c.textAlign = "center"; c.textBaseline = "top";
      (o.xLabels || []).forEach((l, j) => { if (C <= 12 || j % 3 === 0) c.fillText(l, P.l + j * cw + cw / 2, H - P.b + 4); });
      // scale legend
      const lw = Math.min(180, W / 3); const lx = W - P.r - lw, ly = H - 12;
      ramp.forEach((col, k) => { c.fillStyle = col; c.fillRect(lx + (k * lw) / ramp.length, ly, lw / ramp.length + 0.5, 6); });
      const hiTxt = (o.fmt || fmtNum)(hi) + (o.unit ? " " + o.unit : "");
      c.fillStyle = t.muted; c.textBaseline = "middle"; c.textAlign = "right";
      c.fillText(hiTxt, lx - 6, ly + 3);
      c.fillText((o.fmt || fmtNum)(lo) + " →", lx - 12 - c.measureText(hiTxt).width, ly + 3);
    }
    bind() {
      this.cv.addEventListener("mousemove", (e) => {
        const b = this.cv.getBoundingClientRect(), px = e.clientX - b.left, py = e.clientY - b.top; const g = this.geo; if (!g) return;
        const j = Math.floor((px - g.P.l) / g.cw), i = Math.floor((py - g.P.t) / g.ch);
        if (i < 0 || j < 0 || i >= g.R || j >= g.C) { this.hc = null; this.hideTip(); this.draw(); return; }
        this.hc = [i, j]; this.draw(); const v = this.opt.z[i][j];
        this.showTip(px, py, `<b>${esc((this.opt.yLabels || [])[i] || i)} · ${esc((this.opt.xLabelsFull || this.opt.xLabels || [])[j] || j)}</b><div class="r">${esc(this.opt.valueName || "ค่า")}<span>${v == null ? "–" : (this.opt.fmt || fmtNum)(v)} ${esc(this.opt.unit || "")}</span></div>`);
      });
      this.cv.addEventListener("mouseleave", () => { this.hc = null; this.hideTip(); this.draw(); });
    }
  }
  const RAMP = ["#cde2fb", "#b7d3f6", "#9ec5f4", "#86b6ef", "#6da7ec", "#5598e7", "#3987e5", "#2a78d6", "#256abf", "#1c5cab", "#184f95", "#104281", "#0d366b"];

  window.SEC = { Line, Bar, Heat, fmtTime, fmtFull, fmtNum, esc, TH, MON };
})();
