"""Read-side queries + live inference used by the API. All SQL is parameterised."""
import hashlib
import json

import joblib
import numpy as np
import pandas as pd

from . import config, db

HOUR = 3600
DAY = 86400


def f(v, nd=3):
    if v is None:
        return None
    try:
        if np.isnan(v):
            return None
    except TypeError:
        return v
    return round(float(v), nd)


def rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


# ---------------------------------------------------------------- model integrity + loading
class ModelStore:
    def __init__(self):
        self.ok = False
        self.problems = []
        self.manifest = {}
        self.forecast = None
        self.anomaly = None
        self.load()

    def load(self):
        self.problems = []
        if not config.MANIFEST_FILE.exists():
            self.problems.append("ไม่พบ model_manifest.json - ยังไม่ได้เทรนโมเดล")
            return
        self.manifest = json.loads(config.MANIFEST_FILE.read_text(encoding="utf-8"))
        for name, meta in self.manifest["files"].items():
            p = config.MODEL_DIR / name
            if not p.exists():
                self.problems.append(f"{name}: missing")
                continue
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h != meta["sha256"]:
                self.problems.append(f"{name}: SHA-256 mismatch (ไฟล์ถูกแก้ไข) -> ปฏิเสธการโหลด")
        if self.problems:
            return
        # only after integrity is proven do we unpickle (joblib/pickle can execute code if tampered)
        self.forecast = joblib.load(config.MODEL_DIR / "forecast.joblib")
        self.anomaly = joblib.load(config.MODEL_DIR / "anomaly.joblib")["det"]
        self.ok = True


# ---------------------------------------------------------------- meta
def meta(con):
    r = con.execute("SELECT MIN(ts), MAX(ts) FROM estate_hourly").fetchone()
    # default 'now' = latest hour when >= 90 % of houses report (so the estate view is meaningful)
    d = con.execute("SELECT MAX(ts) FROM estate_hourly WHERE houses >= ?", (int(len(config.HOUSES) * 0.9),)).fetchone()[0]
    metrics = load_metrics()
    return {"min_ts": r[0], "max_ts": r[1], "default_ts": d,
            "tariff": config.TARIFF_THB_PER_KWH, "ef": config.EMISSION_KG_PER_KWH,
            "capacity_kw": config.TRANSFORMER_KVA * config.POWER_FACTOR, "transformer_kva": config.TRANSFORMER_KVA,
            "persona_names": metrics.get("persona", {}).get("names", []),
            "alert_types": metrics.get("alerts", {}).get("type_names", {}),
            "threshold": metrics.get("anomaly", {}).get("detectors", {}).get(
                "Hybrid (IF + residual + meta-classifier)", {}).get("threshold", 0.5)}


_metrics_cache = {}


def clean_json(o):
    """NaN/Infinity are not valid JSON for browsers -> null."""
    if isinstance(o, float):
        return None if (o != o or o in (float("inf"), float("-inf"))) else o
    if isinstance(o, dict):
        return {k: clean_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean_json(v) for v in o]
    return o


def load_metrics():
    if "m" not in _metrics_cache and config.METRICS_FILE.exists():
        _metrics_cache["m"] = clean_json(json.loads(config.METRICS_FILE.read_text(encoding="utf-8")))
    return _metrics_cache.get("m", {})


