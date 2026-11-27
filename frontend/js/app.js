/* Smart Estate AI - frontend (vanilla JS SPA, no build step, no CDN). Every dynamic string is escaped (XSS-safe). */
(function () {
  "use strict";
  const { esc, fmtFull, fmtNum } = window.SEC;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const C = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const S = { user: null, meta: null, now: null, charts: [], playing: null, houses: [] };
  const TYPE_IC = { stuck_on: "❄", spike: "⚡", baseload: "↗", night: "☾", dropout: "⛨", flat: "▬", cold_degradation: "🧊" };
  const TYPE_SHORT = { stuck_on: "โหลดค้าง/แอร์ไม่ตัด", spike: "โหลดกระชาก", baseload: "โหลดพื้นฐานสูงขึ้น", night: "ใช้ไฟกลางดึก",
    dropout: "สงสัยมิเตอร์ถูกดัดแปลง", flat: "มิเตอร์ค้าง", cold_degradation: "ตู้เย็นทำงานหนัก" };
  const SEV_TH = { critical: "วิกฤต", warning: "ควรตรวจสอบ", info: "ข้อมูล" };
  const ST_TH = { open: "รอดำเนินการ", in_progress: "กำลังดำเนินการ", resolved: "แก้ไขแล้ว", false_alarm: "แจ้งเตือนผิด", archived: "ย้อนหลัง" };
  const STATUS_TH = { normal: "ปกติ", watch: "ควรตรวจสอบ", alert: "ผิดปกติ", offline: "ออฟไลน์" };
  const CAT_COLOR = { cold: "--s1", heat: "--s2", cycle: "--s3", standby: "--s7", general: "--s4", unused: "--offline" };
  const DAY = 86400;
  const sevVar = (s) => ({ critical: "--crit", warning: "--warn", info: "--s1" }[s] || "--s1");

  /* ------------------------------------------------------------ api */
  function csrf() { const m = document.cookie.match(/(?:^|; )se_csrf=([^;]+)/); return m ? decodeURIComponent(m[1]) : ""; }
  async function api(path, opt = {}) {
    const init = { method: opt.method || "GET", credentials: "same-origin", headers: {} };
    if (opt.body !== undefined) { init.body = JSON.stringify(opt.body); init.headers["Content-Type"] = "application/json"; }
    if (init.method !== "GET") init.headers["X-CSRF-Token"] = csrf();
    const r = await fetch(path, init);
    let data = null; try { data = await r.json(); } catch (e) { data = null; }
    if (r.status === 401 && !path.includes("/auth/login")) { showLogin(); throw new Error("unauth"); }
    if (!r.ok) throw new Error((data && data.error) || `HTTP ${r.status}`);
    return data;
  }
  function toast(msg) { const t = $("#toast"); t.textContent = msg; t.hidden = false; clearTimeout(toast.t); toast.t = setTimeout(() => (t.hidden = true), 2600); }
  function qs(o) { return Object.entries(o).filter(([, v]) => v !== undefined && v !== null && v !== "").map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&"); }
  const d0 = (t) => new Date(t * 1000);
  const dateTH = (t) => { const d = d0(t); return `${d.getUTCDate()} ${SEC.MON[d.getUTCMonth()]} ${d.getUTCFullYear() + 543 - 2500}`; };
  const n0 = (v) => (v == null ? "–" : Number(v).toLocaleString("th-TH", { maximumFractionDigits: 0 }));
  const n1 = (v) => (v == null ? "–" : Number(v).toLocaleString("th-TH", { maximumFractionDigits: 1 }));
  const n2 = (v) => (v == null ? "–" : Number(v).toLocaleString("th-TH", { maximumFractionDigits: 2, minimumFractionDigits: 2 }));
  const pct = (v) => (v == null ? "–" : (v * 100).toFixed(0) + "%");

  /* ------------------------------------------------------------ auth */
  function showLogin() { $("#shell").hidden = true; $("#login").hidden = false; stopPlay(); }
  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault(); const f = new FormData(e.target); $("#loginErr").textContent = "";
    try { await api("/api/auth/login", { method: "POST", body: { username: f.get("username"), password: f.get("password") } }); e.target.reset(); await boot(); }
    catch (err) { $("#loginErr").textContent = err.message; }
  });
  $$(".demo button").forEach((b) => b.addEventListener("click", () => { const [u, p] = b.dataset.demo.split("|"); $("#loginForm [name=username]").value = u; $("#loginForm [name=password]").value = p; }));
  $("#logout").addEventListener("click", async () => { try { await api("/api/auth/logout", { method: "POST" }); } catch (e) { /* ignore */ } showLogin(); });
  $("#themeBtn").addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    document.documentElement.dataset.theme = cur === "dark" ? "light" : "dark";
    try { localStorage.setItem("se-theme", document.documentElement.dataset.theme); } catch (e) { /* storage blocked */ }
    route();
  });
  try { const t = localStorage.getItem("se-theme"); if (t) document.documentElement.dataset.theme = t; } catch (e) { /* ignore */ }
  $("#menuBtn").addEventListener("click", () => $(".side").classList.toggle("open"));

  async function boot() {
    try { S.meta = await api("/api/meta"); } catch (e) { if (e.message !== "unauth") showLogin(); return; }
    S.user = S.meta.user; S.now = S.meta.default_ts;
    S.houses = await api("/api/houses");
    $("#login").hidden = true; $("#shell").hidden = false;
    $("#who").innerHTML = `${esc(S.user.username)} · <b>${esc({ admin: "นิติบุคคล", technician: "ช่างเทคนิค", resident: "ลูกบ้าน" }[S.user.role])}</b>`;
    const clock = $("#clock"); clock.min = S.meta.min_ts; clock.max = S.meta.max_ts; clock.value = S.now;
    $("#clockBox").hidden = S.user.role === "resident";
    setClockTxt(); buildNav();
    // land on a page this role may open (e.g. a resident logging in after an admin must not stay on #/estate)
    const home = S.user.role === "resident" ? `#/house/${S.user.house_id}` : "#/estate";
    const page = (location.hash.split("/")[1] || "");
    const allowed = S.user.role === "resident" ? (location.hash === home || page === "alerts") : !!page;
    if (!allowed && location.hash !== home) location.hash = home;
    else route();
  }
  function setClockTxt() { $("#clockTxt").textContent = fmtFull(S.now); }
  $("#clock").addEventListener("input", (e) => { S.now = +e.target.value; setClockTxt(); });
  $("#clock").addEventListener("change", () => route());
  $("#playBtn").addEventListener("click", () => (S.playing ? stopPlay() : startPlay()));
  function startPlay() {
    if (!location.hash.startsWith("#/estate")) location.hash = "#/estate";
    $("#playBtn").textContent = "❚❚";
    S.playing = setInterval(() => { S.now = Math.min(S.now + 3600, S.meta.max_ts); $("#clock").value = S.now; setClockTxt(); if (S.onTick) S.onTick(); if (S.now >= S.meta.max_ts) stopPlay(); }, 900);
  }
  function stopPlay() { clearInterval(S.playing); S.playing = null; $("#playBtn").textContent = "▶"; }

  function buildNav() {
    const r = S.user.role; const items = [];
    if (r !== "resident") {
      items.push(["sec", "ปฏิบัติการ"], ["#/estate", "▦", "ภาพรวมหมู่บ้าน"], ["#/house/" + S.houses[0].house_id, "⌂", "บ้านรายหลัง"], ["#/alerts", "!", "ศูนย์แจ้งเตือน", "alerts"]);
    } else {
      items.push(["sec", "บ้านของฉัน"], ["#/house/" + S.user.house_id, "⌂", "บ้านของฉัน"], ["#/alerts", "!", "การแจ้งเตือน", "alerts"]);
    }
    items.push(["#/whatif", "⚗", "จำลอง What-if"], ["sec", "หลักฐาน AI"], ["#/models", "◎", "AI Model Lab"]);
    if (r !== "resident") items.push(["#/quality", "✓", "คุณภาพข้อมูล"]);
    items.push(["sec", "ระบบ"], ["#/security", "⛨", r === "admin" ? "ความปลอดภัยไซเบอร์" : "บัญชี & ความปลอดภัย"]);
    $("#nav").innerHTML = items.map((it) => it[0] === "sec" ? `<div class="sec">${esc(it[1])}</div>`
      : `<a href="${it[0]}" data-k="${it[0].split("/")[1]}"><span class="ic">${it[1]}</span>${esc(it[2])}${it[3] ? '<span class="badge" id="navBadge" hidden></span>' : ""}</a>`).join("");
    api("/api/alerts?" + qs({ status: "active", severity: "critical", limit: 1 })).then((d) => { const b = $("#navBadge"); if (b && d.total) { b.textContent = d.total; b.hidden = false; } }).catch(() => {});
  }

  /* ------------------------------------------------------------ router */
  window.addEventListener("hashchange", route);
  function clearCharts() { S.charts.forEach((c) => c.destroy && c.destroy()); S.charts = []; S.onTick = null; }
  function chart(kind, host, opt) { const c = new SEC[kind](host, opt); S.charts.push(c); return c; }
  async function route() {
    if (!S.user) return;
    clearCharts(); $(".side").classList.remove("open");
    const [, page, arg] = location.hash.split("/");
    $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.k === page));
    const v = $("#view"); v.innerHTML = '<div class="loading">กำลังโหลด…</div>';
    const pages = { estate: pageEstate, house: pageHouse, alerts: pageAlerts, models: pageModels, whatif: pageWhatif, quality: pageQuality, security: pageSecurity };
    try { await (pages[page] || pageEstate)(v, arg); }
    catch (e) { if (e.message !== "unauth") v.innerHTML = `<div class="card empty">⚠ ${esc(e.message)}</div>`; }
  }
  const setTitle = (t) => ($("#title").textContent = t);

  /* ============================================================ ESTATE */
  async function pageEstate(v) {
    setTitle("ภาพรวมหมู่บ้าน · Owner Dashboard");
    v.innerHTML = `
      <div class="grid g4" id="kpis"></div>
      <div class="grid g-2-1">
        <div class="card"><div class="card-h"><div><h2>ผังหมู่บ้าน (Grid Status)</h2><p class="sub">สถานะรายหลัง ณ เวลาจำลอง · คลิกบ้านเพื่อดูรายละเอียด · กด ▶ ด้านบนเพื่อเล่นย้อนหลังแบบเรียลไทม์</p></div>
          <div class="legend-row"><span style="--c:var(--good)">ปกติ</span><span style="--c:var(--warn)">ควรตรวจสอบ</span><span style="--c:var(--crit)">ผิดปกติ</span><span style="--c:var(--offline)">ออฟไลน์/ข้อมูลขาด</span></div></div>
          <div class="estate" id="map"></div></div>
        <div class="card"><h2>หม้อแปลงร่วมของโครงการ</h2><p class="sub">โหลดรวมทุกหลังเทียบพิกัด ${esc(S.meta.transformer_kva)} kVA (PF 0.9)</p><div id="gauge"></div>
          <hr style="border:0;border-top:1px solid var(--line);margin:14px 0">
          <h2>คิวงานตามลำดับความสำคัญ</h2><p class="sub">AI จัดลำดับจาก ความรุนแรง × ความมั่นใจ × พลังงานที่สูญเสีย</p><div id="queue"></div></div>
      </div>
      <div class="card"><div class="card-h"><div><h2>โหลดรวมของหมู่บ้าน: จริง vs ที่ AI คาดการณ์</h2><p class="sub">ลากเมาส์บนกราฟเพื่อซูม · ดับเบิลคลิกเพื่อรีเซ็ต · คลิกที่ชื่อในคำอธิบายเพื่อซ่อน/แสดง</p></div>
        <div class="seg" id="rangeSeg"><button data-d="3">3 วัน</button><button data-d="14" class="on">14 วัน</button><button data-d="60">60 วัน</button><button data-d="400">ทั้งหมด</button></div></div>
        <div id="estChart"></div></div>
      <div class="grid g2">
        <div class="card"><h2>ช่วงเวลาพีคของหมู่บ้าน</h2><p class="sub">ค่าเฉลี่ยโหลดรวม (kW) ตามวัน × ชั่วโมง ย้อนหลัง 8 สัปดาห์ — ใช้วางแผนลดพีค/อัตรา TOU</p><div id="estHeat"></div></div>
        <div class="card"><h2>ประเภทเหตุผิดปกติที่ยังเปิดอยู่</h2><p class="sub">คลิกแท่งเพื่อกรองในศูนย์แจ้งเตือน</p><div id="typeBar"></div></div>
      </div>`;
    let days = 14;
    const [snap, sum] = await Promise.all([api("/api/estate/snapshot?" + qs({ ts: S.now })), api("/api/estate/summary?" + qs({ ts: S.now }))]);
    renderKpis(sum, snap); renderMap(snap); renderGauge(snap); renderQueue(sum);
    const loadSeries = async () => {
      const s = await api("/api/estate/series?" + qs({ start: S.now - days * DAY, end: S.now + (days <= 3 ? DAY : 0) }));
      const opt = { x: s.ts, height: 300, yLabel: "kW", fmt: (x) => x.toFixed(2) + " kW",
        series: [{ name: s.res === "hour" ? "โหลดรวมจริง" : "พีครายวันจริง", data: s.kw, color: C("--s1"), area: true },
                 { name: "AI คาดการณ์ (P50)", data: s.p50, color: C("--text-muted"), dash: true, width: 1.6 }],
        bands: [{ name: "ช่วงสูงที่คาดได้ (P50–P90)", lo: s.p50, hi: s.p90, color: C("--band") }],
        hlines: [{ y: s.capacity_kw, label: `พิกัดหม้อแปลง ${s.capacity_kw} kW`, color: C("--crit") }],
        vspans: [{ x0: S.now, x1: S.now + 3600, color: C("--s2") }] };
      if (S.estChart) S.estChart.update(opt); else S.estChart = chart("Line", "#estChart", opt);
    };
    S.estChart = null; await loadSeries();
    $$("#rangeSeg button").forEach((b) => b.onclick = () => { $$("#rangeSeg button").forEach((x) => x.classList.toggle("on", x === b)); days = +b.dataset.d; loadSeries(); });
    const hm = await api("/api/estate/heatmap?" + qs({ start: S.now - 56 * DAY, end: S.now }));
    chart("Heat", "#estHeat", { z: hm.z, height: 250, yLabels: SEC.TH.map((d, i) => SEC.TH[(i + 1) % 7]), xLabels: [...Array(24).keys()].map((h) => String(h).padStart(2, "0")), xLabelsFull: [...Array(24).keys()].map((h) => `${String(h).padStart(2, "0")}:00`), unit: "kW", valueName: "โหลดเฉลี่ย", fmt: (x) => x.toFixed(1) });
    // heatmap rows are Mon..Sun (pandas dayofweek 0=Mon)
    const types = Object.entries(sum.open_by_type).sort((a, b) => b[1] - a[1]);
    chart("Bar", "#typeBar", { labels: types.map(([t]) => TYPE_SHORT[t] || t), horizontal: true, height: 250, labelWidth: 150, valueLabels: true, fmt: (x) => x.toFixed(0),
      series: [{ name: "จำนวนเหตุการณ์", data: types.map(([, n]) => n), color: C("--s1") }], onClick: (i) => (location.hash = `#/alerts/${types[i][0]}`) });
    S.onTick = async () => {
      const snap2 = await api("/api/estate/snapshot?" + qs({ ts: S.now })); renderMap(snap2); renderGauge(snap2); renderKpis(sum, snap2);
      if (S.estChart) { S.estChart.opt.vspans = [{ x0: S.now, x1: S.now + 3600, color: C("--s2") }]; if (S.now > S.estChart.x[S.estChart.x.length - 1]) await loadSeries(); else S.estChart.draw(); }
    };
  }
  function renderKpis(sum, snap) {
    const sev = sum.open_by_severity; const e = snap.estate;
    $("#kpis").innerHTML = `
      <div class="card kpi"><span class="l">เหตุผิดปกติที่ต้องจัดการ</span><span class="v" style="color:var(--crit)">${n0(sev.critical || 0)}<small>วิกฤต</small> <span style="color:var(--text)">${n0(sev.warning || 0)}</span><small>ควรตรวจ</small></span><span class="d">+ ${n0(sev.info || 0)} รายการระดับข้อมูล</span></div>
      <div class="card kpi"><span class="l">โหลดรวมตอนนี้</span><span class="v">${n1(e.kw)}<small>kW</small></span><span class="d">AI คาด ${n1(e.p50)} kW · ออนไลน์ ${e.online}/${snap.houses.length} หลัง</span></div>
      <div class="card kpi"><span class="l">พลังงานสูญเสียจากเหตุที่ยังเปิดอยู่</span><span class="v">${n0(sum.open_excess_kwh)}<small>kWh</small></span><span class="d">≈ ${n0(sum.open_excess_thb)} บาท · ${n0(sum.open_excess_co2_kg)} kgCO₂e</span></div>
      <div class="card kpi"><span class="l">หมู่บ้าน 30 วันล่าสุด</span><span class="v">${n0(sum.estate_kwh_30d)}<small>kWh</small></span><span class="d">≈ ${n0(sum.estate_thb_30d)} บาท · พีค ${n1(sum.estate_peak_30d_kw)} kW</span></div>`;
  }
  function renderMap(snap) {
    let html = "", zone = "";
    snap.houses.forEach((h) => {
      if (h.zone !== zone) { zone = h.zone; html += `<div class="zone-lbl">โซน ${esc(zone)}</div>`; }
      const ratio = h.kw != null && h.p90 ? Math.min(h.kw / Math.max(h.p90, 0.1), 1.5) / 1.5 : 0;
      html += `<button type="button" class="house ${h.status}" data-h="${h.house_id}" title="${esc(STATUS_TH[h.status])}">
        <div class="code"><span>${esc(h.code)}</span><span class="meta">#${h.house_id}</span></div>
        <div class="kw">${h.kw == null ? "–" : h.kw.toFixed(2)}<small> kW</small></div>
        <div class="meta">วันนี้ ${h.today_kwh == null ? "–" : h.today_kwh.toFixed(1)} kWh</div>
        <div class="stat">${esc(STATUS_TH[h.status])}${h.events_24h ? ` · ${h.events_24h} เหตุ` : ""}</div>
        <div class="bar-mini"><i style="width:${(ratio * 100).toFixed(0)}%"></i></div></button>`;
    });
    $("#map").innerHTML = html;
    $$("#map .house").forEach((b) => (b.onclick = () => (location.hash = `#/house/${b.dataset.h}`)));
  }
  function renderGauge(snap) {
    const e = snap.estate; const p = e.load_pct || 0; const p90 = e.p90 ? (e.p90 / e.capacity_kw) * 100 : null;
    $("#gauge").innerHTML = `<div class="gauge"><div class="kpi"><span class="v">${p.toFixed(0)}<small>% ของพิกัด</small></span></div>
      <div class="track"><div class="fill" style="width:${Math.min(p, 100)}%;background:${p > 90 ? "var(--crit)" : p > 70 ? "var(--warn)" : "var(--s1)"}"></div>${p90 ? `<div class="p90" style="left:${Math.min(p90, 100)}%" title="P90 ที่ AI คาด"></div>` : ""}</div>
      <div class="row"><span>${n1(e.kw)} / ${e.capacity_kw} kW</span><span>เส้นตั้ง = P90 คาดการณ์ ${n1(e.p90)} kW</span></div></div>`;
  }
  function renderQueue(sum) {
    $("#queue").innerHTML = sum.top.length ? sum.top.map((a) => alertRow(a)).join("") : '<div class="empty">ไม่มีงานค้าง 🎉</div>';
    $$("#queue .alert-row").forEach((r) => (r.onclick = () => openAlert(+r.dataset.id)));
  }
  function alertRow(a) {
    return `<div class="alert-row" data-id="${a.id}" style="--c:var(${sevVar(a.severity)})"><div class="ic">${TYPE_IC[a.type] || "!"}</div>
      <div><div class="t">${esc(a.code)} · ${esc(TYPE_SHORT[a.type] || a.type)}</div><div class="m">${esc(fmtFull(a.ts_start))} · ความมั่นใจ ${pct(a.score)}${a.excess_kwh > 0 ? ` · เกิน ${n1(a.excess_kwh)} kWh` : ""}</div></div>
      <span class="pill sev-${esc(a.severity)}">${esc(SEV_TH[a.severity])}</span></div>`;
  }

  /* ============================================================ HOUSE */
  async function pageHouse(v, arg) {
    let h = +arg; if (S.user.role === "resident") h = S.user.house_id;
    const info = S.houses.find((x) => x.house_id === h) || S.houses[0]; h = info.house_id;
    setTitle(S.user.role === "resident" ? `บ้านของฉัน · ${info.code}` : `บ้าน ${info.code}`);
    const end = Math.min(S.now, info.end_ts);
    v.innerHTML = `
      <div class="card"><div class="card-h"><div><h2>${esc(info.code)} <span class="sub">(REFIT House ${h})</span></h2>
        <p class="sub">ข้อมูล ${dateTH(info.start_ts)} – ${dateTH(info.end_ts)} · ความครบถ้วน ${pct(info.coverage)} · ช่วงทดสอบโมเดลเริ่ม ${dateTH(info.split_test_ts)}</p></div>
        ${S.user.role !== "resident" ? `<select id="hsel" aria-label="เลือกบ้าน">${S.houses.map((x) => `<option value="${x.house_id}" ${x.house_id === h ? "selected" : ""}>${esc(x.code)} (House ${x.house_id})</option>`).join("")}</select>` : ""}
        <div class="seg" id="tabs"><button data-t="use" class="on">การใช้ไฟ & ความผิดปกติ</button><button data-t="nilm">เครื่องใช้ไฟฟ้า (NILM)</button><button data-t="beh">พฤติกรรม & คำแนะนำ</button></div></div></div>
      <div id="tab"></div>`;
    if ($("#hsel")) $("#hsel").onchange = (e) => (location.hash = `#/house/${e.target.value}`);
    const tabs = { use: () => tabUse(h, end, info), nilm: () => tabNilm(h, end, info), beh: () => tabBeh(h) };
    $$("#tabs button").forEach((b) => (b.onclick = () => { $$("#tabs button").forEach((x) => x.classList.toggle("on", x === b)); clearCharts(); tabs[b.dataset.t](); }));
    await tabs.use();
  }

  async function tabUse(h, end, info) {
    const t = $("#tab");
    t.innerHTML = `<div class="card"><div class="card-h"><div><h2>การใช้ไฟ: จริง vs สิ่งที่ AI คาดว่า "ปกติ"</h2><p class="sub">แถบฟ้า = ช่วงปกติ 80% (P10–P90) จากโมเดลพยากรณ์ · จุดแดง = AI ตรวจพบผิดปกติ (คลิกดูรายละเอียด) · ลากเพื่อซูม</p></div>
        <div class="seg" id="rng"><button data-d="2">2 วัน (10 นาที)</button><button data-d="14" class="on">14 วัน</button><button data-d="60">60 วัน</button><button data-d="700">ทั้งหมด</button></div></div><div id="useChart"></div></div>
      <div class="grid g-2-1">
        <div class="card"><div class="card-h"><div><h2>สแกนด้วย AI สด (Live inference)</h2><p class="sub">Input → Inference → Explanation: รันโมเดล Hybrid กับข้อมูล 7 วันล่าสุดตอนนี้เลย</p></div><button class="btn primary sm" id="scan">▶ สแกน 7 วันล่าสุด</button></div><div id="scanOut" class="sub">กดปุ่มเพื่อรันโมเดล (ตรวจ SHA-256 ของไฟล์โมเดลก่อนโหลด)</div></div>
        <div class="card"><h2>การแจ้งเตือนของบ้านนี้</h2><p class="sub">เรียงตามความสำคัญ</p><div id="hAlerts"></div></div></div>`;
    let days = 14; let alertsCache = null;
    const load = async () => {
      const s = await api(`/api/houses/${h}/series?` + qs({ start: end - days * DAY, end }));
      if (!alertsCache) alertsCache = (await api("/api/alerts?" + qs({ house: h, status: "all", limit: 500 }))).items;
      const markers = [];
      s.ts.forEach((ts, i) => {
        if (s.is_anom[i] && s.kw[i] != null) {
          const al = alertsCache.find((a) => ts >= a.ts_start && ts <= a.ts_end && a.detector === "hybrid");
          markers.push({ x: ts, y: s.kw[i], color: C("--crit"), group: "AI ตรวจพบผิดปกติ", tip: `<b>${esc(fmtFull(ts))}</b><div class="r">ใช้จริง<span>${n2(s.kw[i])} kW</span></div><div class="r">AI คาด<span>${n2(s.p50[i])} kW</span></div><div class="r">ความน่าจะผิดปกติ<span>${pct(s.score[i])}</span></div>${al ? `<div class="r">${esc(TYPE_SHORT[al.type])}<span>คลิกดู</span></div>` : ""}`,
            onClick: () => al && openAlert(al.id) });
        }
      });
      const fine = s.fine && days <= 2;
      const opt = {
        x: fine ? s.fine.ts : s.ts, height: 320, yLabel: "kW", fmt: (x) => x.toFixed(2) + " kW",
        series: fine ? [{ name: "การใช้ไฟจริง (ทุก 10 นาที)", data: s.fine.kw, color: C("--s1"), width: 1.5 }]
          : [{ name: s.res === "day" ? "เฉลี่ยรายวัน" : "การใช้ไฟจริง", data: s.kw, color: C("--s1") }, { name: "AI คาดการณ์ (P50)", data: s.p50, color: C("--text-muted"), dash: true, width: 1.5 }],
        bands: fine ? [] : [{ name: "ช่วงปกติ P10–P90", lo: s.p10, hi: s.p90, color: C("--band") }],
        markers: fine ? [] : markers, markerLegend: fine ? [] : [{ name: "AI ตรวจพบผิดปกติ", color: C("--crit") }],
        vspans: s.quality.map((q, i) => (q !== "ok" && !fine ? { x0: s.ts[i], x1: s.ts[i] + (s.res === "day" ? DAY : 3600), color: "rgba(137,135,129,.18)" } : null)).filter(Boolean),
        extraTip: (i) => (!fine && s.quality[i] !== "ok" ? `<div class="r" style="color:var(--crit)">คุณภาพข้อมูล: ${esc(s.quality[i])}</div>` : !fine && s.score[i] != null ? `<div class="r">คะแนนผิดปกติ<span>${pct(s.score[i])}</span></div>` : ""),
      };
      if (S.useChart && S.charts.includes(S.useChart)) S.useChart.update(opt); else S.useChart = chart("Line", "#useChart", opt);
      const act = alertsCache.filter((a) => a.status === "open" || a.status === "in_progress").slice(0, 8);
      $("#hAlerts").innerHTML = act.length ? act.map((a) => alertRow(a)).join("") : '<div class="empty">ไม่มีการแจ้งเตือนค้าง</div>';
      $$("#hAlerts .alert-row").forEach((r) => (r.onclick = () => openAlert(+r.dataset.id)));
    };
    S.useChart = null; await load();
    $$("#rng button").forEach((b) => (b.onclick = () => { $$("#rng button").forEach((x) => x.classList.toggle("on", x === b)); days = +b.dataset.d; load(); }));
    $("#scan").onclick = async () => {
      const b = $("#scan"); b.disabled = true; b.textContent = "กำลังรันโมเดล…";
      try {
        const r = await api(`/api/houses/${h}/rescan`, { method: "POST", body: { end } });
        $("#scanOut").innerHTML = `<div class="note">รันเสร็จใน <b>${r.latency_ms} ms</b> · ตรวจ ${r.ts.length} ชั่วโมง · พบชั่วโมงที่เกินเกณฑ์ (${pct(r.threshold)}) <b>${r.prob.filter((p) => p != null && p >= r.threshold).length}</b> ชั่วโมง</div><div id="scanChart" style="margin-top:8px"></div>
          ${r.top.length ? `<h3 style="margin-top:10px">ทำไม AI ถึงคิดว่าผิดปกติ? (Top ${r.top.length})</h3><div class="tbl-wrap"><table><tr><th>เวลา</th><th class="num">จริง</th><th class="num">คาด</th><th class="num">ความน่าจะเป็น</th><th>ปัจจัยหลัก</th></tr>${r.top.map((x) => `<tr><td>${esc(fmtFull(x.ts))}</td><td class="num">${n2(x.kw)}</td><td class="num">${n2(x.expected)}</td><td class="num">${pct(x.prob)}</td><td>${Object.entries(x.why).map(([k, v2]) => `${esc(k)} <b>${v2}</b>`).join(" · ")}</td></tr>`).join("")}</table></div>` : '<p class="sub">ไม่พบชั่วโมงที่ผิดปกติใน 7 วันนี้</p>'}`;
        chart("Line", "#scanChart", { x: r.ts, height: 170, yRange: [0, 1], yLabel: "P(ผิดปกติ)", fmt: (x) => pct(x),
          series: [{ name: "ความน่าจะเป็นผิดปกติ", data: r.prob, color: C("--s2"), area: true }], hlines: [{ y: r.threshold, label: "เกณฑ์ตัดสิน (จาก validation)", color: C("--crit") }] });
      } catch (e) { $("#scanOut").innerHTML = `<div class="note">⚠ ${esc(e.message)}</div>`; }
      b.disabled = false; b.textContent = "▶ สแกน 7 วันล่าสุด";
    };
  }

  async function tabNilm(h, end) {
    const t = $("#tab");
    t.innerHTML = `<div class="card"><div class="card-h"><div><h2>AI แยกพลังงานรายเครื่องใช้ไฟฟ้า จากมิเตอร์ตัวเดียว (NILM)</h2>
        <p class="sub">สลับเพื่อเทียบกับ "มิเตอร์ย่อยจริง" ในชุดข้อมูล (ground truth) — ในการใช้งานจริงบ้านมีแค่มิเตอร์หลัก 1 ตัว</p></div>
        <div class="seg" id="src"><button data-s="estimate" class="on">ประมาณจาก AI</button><button data-s="truth">มิเตอร์ย่อยจริง</button></div>
        <div class="seg" id="nr"><button data-d="2">2 วัน</button><button data-d="30" class="on">30 วัน</button><button data-d="120">120 วัน</button></div></div><div id="nilmChart"></div></div>
      <div class="grid g2"><div class="card"><h2>สัดส่วนพลังงาน: AI vs จริง</h2><p class="sub">kWh ในช่วงที่เลือก</p><div id="shareBar"></div></div>
      <div class="card"><h2>ความแม่นยำรายเครื่อง (ช่วงทดสอบ)</h2><p class="sub">EA = Estimation Accuracy (1 = สมบูรณ์) เทียบ baseline แบบ "สัดส่วนคงที่"</p><div id="nilmTbl" class="tbl-wrap"></div></div></div>`;
    let days = 30, src = "estimate";
    const load = async () => {
      const d = await api(`/api/houses/${h}/nilm?` + qs({ start: end - days * DAY, end }));
      const ap = d.appliances.filter((a) => a.category !== "unused");
      const col = (a, k) => C(["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8", "--text-muted"][k % 9]);
      const block = d[src];
      chart("Line", "#nilmChart", { x: block.ts, height: 320, stacked: true, alwaysLegend: true, yLabel: d.bucket === "day" ? "kWh/วัน" : "kWh/ชม.", fmt: (x) => x.toFixed(2) + " kWh",
        series: ap.map((a, k) => ({ name: a.name, data: block.series[String(a.ch)] || [], color: col(a, k) })) });
      chart("Bar", "#shareBar", { labels: ap.map((a) => a.name), horizontal: true, height: Math.max(200, ap.length * 34), labelWidth: 170, fmt: (x) => x.toFixed(1),
        series: [{ name: "AI ประมาณ", data: ap.map((a) => d.total_est_kwh[String(a.ch)]), color: C("--s1") }, { name: "มิเตอร์ย่อยจริง", data: ap.map((a) => d.total_true_kwh[String(a.ch)]), color: C("--s2") }] });
      const m = d.metrics;
      $("#nilmTbl").innerHTML = `<table><tr><th>เครื่องใช้ (ระบุจาก signature)</th><th class="num">EA ของเรา</th><th class="num">EA baseline</th><th class="num">F1 เปิด/ปิด</th><th class="num">MAE (W)</th></tr>
        ${Object.entries(m).map(([, r]) => `<tr><td>${esc(r.name)}<div class="sub" style="margin:0">${esc(r.category)}</div></td><td class="num"><b>${r.ours.EA ?? "n/a"}</b></td><td class="num">${r.baseline.EA ?? "n/a"}</td><td class="num">${r.ours.F1_onoff ?? "n/a"}</td><td class="num">${r.ours.MAE_W}</td></tr>`).join("")}</table>
        <p class="sub" style="margin-top:8px">n/a = เครื่องแทบไม่ถูกใช้ในช่วงทดสอบ (EA ไม่นิยาม) · ชื่อเครื่องแก้ได้ที่ data/appliance_names.json</p>`;
    };
    await load();
    $$("#src button").forEach((b) => (b.onclick = () => { $$("#src button").forEach((x) => x.classList.toggle("on", x === b)); src = b.dataset.s; clearCharts(); load(); }));
    $$("#nr button").forEach((b) => (b.onclick = () => { $$("#nr button").forEach((x) => x.classList.toggle("on", x === b)); days = +b.dataset.d; clearCharts(); load(); }));
  }

  async function tabBeh(h) {
    const t = $("#tab");
    const d = await api(`/api/houses/${h}/insights?` + qs({ ts: S.now }));
    const tariff = S.meta.tariff;
    t.innerHTML = `
      <div class="grid g4">
        <div class="card kpi"><span class="l">ประมาณการ 30 วัน</span><span class="v">${n0(d.month.kwh)}<small>kWh</small></span><span class="d">≈ ${n0(d.month.thb)} บาท (อัตราเฉลี่ย ${tariff} บ./หน่วย)</span></div>
        <div class="card kpi"><span class="l">คาร์บอนฟุตพริ้นท์ 30 วัน</span><span class="v">${n0(d.month.co2)}<small>kgCO₂e</small></span><span class="d">EF ${S.meta.ef} kgCO₂e/kWh (ปรับได้)</span></div>
        <div class="card kpi"><span class="l">บุคลิกการใช้ไฟ (AI Persona)</span><span class="v" style="font-size:17px">${esc(d.persona.name || "–")}</span><span class="d">จัดกลุ่มด้วย K-Means จากรูปแบบรายวัน</span></div>
        <div class="card kpi"><span class="l">การเปลี่ยนพฤติกรรม (30 วัน)</span><span class="v">${d.persona.drift_js == null ? "–" : d.persona.drift_js.toFixed(2)}</span><span class="d">${d.persona.drift_js > 0.25 ? "⚠ เปลี่ยนไปจากเดิมชัดเจน" : "คงที่ใกล้เคียงเดิม"} (JS distance)</span></div>
      </div>
      <div class="grid g-2-1">
        <div class="card"><h2>แผนที่ความร้อนการใช้ไฟ</h2><p class="sub">kW เฉลี่ย ตามวัน × ชั่วโมง (8 สัปดาห์ล่าสุด) — หาช่วงที่ควรลด</p><div id="bHeat"></div></div>
        <div class="card"><h2>คำแนะนำเฉพาะบ้านนี้</h2><p class="sub">สร้างจากผลโมเดล + การเทียบกลุ่ม</p><div id="recs"></div></div></div>
      <div class="grid g2">
        <div class="card"><h2>โหลดพื้นฐานกลางคืน (ตี 1–4)</h2><p class="sub">ค่ามัธยฐานรายสัปดาห์ — ถ้าค่อย ๆ สูงขึ้น = อุปกรณ์เสื่อม/Standby เพิ่ม (Silent deterioration)</p><div id="night"></div></div>
        <div class="card"><h2>พลังงานเฉลี่ยต่อวัน (รายสัปดาห์)</h2><p class="sub">kWh/วัน</p><div id="weekly"></div></div></div>
      <div class="grid g2">
        <div class="card"><h2>รูปแบบรายวันของ Persona ทั้งหมด</h2><p class="sub">สัดส่วนพลังงานแต่ละชั่วโมง (centroid ของ K-Means)</p><div id="cent"></div></div>
        <div class="card"><h2>เทียบกับเพื่อนบ้าน (kWh/วัน, 30 วัน)</h2><p class="sub">แท่งเข้ม = บ้านที่มี Persona เดียวกัน (เทียบอย่างยุติธรรม) · ข้อมูลบ้านอื่นแสดงแบบไม่ระบุตัวตน</p><div id="peers"></div></div></div>`;
    const days = ["จ", "อ", "พ", "พฤ", "ศ", "ส", "อา"];
    chart("Heat", "#bHeat", { z: d.heatmap, height: 250, yLabels: days, xLabels: [...Array(24).keys()].map((x) => String(x).padStart(2, "0")), xLabelsFull: [...Array(24).keys()].map((x) => `${String(x).padStart(2, "0")}:00`), unit: "kW", valueName: "เฉลี่ย", fmt: (x) => x.toFixed(2) });
    const ICON = { plug: "🔌", clock: "⏰", users: "👥", leaf: "🍃", shuffle: "🔀" };
    $("#recs").innerHTML = d.recommendations.length ? d.recommendations.map((r) => `<div class="rec"><div class="ic">${ICON[r.icon] || "•"}</div><div><b>${esc(r.title)}</b><span>${esc(r.text)}</span></div></div>`).join("") : '<div class="empty">ไม่มีคำแนะนำเพิ่มเติม</div>';
    chart("Line", "#night", { x: d.weekly.ts, height: 220, yLabel: "kW", fmt: (x) => (x * 1000).toFixed(0) + " W", series: [{ name: "โหลดพื้นฐานกลางคืน", data: d.weekly.night_kw, color: C("--s7"), area: true }] });
    chart("Line", "#weekly", { x: d.weekly.ts, height: 220, yLabel: "kWh/วัน", fmt: (x) => x.toFixed(1) + " kWh", series: [{ name: "kWh/วัน", data: d.weekly.kwh, color: C("--s1") }] });
    const m = await api("/api/models/metrics");
    const cents = m.persona && m.persona.centroids ? Object.entries(m.persona.centroids) : [];
    const cc = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7"];
    chart("Line", "#cent", { x: [...Array(24).keys()], xType: "num", xFmt: (x) => `${String(x).padStart(2, "0")}:00`, height: 220, fmt: (x) => (x * 100).toFixed(1) + "%", yFmt: (x) => (x * 100).toFixed(0) + "%",
      series: cents.map(([n, c], k) => ({ name: (n === d.persona.name ? "★ " : "") + n, data: c, color: C(cc[k]), width: n === d.persona.name ? 3 : 1.5 })) });
    const all = d.peers.all.filter((p) => p.kwh != null).sort((a, b) => a.kwh - b.kwh);
    chart("Bar", "#peers", { labels: all.map((p, i) => (p.house_id === h ? "★ บ้านนี้" : S.user.role === "resident" ? `#${i + 1}` : p.code)), height: 240, rotate: true, fmt: (x) => x.toFixed(1),
      extraTip: (i) => `<div class="r">${all[i].house_id === h ? "บ้านของคุณ" : all[i].persona === d.house.persona ? "Persona เดียวกัน" : "Persona ต่างกัน"}</div>`,
      series: [{ name: "kWh/วัน", data: all.map((p) => p.kwh), color: (i) => (all[i].house_id === h ? C("--s2") : all[i].persona === d.house.persona ? C("--s1") : C("--axis")) }] });
  }

  /* ============================================================ ALERT MODAL (decision -> action) */
  async function openAlert(id) {
    const list = await api("/api/alerts?" + qs({ status: "all", limit: 500, house: undefined }));
    let a = list.items.find((x) => x.id === id);
    if (!a) { const hh = (await api("/api/alerts?" + qs({ status: "all", limit: 500 }))).items; a = hh.find((x) => x.id === id); }
    if (!a) return toast("ไม่พบการแจ้งเตือน");
    const role = S.user.role;
    const allowed = { admin: ["open", "in_progress", "resolved", "false_alarm", "archived"], technician: ["in_progress", "resolved", "false_alarm"], resident: ["in_progress"] }[role];
    $("#modalBody").innerHTML = `
      <div class="card-h"><div><h2>${TYPE_IC[a.type] || "!"} ${esc(TYPE_SHORT[a.type] || a.type)} · ${esc(a.code)}</h2><p class="sub">${esc((S.meta.alert_types || {})[a.type] || "")}</p></div>
        <span class="pill sev-${esc(a.severity)}">${esc(SEV_TH[a.severity])}</span> <span class="pill st-${esc(a.status)}">${esc(ST_TH[a.status])}</span></div>
      <div id="evChart"></div>
      <dl class="kv" style="margin:12px 0"><dt>ช่วงเวลา</dt><dd>${esc(fmtFull(a.ts_start))} → ${esc(fmtFull(a.ts_end + 3600))}</dd>
        <dt>ตรวจพบโดย</dt><dd>${esc({ hybrid: "AI Hybrid (Isolation Forest + Forecast residual + Meta-classifier)", "integrity-rule": "Data-integrity rule", "nilm-health": "NILM appliance-health monitor" }[a.detector] || a.detector)} · ความมั่นใจ ${pct(a.score)}</dd>
        <dt>คำอธิบาย (XAI)</dt><dd>${esc(a.explanation)}</dd>
        <dt>ผลกระทบ</dt><dd>${a.excess_kwh > 0 ? `${n1(a.excess_kwh)} kWh ≈ ${n0(a.excess_kwh * S.meta.tariff)} บาท · ${n1(a.excess_kwh * S.meta.ef)} kgCO₂e` : a.excess_kwh < 0 ? `พลังงานที่มิเตอร์ไม่ได้บันทึก ≈ ${n1(-a.excess_kwh)} kWh` : "ความเสี่ยงด้านความปลอดภัย/คุณภาพข้อมูล"}</dd>
        <dt>สิ่งที่ควรทำ</dt><dd><b>${esc(a.recommendation)}</b></dd>
        ${a.note ? `<dt>บันทึก</dt><dd>${esc(a.note)}</dd>` : ""}${a.assignee ? `<dt>ผู้รับผิดชอบ</dt><dd>${esc(a.assignee)}</dd>` : ""}
        <dt>อัปเดตล่าสุด</dt><dd>${esc(a.updated_by || "-")} · ${esc(a.updated_at || "")}</dd></dl>
      <h3>ตัวอย่างข้อความแจ้งเตือน LINE (LINE Messaging API)</h3>
      <div class="line-msg" style="margin:6px 0 14px">🏠 ${esc(a.code)}: ${esc(TYPE_SHORT[a.type])} — ${esc(a.explanation.split("·")[0])}<br>👉 ${esc(a.recommendation.split("·")[0])}</div>
      <h3>ดำเนินการ</h3>
      <div class="filters" style="margin-top:6px">
        <select id="aSt">${allowed.map((s) => `<option value="${s}" ${s === a.status ? "selected" : ""}>${esc(ST_TH[s])}</option>`).join("")}</select>
        ${role !== "resident" ? `<input class="inp" id="aAs" maxlength="40" placeholder="มอบหมายให้ (เช่น tech)" value="${esc(a.assignee || "")}">` : ""}
      </div>
      <textarea id="aNote" maxlength="500" placeholder="บันทึกผลการตรวจ / หมายเหตุ (สูงสุด 500 ตัวอักษร)" style="margin-top:8px">${esc(a.note || "")}</textarea>
      <div style="display:flex;gap:8px;margin-top:8px"><button class="btn primary" id="aSave">บันทึก</button><button class="btn" id="aHouse">ดูบ้านนี้</button></div>
      <p class="sub" style="margin-top:8px">${role === "resident" ? "ลูกบ้านกด 'กำลังดำเนินการ' เพื่อรับทราบได้ · การปิดงานทำโดยช่าง/นิติบุคคล" : "สถานะ 'แจ้งเตือนผิด' จะถูกใช้เป็น feedback ปรับเกณฑ์โมเดลรอบถัดไป"}</p>`;
    $("#modal").hidden = false;
    const s = await api(`/api/houses/${a.house_id}/series?` + qs({ start: a.ts_start - 2 * DAY, end: a.ts_end + DAY }));
    chart("Line", "#evChart", { x: s.ts, height: 200, yLabel: "kW", fmt: (x) => x.toFixed(2) + " kW",
      series: [{ name: "จริง", data: s.kw, color: C("--s1") }, { name: "AI คาด", data: s.p50, color: C("--text-muted"), dash: true, width: 1.5 }],
      bands: [{ name: "ช่วงปกติ", lo: s.p10, hi: s.p90, color: C("--band") }],
      vspans: [{ x0: a.ts_start, x1: a.ts_end + 3600, color: "rgba(208,59,59,.14)", label: "ช่วงเหตุการณ์" }] });
    $("#aHouse").onclick = () => { closeModal(); location.hash = `#/house/${a.house_id}`; };
    $("#aSave").onclick = async () => {
      try {
        const body = { status: $("#aSt").value, note: $("#aNote").value || null };
        if ($("#aAs")) body.assignee = $("#aAs").value || null;
        await api(`/api/alerts/${a.id}`, { method: "PATCH", body }); toast("บันทึกแล้ว ✓"); closeModal(); route();
      } catch (e) { toast("⚠ " + e.message); }
    };
  }
  function closeModal() { $("#modal").hidden = true; $("#modalBody").innerHTML = ""; }
  $("#modalX").onclick = closeModal;
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  /* ============================================================ ALERTS PAGE */
  async function pageAlerts(v, arg) {
    setTitle("ศูนย์แจ้งเตือน · Decision Support");
    const f = { status: "active", severity: "", type: arg || "", house: "" };
    v.innerHTML = `<div class="grid g3" id="aK"></div>
      <div class="card"><div class="filters">
        <select id="fs"><option value="active">ยังไม่ปิด</option><option value="open">รอดำเนินการ</option><option value="in_progress">กำลังดำเนินการ</option><option value="resolved">แก้ไขแล้ว</option><option value="false_alarm">แจ้งเตือนผิด</option><option value="archived">ย้อนหลัง</option><option value="all">ทั้งหมด</option></select>
        <select id="fv"><option value="">ทุกระดับ</option><option value="critical">วิกฤต</option><option value="warning">ควรตรวจสอบ</option><option value="info">ข้อมูล</option></select>
        <select id="ft"><option value="">ทุกประเภท</option>${Object.entries(TYPE_SHORT).map(([k, n]) => `<option value="${k}" ${k === f.type ? "selected" : ""}>${esc(n)}</option>`).join("")}</select>
        ${S.user.role !== "resident" ? `<select id="fh"><option value="">ทุกบ้าน</option>${S.houses.map((x) => `<option value="${x.house_id}">${esc(x.code)}</option>`).join("")}</select>` : ""}
        <span class="sub" id="aCount" style="margin:0 0 0 auto"></span></div>
        <div class="tbl-wrap" style="margin-top:10px"><table><thead><tr><th>ระดับ</th><th>บ้าน</th><th>ประเภท</th><th>เริ่ม</th><th class="num">ชม.</th><th class="num">ความมั่นใจ</th><th class="num">kWh เกิน</th><th>สถานะ</th><th>ผู้รับผิดชอบ</th></tr></thead><tbody id="aT"></tbody></table></div></div>`;
    const load = async () => {
      const d = await api("/api/alerts?" + qs({ ...f, limit: 150 }));
      $("#aCount").textContent = `แสดง ${d.items.length} จาก ${d.total} รายการ`;
      $("#aT").innerHTML = d.items.map((a) => `<tr class="click" data-id="${a.id}"><td><span class="pill sev-${esc(a.severity)}">${esc(SEV_TH[a.severity])}</span></td><td>${esc(a.code)}</td><td>${TYPE_IC[a.type] || ""} ${esc(TYPE_SHORT[a.type] || a.type)}</td><td class="mono">${esc(fmtFull(a.ts_start))}</td><td class="num">${Math.round((a.ts_end - a.ts_start) / 3600) + 1}</td><td class="num">${pct(a.score)}</td><td class="num">${a.excess_kwh > 0 ? n1(a.excess_kwh) : "–"}</td><td><span class="pill st-${esc(a.status)}">${esc(ST_TH[a.status])}</span></td><td>${esc(a.assignee || "")}</td></tr>`).join("") || '<tr><td colspan="9" class="empty">ไม่มีรายการ</td></tr>';
      $$("#aT tr.click").forEach((r) => (r.onclick = () => openAlert(+r.dataset.id)));
      const cnt = { open: 0, in_progress: 0, resolved: 0, ...d.counts };
      $("#aK").innerHTML = `<div class="card kpi"><span class="l">รอดำเนินการ</span><span class="v" style="color:var(--crit)">${cnt.open}</span><span class="d">AI ตรวจพบ → รอคนตัดสินใจ</span></div>
        <div class="card kpi"><span class="l">กำลังดำเนินการ</span><span class="v" style="color:var(--warn)">${cnt.in_progress}</span><span class="d">มอบหมายช่าง/ลูกบ้านรับทราบแล้ว</span></div>
        <div class="card kpi"><span class="l">แก้ไขแล้ว</span><span class="v" style="color:var(--good)">${cnt.resolved}</span><span class="d">ปิดงานพร้อมบันทึกผล (วัด Impact ได้)</span></div>`;
    };
    $("#fs").onchange = (e) => { f.status = e.target.value; load(); };
    $("#fv").onchange = (e) => { f.severity = e.target.value; load(); };
    $("#ft").onchange = (e) => { f.type = e.target.value; load(); };
    if ($("#fh")) $("#fh").onchange = (e) => { f.house = e.target.value; load(); };
    await load();
  }

  /* ============================================================ MODELS (evidence) */
  async function pageModels(v) {
    setTitle("AI Model Lab · หลักฐานเชิงทดลอง");
    const m = await api("/api/models/metrics");
    const an = m.anomaly, fc = m.forecast, ni = m.nilm, pe = m.persona;
    const HY = "Hybrid (IF + residual + meta-classifier)";
    const det = Object.entries(an.detectors);
    v.innerHTML = `
      <div class="card"><h2>วิธีการทดลอง (ป้องกัน Data Leakage)</h2>
        <div class="flow" style="margin:8px 0"><span>REFIT 20 หลัง · 10 นาที</span><i>→</i><span>Quality flags (ตัดค่าค้าง/ขาด)</span><i>→</i><span>แบ่งตามเวลา ต่อบ้าน: Train 60% · Val 20% · Test 20%</span><i>→</i><span>Baseline + ≥2 โมเดล</span><i>→</i><span>เลือกเกณฑ์บน Val</span><i>→</i><span>รายงานบน Test ครั้งเดียว</span></div>
        <div class="note">• ฟีเจอร์พยากรณ์ใช้ข้อมูลย้อนหลัง ≥ 24 ชม. เท่านั้น (day-ahead จริง) · โปรไฟล์ปกติของบ้านคำนวณจาก Train เท่านั้น · ความผิดปกติจำลอง (Synthetic Fault Injection) ใส่ใน Val (seed 101) และ Test (seed 202) แยกกัน ไม่แตะ Train · Meta-classifier ใช้ GroupKFold แยกตามบ้าน<br>• เทรนเมื่อ ${esc(m.generated_at)} · Python ${esc(m.env.python)} · scikit-learn ${esc(m.env.sklearn)} · ${n0(m.data.ok_hours)} ชั่วโมงที่ผ่านการตรวจคุณภาพ</div></div>

      <div class="card"><div class="card-h"><div><h2>โมเดล 2 (หลัก) · Anomaly Detection — Hybrid</h2><p class="sub">${n0(an.n_test_events)} เหตุการณ์จำลองในช่วงทดสอบ (${n0(an.test_positive_hours)} จาก ${n0(an.test_hours)} ชั่วโมง) · Metric หลัก = PR-AUC (ข้อมูลไม่สมดุล ไม่ใช้ Accuracy)</p></div></div>
        <div class="grid g2"><div><h3>PR-AUC / F1 เทียบ Baseline</h3><div id="anBar"></div></div><div><h3>Precision–Recall curve (คลิกชื่อเพื่อซ่อน)</h3><div id="anPR"></div></div></div>
        <div class="tbl-wrap" style="margin-top:10px"><table><tr><th>ตัวตรวจจับ</th><th class="num">PR-AUC</th><th class="num">Precision</th><th class="num">Recall</th><th class="num">F1</th><th class="num">แจ้งเตือนผิด ชม./บ้าน/สัปดาห์</th>${Object.keys(an.faults).map((k) => `<th class="num" title="${esc(an.faults[k])}">จับเหตุได้: ${esc(TYPE_SHORT[k])}</th>`).join("")}</tr>
          ${det.map(([n, r]) => `<tr class="${n === HY ? "best" : ""}"><td>${esc(n)}</td><td class="num">${r.PR_AUC}</td><td class="num">${r.precision}</td><td class="num">${r.recall}</td><td class="num">${r.F1}</td><td class="num">${r.false_alarm_hours_per_house_week}</td>${Object.keys(an.faults).map((k) => `<td class="num">${pct(r.event_recall_by_fault[k])}</td>`).join("")}</tr>`).join("")}</table></div>
        <div class="grid g2" style="margin-top:12px">${an.example ? `<div><h3>ตัวอย่าง: ฉีดเหตุ "แอร์ไม่ตัด" แล้วดูว่า AI จับได้ไหม (บ้าน ${an.example.house_id})</h3><div id="anEx"></div></div>` : ""}<div><h3>ความสำคัญของฟีเจอร์ (Permutation importance บน Test)</h3><div id="anImp"></div></div></div>
        <div class="note" style="margin-top:10px"><b>ทำไมเลือก Hybrid?</b> Isolation Forest ไม่ต้องใช้ label แต่ไม่รู้บริบทเวลา · Forecast residual รู้ว่า "ตอนนี้ควรใช้เท่าไหร่" แต่ไวต่อ noise · Meta-classifier เรียนรู้จากเหตุจำลองว่าจะรวมสัญญาณอย่างไร → PR-AUC สูงสุดและแจ้งเตือนผิดน้อยกว่า Z-score ~${(det.find(([n]) => n.startsWith("Z"))[1].false_alarm_hours_per_house_week / an.detectors[HY].false_alarm_hours_per_house_week).toFixed(1)} เท่า (ต้นทุนของ False alarm = ค่าช่างออกตรวจ ~${esc(String(500))} บาท/ครั้ง)</div></div>

      <div class="card"><div class="card-h"><div><h2>โมเดล 1 · NILM แยกพลังงานรายเครื่องใช้ไฟฟ้า</h2><p class="sub">ExtraTrees multi-output ต่อบ้าน บนหน้าต่างสัญญาณ 10 นาที · Metric = Estimation Accuracy (EA) และ F1 เปิด/ปิด</p></div></div>
        <div class="grid g2"><div><h3>EA รวมทุกเครื่อง (ถ่วงน้ำหนักพลังงาน)</h3><div id="niAll"></div></div><div><h3>EA แยกตามประเภทเครื่องใช้</h3><div id="niCat"></div></div></div>
        <div class="note" style="margin-top:10px">ต่อยอด: ผล NILM ถูกใช้ทำ <b>Appliance-health monitor</b> — ถ้าพลังงานตู้เย็นรายสัปดาห์ > 1.5× ปกติ ระบบเตือน "ตู้เย็นทำงานหนัก" (ตรงกับปัญหา Silent deterioration ในโจทย์)</div></div>

      <div class="card"><div class="card-h"><div><h2>โมเดล 3 · พยากรณ์โหลดล่วงหน้า 24 ชม. พร้อมช่วงความไม่แน่นอน</h2><p class="sub">HistGradientBoosting (quantile P10/P50/P90) · ใช้เป็น "ช่วงปกติ" ให้ตัวตรวจจับ และวางแผนพีคหม้อแปลง</p></div></div>
        <div class="grid g2"><div><h3>MAE (kW) บนช่วงทดสอบ — ต่ำกว่าดีกว่า</h3><div id="fcBar"></div></div><div><h3>ตัวอย่าง 7 วัน: จริง vs P50 vs Seasonal-naive (บ้าน ${fc.sample ? fc.sample.house_id : ""})</h3><div id="fcEx"></div></div></div>
        <div class="grid g3" style="margin-top:10px">
          <div class="card kpi"><span class="l">ดีกว่า baseline (Skill)</span><span class="v">${fc.models["HistGB quantile (ours)"].skill_vs_naive_pct}%</span><span class="d">ลด MAE เทียบ seasonal naive</span></div>
          <div class="card kpi"><span class="l">ความครอบคลุมช่วง 80%</span><span class="v">${fc.interval_80_coverage_pct}%</span><span class="d">ใกล้ 80% = ความไม่แน่นอนถูก calibrate</span></div>
          <div class="card kpi"><span class="l">MAE ช่วงพีค 17–21 น.</span><span class="v">${fc.models["HistGB quantile (ours)"].MAE_peak_17_21}<small>kW</small></span><span class="d">naive ${fc.models["Seasonal naive (same hour last week)"].MAE_peak_17_21} kW</span></div></div>
        <div style="margin-top:10px"><h3>ฟีเจอร์ที่สำคัญที่สุด (Permutation importance)</h3><div id="fcImp"></div></div></div>

      <div class="card"><div class="card-h"><div><h2>Data Analytics · Behaviour Personas (K-Means)</h2><p class="sub">จัดกลุ่มรูปแบบการใช้ไฟรายวัน (24 มิติ, normalized) → เทียบเพื่อนบ้านอย่างยุติธรรม + ตรวจพฤติกรรมเปลี่ยน</p></div></div>
        <div class="grid g2"><div><h3>เลือกจำนวนกลุ่ม k ด้วย Silhouette (บน Train)</h3><div id="peK"></div></div>
        <div><h3>คุณภาพการจัดกลุ่มบน Test</h3><div class="tbl-wrap"><table><tr><th></th><th class="num">Silhouette ↑</th><th class="num">Davies-Bouldin ↓</th><th class="num">Stability (ARI)</th></tr>
          <tr class="best"><td>K-Means (k=${pe.k})</td><td class="num">${pe.kmeans.silhouette}</td><td class="num">${pe.kmeans.davies_bouldin}</td><td class="num">${pe.kmeans.stability_ARI}</td></tr>
          <tr><td>Rule baseline (ช่วงเวลาพีค)</td><td class="num">${pe.rule_baseline.silhouette}</td><td class="num">${pe.rule_baseline.davies_bouldin}</td><td class="num">–</td></tr></table></div>
          <p class="sub" style="margin-top:8px">Persona: ${pe.names.map(esc).join(" · ")}</p></div></div></div>

      <div class="card"><h2>ข้อจำกัด & Responsible AI</h2><div class="note">
        • REFIT เป็นบ้านในอังกฤษ (ไม่มีแอร์เป็นหลัก) — รูปแบบต่างจากไทย ต้อง fine-tune เมื่อมีข้อมูลจริงในโครงการ · ระบบออกแบบให้ "เทรนใหม่" ได้ด้วยคำสั่งเดียว<br>
        • ความผิดปกติในการประเมินเป็นแบบจำลอง (synthetic) — ข้อมูลจริงอาจมีเหตุผิดปกติที่ไม่มี label ทำให้ precision จริงอาจต่างไป ใช้สถานะ "แจ้งเตือนผิด" จากช่างเป็น feedback<br>
        • ชื่อเครื่องใช้ใน NILM ระบุจาก signature (กำลังไฟ/รอบการทำงาน) ไม่ใช่ป้ายจริง · การเตือน "สงสัยมิเตอร์ถูกดัดแปลง" เป็นเพียงข้อสังเกตให้ตรวจ ไม่ใช่หลักฐานความผิด<br>
        • Privacy: ลูกบ้านเห็นเฉพาะบ้านตัวเอง · การเทียบเพื่อนบ้านไม่แสดงตัวตน · ข้อมูลรายนาทีบอกกิจวัตรได้ จึงจำกัดสิทธิ์และบันทึก audit ทุกการเข้าถึงที่ถูกปฏิเสธ</div></div>`;
    const DC = { Legacy: "--axis", "Z-score": "--s4", Isolation: "--s7", Forecast: "--s3", Hybrid: "--s1" };
    const dcol = (n) => C(DC[Object.keys(DC).find((k) => n.startsWith(k))] || "--s5");
    chart("Bar", "#anBar", { labels: det.map(([n]) => n.replace(/ \(.*\)/, "")), height: 260, max: 1, min: 0, fmt: (x) => x.toFixed(2), rotate: true,
      series: [{ name: "PR-AUC", data: det.map(([, r]) => r.PR_AUC), color: C("--s1") }, { name: "F1", data: det.map(([, r]) => r.F1), color: C("--s3") }] });
    const xs = [...Array(101).keys()].map((i) => i / 100);
    const interp = (c) => xs.map((x) => { let best = null; c.recall.forEach((r, i) => { if (r >= x) best = Math.max(best ?? 0, c.precision[i]); }); return best; });
    chart("Line", "#anPR", { x: xs, xType: "num", xFmt: (x) => "Recall " + x.toFixed(2), height: 260, yRange: [0, 1], fmt: (x) => "P " + x.toFixed(2),
      series: det.map(([n, r], k) => ({ name: n.replace(/ \(.*\)/, ""), data: interp(an.pr_curves[n]), color: dcol(n), width: n === HY ? 3 : 1.6, points: false })) });
    if (an.example) {
      const e = an.example;
      chart("Line", "#anEx", { x: e.ts, height: 230, yLabel: "kW", fmt: (x) => x.toFixed(2),
        series: [{ name: "ข้อมูลจริง (ก่อนฉีด)", data: e.original, color: C("--text-muted"), dash: true, width: 1.5 }, { name: "หลังฉีดเหตุผิดปกติ", data: e.injected, color: C("--s1") }],
        vspans: e.label.map((l, i) => (l ? { x0: e.ts[i], x1: e.ts[i] + 3600, color: "rgba(208,59,59,.12)" } : null)).filter(Boolean),
        markers: e.score.map((s, i) => (s != null && s >= e.threshold ? { x: e.ts[i], y: e.injected[i], color: C("--crit"), tip: `<b>${esc(fmtFull(e.ts[i]))}</b><div class="r">P(ผิดปกติ)<span>${pct(s)}</span></div><div class="r">label<span>${e.label[i] ? "ผิดปกติ (ฉีด)" : "ปกติ"}</span></div>` } : null)).filter(Boolean),
        markerLegend: [{ name: "AI แจ้งเตือน", color: C("--crit") }] });
    }
    const imp = Object.entries(an.feature_importance).sort((a, b) => b[1] - a[1]);
    const FN = { z: "z: เบี่ยงจากปกติของบ้าน", zmax: "z ของค่าพีค", r: "residual vs forecast", r_roll3: "residual เฉลี่ย 3 ชม.", r_roll6: "residual เฉลี่ย 6 ชม.", z_roll6: "z เฉลี่ย 6 ชม.", dz: "การเปลี่ยนแปลงฉับพลัน", hour_sin: "เวลา (sin)", hour_cos: "เวลา (cos)", if_score: "คะแนน Isolation Forest" };
    chart("Bar", "#anImp", { labels: imp.map(([k]) => FN[k] || k), horizontal: true, height: 260, labelWidth: 170, fmt: (x) => x.toFixed(3), valueLabels: true, series: [{ name: "ΔPR-AUC เมื่อสลับฟีเจอร์", data: imp.map(([, x]) => x), color: C("--s7") }] });
    const oe = Object.entries(ni.overall_EA);
    chart("Bar", "#niAll", { labels: oe.map(([k]) => k), height: 220, min: 0, max: 1, valueLabels: true, fmt: (x) => x.toFixed(3), series: [{ name: "EA", data: oe.map(([, x]) => x), color: (i) => (i === 0 ? C("--s1") : C("--axis")) }] });
    const cats = Object.entries(ni.by_category); const CN = { cold: "ตู้เย็น/ตู้แช่", heat: "ความร้อนสูง", cycle: "ทำงานเป็นรอบ", standby: "เปิดตลอด", general: "ทั่วไป" };
    chart("Bar", "#niCat", { labels: cats.map(([k]) => CN[k] || k), height: 220, min: Math.min(0, ...cats.map(([, r]) => r.EA_baseline)), max: 1, fmt: (x) => x.toFixed(2),
      series: [{ name: "ExtraTrees (ของเรา)", data: cats.map(([, r]) => r.EA_ours), color: C("--s1") }, { name: "Fixed-share baseline", data: cats.map(([, r]) => r.EA_baseline), color: C("--axis") }] });
    const fm = Object.entries(fc.models);
    chart("Bar", "#fcBar", { labels: fm.map(([k]) => k.replace(/ \(.*\)/, "")), horizontal: true, height: 220, labelWidth: 170, valueLabels: true, fmt: (x) => x.toFixed(3), series: [{ name: "MAE (kW)", data: fm.map(([, r]) => r.MAE), color: (i) => (fm[i][0].includes("ours") ? C("--s1") : C("--axis")) }] });
    if (fc.sample) {
      const s = fc.sample;
      chart("Line", "#fcEx", { x: s.ts, height: 220, yLabel: "kW", fmt: (x) => x.toFixed(2),
        series: [{ name: "จริง", data: s.actual, color: C("--s1") }, { name: "P50 ของเรา", data: s.p50, color: C("--s2"), width: 1.8 }, { name: "Seasonal naive", data: s.naive168, color: C("--text-muted"), dash: true, width: 1.4 }],
        bands: [{ name: "ช่วง P10–P90", lo: s.p10, hi: s.p90, color: C("--band") }] });
    }
    const fi = Object.entries(fc.top_features);
    chart("Bar", "#fcImp", { labels: fi.map(([k]) => k), height: 200, valueLabels: true, fmt: (x) => x.toFixed(3), series: [{ name: "ΔMAE เมื่อสลับฟีเจอร์ (kW)", data: fi.map(([, x]) => x), color: C("--s3") }] });
    const ks = Object.entries(pe.k_search_silhouette);
    chart("Bar", "#peK", { labels: ks.map(([k]) => "k=" + k), height: 200, valueLabels: true, fmt: (x) => x.toFixed(3), series: [{ name: "Silhouette", data: ks.map(([, x]) => x), color: (i) => (+ks[i][0] === pe.k ? C("--s1") : C("--axis")) }] });
  }

  /* ============================================================ WHAT-IF */
  async function pageWhatif(v) {
    setTitle("จำลอง What-if · ก่อนซื้อ/ใช้เครื่องใช้ไฟฟ้า");
    const h0 = S.user.role === "resident" ? S.user.house_id : S.houses[0].house_id;
    const PRESETS = [["แอร์ 12,000 BTU (Inverter)", 1100, [19, 20, 21, 22, 23, 0, 1, 2, 3, 4, 5], 0.7], ["เครื่องทำน้ำอุ่น 3,500 W", 3500, [7, 19], 0.25], ["ชาร์จรถ EV 7.4 kW", 7400, [18, 19, 20], 1], ["ตู้เย็นเก่า (เพิ่ม)", 180, [...Array(24).keys()], 0.6], ["เตารีด 1,000 W", 1000, [20], 0.5]];
    v.innerHTML = `<div class="grid g-1-2">
      <div class="card"><h2>ตั้งค่าการจำลอง</h2><p class="sub">คำนวณในหน่วยความจำเท่านั้น — ไม่เขียนทับข้อมูลจริง</p>
        ${S.user.role !== "resident" ? `<label class="sub">บ้าน <select id="wh">${S.houses.map((x) => `<option value="${x.house_id}">${esc(x.code)}</option>`).join("")}</select></label>` : ""}
        <h3 style="margin-top:8px">เพิ่มเครื่องใช้ไฟฟ้า</h3><div id="wItems" class="chk" style="margin:6px 0"></div>
        <h3 style="margin-top:10px">ย้ายโหลด (Load shifting)</h3>
        <div class="filters" style="margin-top:6px">ย้าย <input class="inp" id="sk" type="number" min="0" max="10" step="0.1" value="0.5" style="width:70px"> kW จาก
          <select id="sf">${[...Array(24).keys()].map((x) => `<option ${x === 19 ? "selected" : ""}>${x}</option>`).join("")}</select> น. ไป
          <select id="st">${[...Array(24).keys()].map((x) => `<option ${x === 23 ? "selected" : ""}>${x}</option>`).join("")}</select> น.</div>
        <button class="btn primary" id="wRun" style="margin-top:12px">คำนวณผลกระทบ</button></div>
      <div class="grid"><div class="grid g4" id="wK"></div>
        <div class="card"><h2>โปรไฟล์ 24 ชม. ของบ้าน (เฉลี่ย 4 สัปดาห์)</h2><div id="wC"></div></div>
        <div class="card"><h2>ผลต่อหม้อแปลงของหมู่บ้าน</h2><p class="sub">ถ้าหลายบ้านทำแบบเดียวกันพร้อมกัน พีคจะเพิ่มทวีคูณ — ใช้วางแผนก่อนอนุมัติติดตั้ง EV charger</p><div id="wE"></div></div></div></div>`;
    $("#wItems").innerHTML = PRESETS.map((p, i) => `<div><input type="checkbox" id="p${i}" ${i === 0 ? "checked" : ""}><label for="p${i}">${esc(p[0])}<span class="sub" style="display:block;margin:0">${p[1]} W · ${p[2].length} ชม./วัน · duty ${p[3]}</span></label></div>`).join("");
    const run = async () => {
      const house = $("#wh") ? +$("#wh").value : h0;
      const items = PRESETS.filter((p, i) => $("#p" + i).checked).map((p) => ({ watts: p[1], hours: p[2], duty: p[3] }));
      const kw = parseFloat($("#sk").value) || 0;
      const r = await api("/api/whatif", { method: "POST", body: { house_id: house, items, shift: kw > 0 ? { from_hour: +$("#sf").value, to_hour: +$("#st").value, kw } : null } });
      const up = r.delta_month_kwh >= 0;
      $("#wK").innerHTML = `<div class="card kpi"><span class="l">พลังงาน/เดือน</span><span class="v" style="color:var(${up ? "--crit" : "--good"})">${up ? "+" : ""}${n0(r.delta_month_kwh)}<small>kWh</small></span><span class="d">จากเดิม ${n0(r.base_month_kwh)} kWh</span></div>
        <div class="card kpi"><span class="l">ค่าไฟโดยประมาณ</span><span class="v">${up ? "+" : ""}${n0(r.delta_month_thb)}<small>บาท/เดือน</small></span><span class="d">อัตราเฉลี่ย ${S.meta.tariff} บ./หน่วย</span></div>
        <div class="card kpi"><span class="l">คาร์บอน</span><span class="v">${up ? "+" : ""}${n1(r.delta_month_co2)}<small>kgCO₂e</small></span><span class="d">ต่อเดือน</span></div>
        <div class="card kpi"><span class="l">พีคหมู่บ้าน</span><span class="v">${n1(r.estate_peak_new)}<small>kW</small></span><span class="d">เดิม ${n1(r.estate_peak_base)} · พิกัด ${r.capacity_kw} kW</span></div>`;
      const hrs = [...Array(24).keys()];
      clearCharts();
      chart("Line", "#wC", { x: hrs, xType: "num", xFmt: (x) => `${String(x).padStart(2, "0")}:00`, height: 240, yLabel: "kW", fmt: (x) => x.toFixed(2) + " kW",
        series: [{ name: "ปัจจุบัน", data: r.base, color: C("--text-muted"), dash: true }, { name: "หลังเปลี่ยน", data: r.new, color: C("--s2"), area: true }] });
      chart("Line", "#wE", { x: hrs, xType: "num", xFmt: (x) => `${String(x).padStart(2, "0")}:00`, height: 240, yLabel: "kW", fmt: (x) => x.toFixed(1) + " kW",
        series: [{ name: "หมู่บ้าน ปัจจุบัน", data: r.estate_base, color: C("--text-muted"), dash: true }, { name: "หมู่บ้าน หลังเปลี่ยน", data: r.estate_new, color: C("--s1"), area: true }],
        hlines: [{ y: r.capacity_kw, label: "พิกัดหม้อแปลง", color: C("--crit") }] });
    };
    $("#wRun").onclick = () => run().catch((e) => toast("⚠ " + e.message));
    await run();
  }

  /* ============================================================ QUALITY */
  async function pageQuality(v) {
    setTitle("คุณภาพข้อมูล & Data Integrity");
    const q = await api("/api/quality");
    const la = q.legacy_audit;
    v.innerHTML = `<div class="grid g4">
        <div class="card kpi"><span class="l">ไฟล์สรุปรายชั่วโมงเดิม: ค่าซ้ำ ≥ 24 ชม.</span><span class="v" style="color:var(--crit)">${la.flat24_pct ?? "–"}%</span><span class="d">${n0(la.flat24_rows)} แถว ถูก forward-fill (ไม่ใช่ข้อมูลจริง)</span></div>
        <div class="card kpi"><span class="l">ไฟล์เดิม: ค่า 0 kW</span><span class="v">${n0(la.zero_rows)}</span><span class="d">แถว — มิเตอร์ดับถูกนับเป็น "ไม่ใช้ไฟ"</span></div>
        <div class="card kpi"><span class="l">ไฟล์เดิม: พีค > 20 kW</span><span class="v">${n0(la.over20kw_rows)}</span><span class="d">เกินพิกัดบ้าน = sensor error</span></div>
        <div class="card kpi"><span class="l">ระบบใหม่</span><span class="v" style="color:var(--good)">0</span><span class="d">แถวเติมค่ามั่ว — ช่องว่างเป็น NaN + flag คุณภาพ</span></div></div>
      <div class="card"><h2>คุณภาพข้อมูลรายบ้าน (ชั่วโมง)</h2><p class="sub">ok = ใช้เทรนได้ · missing = ข้อมูล 10 นาทีไม่ครบ ${q.rules.min_slots}/6 ช่อง · flat = ค่าเดิมซ้ำ ≥ ${q.rules.flatline_h} ชม. (มิเตอร์ค้าง/สงสัยปลอมแปลงข้อมูล)</p><div id="qBar"></div></div>
      <div class="grid g2"><div class="card"><h2>Pipeline</h2><div class="flow" style="margin-top:8px"><span>CLEAN_HouseN.csv (8 วินาที)</span><i>→</i><span>ตัด Issues=1, ค่าติดลบ, > 20 kW</span><i>→</i><span>เฉลี่ย 10 นาที (≥10 จุด)</span><i>→</i><span>SQLite (index house_id+ts)</span><i>→</i><span>รายชั่วโมง + quality flag</span><i>→</i><span>โมเดล</span></div>
        <div class="note" style="margin-top:10px">เปลี่ยนจาก MySQL เป็น <b>SQLite</b> (ไฟล์เดียว ไม่ต้องติดตั้ง server) → เปิดเว็บได้ทุกครั้ง แก้ปัญหา "ต่อฐานข้อมูลไม่ได้แล้วกราฟไม่ขึ้น" · ทุก query ใช้ parameter binding</div></div>
        <div class="card"><h2>ระบบเดิม (rule ≥ 4.5 kW) vs ระบบใหม่</h2><p class="sub">จำนวนการแจ้งเตือนจาก anomaly_logs เดิมต่อบ้าน</p><div id="legBar"></div></div></div>`;
    const hs = q.houses;
    chart("Bar", "#qBar", { labels: hs.map((h) => h.code), stacked: true, height: 260, fmt: (x) => n0(x),
      series: [["ok", "ok", "--good"], ["missing", "missing", "--offline"], ["flat", "flat (ค้าง)", "--crit"]].map(([k, n, c]) => ({ name: n, data: hs.map((h) => (q.per_house[String(h.house_id)] || {})[k] || 0), color: C(c) })),
      extraTip: (i) => `<div class="r">ความครบถ้วน<span>${pct(hs[i].coverage)}</span></div>` });
    const lg = q.legacy_alerts.sort((a, b) => b.n - a.n);
    const codeOf = (id) => (hs.find((h) => h.house_id === id) || {}).code || id;
    chart("Bar", "#legBar", { labels: lg.map((r) => codeOf(r.house_id)), height: 260, fmt: (x) => n0(x), series: [{ name: "High Load / Risk", data: lg.map((r) => r.high), color: C("--s2") }, { name: "Warning", data: lg.map((r) => r.n - r.high), color: C("--s4") }], stacked: true });
  }

  /* ============================================================ SECURITY */
  async function pageSecurity(v) {
    setTitle(S.user.role === "admin" ? "ความปลอดภัยไซเบอร์ · Security Center" : "บัญชี & ความปลอดภัย");
    const pw = `<div class="card"><h2>เปลี่ยนรหัสผ่าน</h2><p class="sub">นโยบาย: 10+ ตัว มีตัวพิมพ์ใหญ่ เล็ก ตัวเลข สัญลักษณ์ · เก็บแบบ salted hash (scrypt)</p>
      <form id="pwf" class="filters"><input class="inp" type="password" name="old" placeholder="รหัสเดิม" required autocomplete="current-password"><input class="inp" type="password" name="new" placeholder="รหัสใหม่" required minlength="10" autocomplete="new-password"><button class="btn primary">บันทึก</button></form></div>`;
    if (S.user.role !== "admin") { v.innerHTML = pw; bindPw(); return; }
    const [st, au] = await Promise.all([api("/api/security/status"), api("/api/security/audit?limit=150")]);
    const ctl = [
      ["A01 Access control", "RBAC 3 บทบาท + ตรวจสิทธิ์รายบ้าน (กัน IDOR) — ลองเปิด /api/houses/3/series ด้วยบัญชี house02 จะได้ 403 และถูกบันทึก", true],
      ["A02 Cryptography", "รหัสผ่าน salted scrypt · JWT HS256 คีย์สุ่ม 256-bit · HttpOnly + SameSite=Strict cookie" + (st.cookie_secure ? " + Secure" : " (เปิด Secure เมื่อ deploy HTTPS)"), true],
      ["A03 Injection / XSS", "SQL ใช้ parameter binding ทั้งหมด · validate input แบบ whitelist · escape ทุกข้อความบนหน้าเว็บ · CSP ห้าม inline script", true],
      ["A04 Insecure design", "What-if คำนวณในหน่วยความจำ ไม่เขียนทับข้อมูลจริง · ลูกบ้านทำได้แค่ 'รับทราบ' การแจ้งเตือน", true],
      ["A05 Misconfiguration", "Security headers (CSP, X-Frame-Options, nosniff, Referrer-Policy) · ปิด debug · error ไม่โชว์ stack trace · จำกัดขนาด request 64KB", true],
      ["A07 Authentication", `ล็อกบัญชีเมื่อผิด ${st.lockout} ครั้ง · rate limit ${st.rate_limit} req/นาที/IP · token หมดอายุ ${st.jwt_ttl_min} นาที · logout เพิกถอน token`, true],
      ["A08 Integrity", "ตรวจ SHA-256 ของไฟล์โมเดลก่อน unpickle · CSRF double-submit token · AI ตรวจจับมิเตอร์ค้าง/ค่าหาย (สงสัยปลอมแปลง)", st.models_ok],
      ["A09 Logging", `Audit log ทุกการเข้าสู่ระบบ/ถูกปฏิเสธ/แก้ไข · เหตุไม่สำเร็จ 24 ชม.: ${st.failed_events_24h}`, true],
      ["Default passwords", st.default_passwords ? `${st.default_passwords} บัญชียังใช้รหัสเริ่มต้น — ต้องเปลี่ยนก่อนใช้งานจริง` : "ไม่มีบัญชีที่ใช้รหัสเริ่มต้น", !st.default_passwords],
    ];
    v.innerHTML = `<div class="grid g-2-1"><div class="card"><h2>การควบคุมความปลอดภัย (OWASP Top 10)</h2><div class="chk" style="margin-top:8px">${ctl.map(([a, b, ok]) => `<div><span class="${ok ? "ok" : "no"}">${ok ? "✓" : "!"}</span><div><b>${esc(a)}</b><br><span class="sub">${esc(b)}</span></div></div>`).join("")}</div></div>
      <div class="grid"><div class="card"><h2>Model integrity</h2><p class="sub">${st.models_ok ? "✓ ทุกไฟล์ตรง SHA-256 ใน manifest" : "⚠ " + esc(st.model_problems.join(", "))}</p><div class="tbl-wrap"><table><tr><th>ไฟล์</th><th>SHA-256</th></tr>${Object.entries(st.model_files).slice(0, 8).map(([k, m]) => `<tr><td>${esc(k)}</td><td class="mono">${esc(m.sha256)}</td></tr>`).join("")}</table></div><p class="sub">+ ${Math.max(0, Object.keys(st.model_files).length - 8)} ไฟล์ NILM</p></div>${pw}</div></div>
      <div class="card"><h2>Audit log</h2><p class="sub">150 รายการล่าสุด · แถวแดง = ถูกปฏิเสธ/ล้มเหลว</p><div class="tbl-wrap"><table><tr><th>เวลา (UTC)</th><th>ผู้ใช้</th><th>บทบาท</th><th>IP</th><th>การกระทำ</th><th>เป้าหมาย</th></tr>
        ${au.map((r) => `<tr style="${r.ok ? "" : "color:var(--crit)"}"><td class="mono">${esc(r.at)}</td><td>${esc(r.username)}</td><td>${esc(r.role)}</td><td class="mono">${esc(r.ip)}</td><td>${esc(r.action)}</td><td>${esc(r.target)}</td></tr>`).join("")}</table></div></div>`;
    bindPw();
  }
  function bindPw() {
    $("#pwf").onsubmit = async (e) => {
      e.preventDefault(); const f = new FormData(e.target);
      try { await api("/api/auth/password", { method: "POST", body: { old: f.get("old"), new: f.get("new") } }); toast("เปลี่ยนรหัสผ่านแล้ว ✓"); e.target.reset(); } catch (err) { toast("⚠ " + err.message); }
    };
  }

  boot();
})();