# ---------------------------------------------------------------- estate
def snapshot(con, ts, thr):
    ts = ts - ts % HOUR
    hs = rows(con, "SELECT house_id, code, zone, grid_r, grid_c, persona FROM houses ORDER BY grid_r, grid_c")
    cur = {r["house_id"]: r for r in rows(con, "SELECT house_id, kw, kw_max, p50, p90, score, quality FROM hourly WHERE ts=?", (ts,))}
    last6 = {r["house_id"]: r for r in rows(con, "SELECT house_id, MAX(score) s, SUM(kw) k FROM hourly WHERE ts>? AND ts<=? GROUP BY house_id", (ts - 6 * HOUR, ts))}
    day0 = ts - ts % DAY
    today = {r["house_id"]: r["k"] for r in rows(con, "SELECT house_id, SUM(kw) k FROM hourly WHERE ts>=? AND ts<=? GROUP BY house_id", (day0, ts))}
    open_al = {r["house_id"]: r for r in rows(con, "SELECT house_id, COUNT(*) n, MAX(CASE severity WHEN 'critical' THEN 3 WHEN 'warning' THEN 2 ELSE 1 END) sev "
                                                   "FROM alerts WHERE ts_start<=? AND ts_end>=? GROUP BY house_id", (ts, ts - DAY))}
    out = []
    for h in hs:
        c = cur.get(h["house_id"], {})
        l6 = last6.get(h["house_id"], {})
        s6 = l6.get("s")
        al = open_al.get(h["house_id"])
        if not c or c.get("quality") != "ok" or c.get("kw") is None:
            status = "offline"
        elif (s6 is not None and s6 >= thr) or (al and al["sev"] >= 3):
            status = "alert"
        elif (s6 is not None and s6 >= thr * 0.6) or al:
            status = "watch"
        else:
            status = "normal"
        out.append({**h, "kw": f(c.get("kw")), "kw_max": f(c.get("kw_max")), "p50": f(c.get("p50")), "p90": f(c.get("p90")),
                    "score": f(c.get("score")), "score6": f(s6), "quality": c.get("quality", "missing"),
                    "today_kwh": f(today.get(h["house_id"]), 2), "status": status, "events_24h": al["n"] if al else 0})
    e = con.execute("SELECT kw, p50, p90, houses FROM estate_hourly WHERE ts=?", (ts,)).fetchone()
    cap = config.TRANSFORMER_KVA * config.POWER_FACTOR
    return {"ts": ts, "houses": out,
            "estate": {"kw": f(e["kw"]) if e else None, "p50": f(e["p50"]) if e else None, "p90": f(e["p90"]) if e else None,
                       "online": e["houses"] if e else 0, "capacity_kw": cap,
                       "load_pct": f(e["kw"] / cap * 100, 1) if e and e["kw"] is not None else None}}


def estate_series(con, start, end):
    df = pd.read_sql_query("SELECT ts, kw, p50, p90, houses FROM estate_hourly WHERE ts BETWEEN ? AND ? ORDER BY ts",
                           con, params=(start, end))
    res = "hour"
    if end - start > 60 * DAY:
        df["d"] = df.ts - df.ts % DAY
        df = df.groupby("d").agg(ts=("d", "first"), kw=("kw", "max"), p50=("p50", "max"), p90=("p90", "max"),
                                 houses=("houses", "max")).reset_index(drop=True)
        res = "day-peak"
    return {"res": res, "ts": df.ts.tolist(), **{c: [f(v) for v in df[c]] for c in ["kw", "p50", "p90"]},
            "houses": df.houses.tolist(), "capacity_kw": config.TRANSFORMER_KVA * config.POWER_FACTOR}


def estate_heatmap(con, start, end):
    df = pd.read_sql_query("SELECT ts, kw FROM estate_hourly WHERE ts BETWEEN ? AND ?", con, params=(start, end))
    t = pd.to_datetime(df.ts, unit="s")
    m = df.assign(dow=t.dt.dayofweek, hour=t.dt.hour).pivot_table(index="dow", columns="hour", values="kw", aggfunc="mean")
    m = m.reindex(index=range(7), columns=range(24))
    return {"z": [[f(v, 2) for v in r] for r in m.to_numpy()]}


def summary(con, ts):
    tariff, ef = config.TARIFF_THB_PER_KWH, config.EMISSION_KG_PER_KWH
    sev = dict(con.execute("SELECT severity, COUNT(*) FROM alerts WHERE status IN ('open','in_progress') GROUP BY severity").fetchall())
    by_type = dict(con.execute("SELECT type, COUNT(*) FROM alerts WHERE status IN ('open','in_progress') GROUP BY type").fetchall())
    excess = con.execute("SELECT COALESCE(SUM(excess_kwh),0) FROM alerts WHERE status IN ('open','in_progress') AND excess_kwh>0").fetchone()[0]
    resolved = con.execute("SELECT COALESCE(SUM(excess_kwh),0), COUNT(*) FROM alerts WHERE status='resolved' AND excess_kwh>0").fetchone()
    top = rows(con, "SELECT a.id, a.house_id, h.code, a.type, a.severity, a.score, a.excess_kwh, a.ts_start, a.ts_end FROM alerts a "
                    "JOIN houses h USING(house_id) WHERE a.status IN ('open','in_progress') "
                    "ORDER BY CASE a.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, "
                    "a.score * (1 + ABS(a.excess_kwh)) DESC LIMIT 200")
    per, picked = {}, []
    for a in top:
        if per.get(a["house_id"], 0) < 2:
            picked.append(a)
            per[a["house_id"]] = per.get(a["house_id"], 0) + 1
        if len(picked) == 8:
            break
    top = picked
    d30 = con.execute("SELECT SUM(kwh) FROM daily WHERE day >= date(?, 'unixepoch', '-30 day') AND day <= date(?, 'unixepoch')",
                      (ts, ts)).fetchone()[0] or 0
    peak = con.execute("SELECT MAX(kw) FROM estate_hourly WHERE ts BETWEEN ? AND ?", (ts - 30 * DAY, ts)).fetchone()[0]
    return {"open_by_severity": sev, "open_by_type": by_type,
            "open_excess_kwh": round(excess, 1), "open_excess_thb": round(excess * tariff),
            "open_excess_co2_kg": round(excess * ef, 1),
            "resolved_saved_kwh": round(resolved[0], 1), "resolved_count": resolved[1],
            "estate_kwh_30d": round(d30), "estate_thb_30d": round(d30 * tariff), "estate_co2_30d_kg": round(d30 * ef),
            "estate_peak_30d_kw": f(peak, 2), "top": top}


# ---------------------------------------------------------------- house
def house_series(con, h, start, end):
    span = end - start
    if span <= 3 * DAY:
        r = pd.read_sql_query("SELECT ts, agg_w FROM readings_10m WHERE house_id=? AND ts BETWEEN ? AND ? ORDER BY ts",
                              con, params=(h, start, end))
        fine = {"ts": r.ts.tolist(), "kw": [f(v / 1000) if v is not None else None for v in r.agg_w]}
    else:
        fine = None
    df = pd.read_sql_query("SELECT ts, kw, kw_max, p10, p50, p90, score, is_anom, quality FROM hourly "
                           "WHERE house_id=? AND ts BETWEEN ? AND ? ORDER BY ts", con, params=(h, start, end))
    res = "hour"
    if span > 45 * DAY:
        df["d"] = df.ts - df.ts % DAY
        df = df.groupby("d").agg(ts=("d", "first"), kw=("kw", "mean"), kw_max=("kw_max", "max"), p10=("p10", "mean"),
                                 p50=("p50", "mean"), p90=("p90", "mean"), score=("score", "max"),
                                 is_anom=("is_anom", "max"), quality=("quality", lambda s: "ok" if (s == "ok").mean() > .5 else "missing")
                                 ).reset_index(drop=True)
        res = "day"
    return {"res": res, "ts": df.ts.tolist(),
            **{c: [f(v) for v in df[c]] for c in ["kw", "kw_max", "p10", "p50", "p90", "score"]},
            "is_anom": df.is_anom.fillna(0).astype(int).tolist(), "quality": df.quality.tolist(), "fine": fine}


def house_nilm(con, h, start, end):
    appl = rows(con, "SELECT ch, name, category, on_w, duty FROM appliances WHERE house_id=? ORDER BY ch", (h,))
    est = pd.read_sql_query("SELECT * FROM nilm_hourly WHERE house_id=? AND ts BETWEEN ? AND ? ORDER BY ts",
                            con, params=(h, start, end))
    tru = pd.read_sql_query("SELECT (ts/3600)*3600 AS ts, " + ",".join(f"AVG(a{i}) a{i}" for i in range(1, 10)) +
                            " FROM readings_10m WHERE house_id=? AND ts BETWEEN ? AND ? GROUP BY ts/3600 ORDER BY ts",
                            con, params=(h, start, end))
    bucket = DAY if end - start > 4 * DAY else HOUR
    def agg(df, prefix):
        if df.empty:
            return {"ts": [], "series": {}}
        df = df.assign(b=df.ts - df.ts % bucket)
        cols = [f"{prefix}{i}" for i in range(1, 10)]
        g = df.groupby("b")[cols].sum(min_count=1) / 1000          # W*h -> kWh per bucket
        return {"ts": g.index.tolist(), "series": {c[-1]: [f(v, 3) for v in g[c]] for c in cols}}
    e, t = agg(est, "e"), agg(tru, "a")
    tot_e = {k: f(np.nansum([x for x in v if x is not None]), 2) for k, v in e["series"].items()}
    tot_t = {k: f(np.nansum([x for x in v if x is not None]), 2) for k, v in t["series"].items()}
    sp = con.execute("SELECT split_test_ts FROM houses WHERE house_id=?", (h,)).fetchone()[0]
    return {"appliances": appl, "bucket": "day" if bucket == DAY else "hour", "estimate": e, "truth": t,
            "total_est_kwh": tot_e, "total_true_kwh": tot_t, "test_from": sp,
            "metrics": load_metrics().get("nilm", {}).get("per_house", {}).get(str(h), {})}


def house_insights(con, h, ts, thr):
    tariff, ef = config.TARIFF_THB_PER_KWH, config.EMISSION_KG_PER_KWH
    m = load_metrics()
    hinfo = dict(con.execute("SELECT * FROM houses WHERE house_id=?", (h,)).fetchone())
    end = min(ts, hinfo["end_ts"])
    hm = pd.read_sql_query("SELECT ts, kw FROM hourly WHERE house_id=? AND ts BETWEEN ? AND ?", con,
                           params=(h, end - 56 * DAY, end))
    t = pd.to_datetime(hm.ts, unit="s")
    piv = hm.assign(dow=t.dt.dayofweek, hour=t.dt.hour).pivot_table(index="dow", columns="hour", values="kw", aggfunc="mean")
    piv = piv.reindex(index=range(7), columns=range(24))
    d = pd.read_sql_query("SELECT day, kwh, night_kw, persona FROM daily WHERE house_id=? ORDER BY day", con, params=(h,))
    d["day"] = pd.to_datetime(d.day)
    wk = d.set_index("day").resample("W").agg({"kwh": "mean", "night_kw": "median"})
    last30 = d[(d.day > pd.to_datetime(end, unit="s") - pd.Timedelta(days=30)) & (d.day <= pd.to_datetime(end, unit="s"))]
    my_kwh = float(last30.kwh.mean()) if last30.kwh.notna().any() else None
    # peers = houses with same persona, same 30-day window
    peers = pd.read_sql_query(
        "SELECT h.house_id, h.code, h.persona, AVG(d.kwh) kwh, AVG(d.night_kw) night FROM daily d JOIN houses h USING(house_id) "
        "WHERE d.day > date(?, 'unixepoch', '-30 day') AND d.day <= date(?, 'unixepoch') GROUP BY h.house_id", con, params=(end, end))
    same = peers[peers.persona == hinfo["persona"]]
    names = m.get("persona", {}).get("names", [])
    mix = m.get("persona", {}).get("house_mix", {}).get(str(h), [])
    drift = m.get("persona", {}).get("drift_js", {}).get(str(h))
    night_now = float(last30.night_kw.median()) if last30.night_kw.notna().any() else None
    night_ref = float(d.night_kw.iloc[: max(len(d) // 3, 1)].median())
    peak_share = float(np.nansum(piv.to_numpy()[:, 17:22]) / max(np.nansum(piv.to_numpy()), 1e-9))
    recs = []
    if night_now and night_ref and night_now > 1.25 * night_ref:
        recs.append({"icon": "plug", "title": "โหลดพื้นฐานกลางคืนสูงขึ้น",
                     "text": f"ช่วงตี 1-4 ใช้ไฟขั้นต่ำ {night_now*1000:.0f} W (เดิม {night_ref*1000:.0f} W) → อุปกรณ์เสื่อม/Standby เพิ่ม "
                             f"ถ้าลดกลับได้ประหยัด ≈ {(night_now-night_ref)*24*30:.0f} kWh/เดือน"})
    if peak_share > 0.3:
        recs.append({"icon": "clock", "title": "ย้ายโหลดออกจากช่วงพีค 17:00-22:00",
                     "text": f"{peak_share*100:.0f}% ของพลังงานอยู่ช่วงพีคของหมู่บ้าน — เลื่อนซักผ้า/อบผ้า/ชาร์จไปหลัง 22:00 "
                             f"ช่วยลดภาระหม้อแปลงร่วม และพร้อมสำหรับอัตรา TOU"})
    if my_kwh and len(same) > 1:
        med = float(same.kwh.median())
        if my_kwh > 1.15 * med:
            recs.append({"icon": "users", "title": "ใช้ไฟสูงกว่าบ้านที่มีพฤติกรรมแบบเดียวกัน",
                         "text": f"{my_kwh:.1f} kWh/วัน เทียบค่ากลางกลุ่ม {med:.1f} kWh/วัน (+{(my_kwh/med-1)*100:.0f}%)"})
        else:
            recs.append({"icon": "leaf", "title": "ใช้ไฟอยู่ในเกณฑ์ดีเมื่อเทียบกลุ่มเดียวกัน",
                         "text": f"{my_kwh:.1f} kWh/วัน เทียบค่ากลางกลุ่ม {med:.1f} kWh/วัน"})
    if drift is not None and drift > 0.25:
        recs.append({"icon": "shuffle", "title": "พฤติกรรมการใช้ไฟเปลี่ยนไปจากเดิม",
                     "text": f"รูปแบบรายวัน 30 วันล่าสุดต่างจากอดีต (JS distance {drift:.2f}) — อาจมีผู้อยู่อาศัย/อุปกรณ์ใหม่ → แนะนำ retrain เพื่ออัปเดต baseline (ลดการแจ้งเตือนเกินจำเป็น)"})
    co = rows(con, "SELECT type, COUNT(*) n, SUM(excess_kwh) e FROM alerts WHERE house_id=? AND status IN ('open','in_progress') GROUP BY type", (h,))
    return {"house": hinfo, "heatmap": [[f(v, 3) for v in r] for r in piv.to_numpy()],
            "weekly": {"ts": [int(x.timestamp()) for x in wk.index], "kwh": [f(v, 2) for v in wk.kwh],
                       "night_kw": [f(v, 3) for v in wk.night_kw]},
            "persona": {"name": names[hinfo["persona"]] if names and hinfo["persona"] is not None else None,
                        "mix": mix, "names": names, "drift_js": drift,
                        "centroid": list(m.get("persona", {}).get("centroids", {}).values())[hinfo["persona"]]
                        if hinfo["persona"] is not None and m.get("persona") else None},
            "peers": {"me": f(my_kwh, 2), "same": [{**r, "kwh": f(r["kwh"], 2)} for r in same.to_dict("records")],
                      "all": [{**r, "kwh": f(r["kwh"], 2)} for r in peers.to_dict("records")]},
            "month": {"kwh": f(my_kwh * 30 if my_kwh else None, 0), "thb": f(my_kwh * 30 * tariff if my_kwh else None, 0),
                      "co2": f(my_kwh * 30 * ef if my_kwh else None, 0)},
            "recommendations": recs, "open_alerts": co, "end_ts": end}


# ---------------------------------------------------------------- live inference (Input -> Inference -> Explanation)
def rescan(store: ModelStore, con, h, end):
    from .ml import anomaly as A
    from .ml.features import anomaly_features, load_hourly
    start = end - 7 * DAY
    df = pd.read_sql_query("SELECT house_id, ts, kw, kw_max, quality FROM hourly WHERE house_id=? AND ts BETWEEN ? AND ? "
                           "ORDER BY ts", con, params=(h, start - 9 * DAY, end))     # 9 extra days for lag features
    df["time"] = pd.to_datetime(df.ts, unit="s")
    df.loc[df.quality != "ok", ["kw", "kw_max"]] = np.nan
    from .ml import forecast as FC
    pred = FC.predict(store.forecast, df)
    d = df.assign(p10=pred.p10, p50=pred.p50, p90=pred.p90)
    X = anomaly_features(d, store.anomaly.profiles)
    p = store.anomaly.predict_proba(X)
    keep = (df.ts >= start).to_numpy()
    X, d, p = X[keep], d[keep], p[keep]
    thr = store.anomaly.threshold
    top = []
    for i in np.argsort(-np.nan_to_num(p, nan=-1))[:5]:
        if np.isnan(p[i]) or p[i] < thr:
            continue
        row = X.iloc[i]
        top.append({"ts": int(d.ts.iloc[i]), "prob": f(p[i]), "kw": f(d.kw.iloc[i]), "expected": f(d.p50.iloc[i]),
                    "why": {"z (เทียบปกติของบ้าน)": f(row.z, 2), "z peak": f(row.zmax, 2),
                            "residual vs forecast": f(row.r, 2), "ต่อเนื่อง 6 ชม.": f(row.r_roll6, 2)}})
    return {"ts": d.ts.tolist(), "kw": [f(v) for v in d.kw], "p10": [f(v) for v in d.p10], "p50": [f(v) for v in d.p50],
            "p90": [f(v) for v in d.p90], "prob": [f(v) for v in p], "threshold": thr, "top": top}


# ---------------------------------------------------------------- what-if (in-memory only)
def whatif(con, h, end, items, shift):
    tariff, ef = config.TARIFF_THB_PER_KWH, config.EMISSION_KG_PER_KWH
    hm = pd.read_sql_query("SELECT ts, kw FROM hourly WHERE house_id=? AND ts BETWEEN ? AND ?", con,
                           params=(h, end - 28 * DAY, end))
    base = hm.assign(hour=pd.to_datetime(hm.ts, unit="s").dt.hour).groupby("hour").kw.mean().reindex(range(24)).fillna(0).to_numpy()
    new = base.copy()
    for it in items:
        for hr in it["hours"]:
            new[hr] += it["watts"] / 1000 * it.get("duty", 1.0)
    if shift and shift.get("kw"):
        k = min(shift["kw"], new[shift["from_hour"]])
        new[shift["from_hour"]] -= k
        new[shift["to_hour"]] += k
    est = pd.read_sql_query("SELECT ts, kw FROM estate_hourly WHERE ts BETWEEN ? AND ?", con, params=(end - 28 * DAY, end))
    eprof = est.assign(hour=pd.to_datetime(est.ts, unit="s").dt.hour).groupby("hour").kw.mean().reindex(range(24)).fillna(0).to_numpy()
    eprof_new = eprof - base + new
    d_kwh = float((new - base).sum() * 30)
    cap = config.TRANSFORMER_KVA * config.POWER_FACTOR
    return {"base": [f(v) for v in base], "new": [f(v) for v in new], "estate_base": [f(v, 2) for v in eprof],
            "estate_new": [f(v, 2) for v in eprof_new], "capacity_kw": cap,
            "delta_month_kwh": round(d_kwh, 1), "delta_month_thb": round(d_kwh * tariff), "delta_month_co2": round(d_kwh * ef, 1),
            "base_month_kwh": round(float(base.sum() * 30), 1),
            "estate_peak_base": f(eprof.max(), 2), "estate_peak_new": f(eprof_new.max(), 2),
            "note": "จำลองในหน่วยความจำเท่านั้น ไม่เขียนทับข้อมูลจริง (Simulation integrity)"}
