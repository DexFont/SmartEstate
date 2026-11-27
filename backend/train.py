"""STEP 2 - Train, evaluate (vs baselines) and deploy all models; writes predictions + alerts into the DB.

Run:  python -m backend.train            (≈ 3-5 min on a laptop)
Outputs: artifacts/metrics.json (evidence shown in the Model Lab page), artifacts/models/*.joblib,
         artifacts/model_manifest.json (SHA-256 of every model file -> integrity check at load time)
"""
import hashlib
import json
import platform
import time
from datetime import datetime, timezone

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.model_selection import GroupKFold, cross_val_predict

from . import config, db
from .ml import anomaly as A
from .ml import features as F
from .ml import forecast as FC
from .ml import nilm as N
from .ml import persona as P

T0 = time.time()


def log(msg):
    print(f"[{time.time() - T0:6.1f}s] {msg}", flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def nn(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)


# =====================================================================================
def train_forecast(df, metrics):
    log("Model 3 - forecasting: fit quantile HistGB + baselines")
    fc = FC.fit(df)
    pred = FC.predict(fc, df)
    metrics["forecast"] = FC.evaluate(df, pred, fc)
    log(f"   test MAE ours={metrics['forecast']['models']['HistGB quantile (ours)']['MAE']}  "
        f"naive={metrics['forecast']['models']['Seasonal naive (same hour last week)']['MAE']}")
    return fc, pred


def train_anomaly(df, fc, metrics):
    log("Model 2 - anomaly: profiles + Isolation Forest (unsupervised, train split)")
    profiles = F.fit_profiles(df[df.split == "train"])
    X_clean, _ = A.build_features(df, fc, profiles)
    det = A.HybridDetector()
    det.fit_unsupervised(X_clean[df.split == "train"])
    det.profiles = profiles

    def scores_for(d, X):
        return {
            "Legacy static rule (peak ≥ 4.5 kW)": d.kw_max.to_numpy(),
            "Z-score vs house profile": X.z.abs().to_numpy(),
            "Isolation Forest": det.if_score(X),
            "Forecast residual (actual vs expected band)": X.r_roll3.abs().to_numpy(),
        }

    log("   validation: inject synthetic faults (seed 101) -> train meta-classifier + pick thresholds")
    dv, yv, tv, ev = A.inject(df, "val", seed=101)
    Xv, _ = A.build_features(dv, fc, profiles)
    mv = (dv.split == "val").to_numpy() & Xv.notna().all(axis=1).to_numpy()
    Mv = det.meta_X(Xv)[mv]
    groups = dv.house_id.to_numpy()[mv]
    oof = cross_val_predict(det.meta, Mv, yv[mv], groups=groups, cv=GroupKFold(n_splits=5), method="predict_proba")[:, 1]
    det.meta.fit(Mv, yv[mv])
    thresholds = {"Hybrid (IF + residual + meta-classifier)": A.best_threshold(yv[mv], oof)}
    sv = scores_for(dv, Xv)
    for name, s in sv.items():
        thresholds[name] = 4.5 if name.startswith("Legacy") else A.best_threshold(yv[mv], s[mv])
    det.threshold = thresholds["Hybrid (IF + residual + meta-classifier)"]

    log("   test: fresh injection (seed 202), evaluate every detector once")
    dt, yt, tt, et = A.inject(df, "test", seed=202)
    Xt, _ = A.build_features(dt, fc, profiles)
    mt = (dt.split == "test").to_numpy()
    st = scores_for(dt, Xt)
    st["Hybrid (IF + residual + meta-classifier)"] = det.predict_proba(Xt)
    res, curves, ev_rec = {}, {}, {}
    house = dt.house_id.to_numpy()
    for name, s in st.items():
        s_t = s[mt]
        res[name] = A.evaluate_scores(yt[mt], s_t, thresholds[name], tt[mt], house[mt])
        curves[name] = A.pr_curve_points(yt[mt], s_t)
        ev_rec[name] = A.event_recall([dict(e, rows=e["rows"]) for e in et], s, thresholds[name])
        res[name]["event_recall_by_fault"] = ev_rec[name]
        log(f"   {name:<45} PR-AUC={res[name]['PR_AUC']:.3f} F1={res[name]['F1']:.3f}")
    # one illustrative injected window for the UI
    e = next(e for e in et if e["kind"] == "stuck_on")
    lo, hi = max(e["rows"][0] - 48, 0), e["rows"][-1] + 48
    win = dt.iloc[lo:hi]
    example = {"house_id": e["house_id"], "kind": e["kind"], "ts": win.ts.tolist(),
               "injected": win.kw.round(3).where(win.kw.notna(), None).tolist(),
               "original": df.kw.iloc[lo:hi].round(3).where(df.kw.iloc[lo:hi].notna(), None).tolist(),
               "label": yt[lo:hi].tolist(),
               "score": [nn(v) for v in st["Hybrid (IF + residual + meta-classifier)"][lo:hi]],
               "threshold": det.threshold}
    from sklearn.inspection import permutation_importance
    Mt = det.meta_X(Xt)[mt & Xt.notna().all(axis=1).to_numpy()]
    yy = yt[mt & Xt.notna().all(axis=1).to_numpy()]
    sub = np.random.default_rng(0).choice(len(Mt), min(20000, len(Mt)), replace=False)
    pi = permutation_importance(det.meta, Mt.iloc[sub], yy[sub], scoring="average_precision", n_repeats=3,
                                random_state=0)
    imp = dict(zip(A.META_FEATURES, pi.importances_mean.round(4).tolist()))
    metrics["anomaly"] = {
        "protocol": "Synthetic fault injection into chronological validation (seed 101, tuning) and test (seed 202, "
                    "report) periods. Train period never injected. Meta-classifier trained with GroupKFold-by-house OOF.",
        "faults": A.FAULTS, "n_test_events": len(et), "n_val_events": len(ev),
        "test_hours": int(mt.sum()), "test_positive_hours": int(yt[mt].sum()),
        "detectors": res, "pr_curves": curves, "example": example, "feature_importance": imp}
    return det, profiles, X_clean


# =====================================================================================
def deploy_anomaly(con, df, det, X, fc_pred):
    log("   deploy: score every real hour + build alert events")
    p = det.predict_proba(X)
    df = df.assign(score=p, p10=fc_pred.p10, p50=fc_pred.p50, p90=fc_pred.p90,
                   is_anom=(np.nan_to_num(p, nan=0) >= det.threshold).astype(int))
    con.executemany("UPDATE hourly SET p10=?,p50=?,p90=?,score=?,is_anom=? WHERE house_id=? AND ts=?",
                    [(nn(a), nn(b), nn(c), nn(s), int(i), int(h), int(t)) for a, b, c, s, i, h, t in
                     zip(df.p10, df.p50, df.p90, df.score, df.is_anom, df.house_id, df.ts)])
    # estate expected load
    est = df.dropna(subset=["kw"]).groupby("ts")[["p50", "p90"]].sum()
    con.executemany("UPDATE estate_hourly SET p50=?, p90=? WHERE ts=?",
                    [(float(a), float(b), int(t)) for t, a, b in zip(est.index, est.p50, est.p90)])

    df = df.assign(z=X.z, zmax=X.zmax, r=X.r)
    ends = demo_now(con)
    alerts = []
    for h, g in df[df.is_anom == 1].groupby("house_id"):
        ts = g.ts.to_numpy()
        brk = np.where(np.diff(ts) > 3 * 3600)[0] + 1
        for seg in np.split(np.arange(len(g)), brk):
            e = g.iloc[seg]
            dur = int((e.ts.iloc[-1] - e.ts.iloc[0]) / 3600) + 1
            excess = float((e.kw - e.p50).clip(lower=0).sum())
            deficit = float((e.p50 - e.kw).clip(lower=0).sum())
            night = float(e.time.dt.hour.between(0, 5).mean())
            zmean, zmax = float(e.z.mean()), float(e.zmax.max())
            if zmean < -1.0 and deficit > excess:
                typ = "dropout"
            elif dur <= 2 and zmax > 3:
                typ = "spike"
            elif night >= 0.6:
                typ = "night"
            elif dur >= 12:
                typ = "baseload"
            else:
                typ = "stuck_on"
            if typ == "dropout":
                sev = "critical" if dur >= 6 else "warning"
            elif e.kw_max.max() >= 8 or excess >= 5:
                sev = "critical"
            elif excess >= 1:
                sev = "warning"
            else:
                sev = "info"
            alerts.append(dict(house_id=int(h), ts_start=int(e.ts.iloc[0]), ts_end=int(e.ts.iloc[-1]), type=typ,
                               severity=sev, score=float(e.score.max()), excess_kwh=round(excess if typ != "dropout"
                                                                                           else -deficit, 2),
                               detector="hybrid", explanation=explain(typ, e, dur, excess, deficit),
                               recommendation=RECO[typ], recent=e.ts.iloc[-1] >= ends - 60 * 86400))
    return alerts


def demo_now(con):
    """the simulated 'now' = latest hour when >= 90 % of houses report (same rule as the API)."""
    return con.execute("SELECT MAX(ts) FROM estate_hourly WHERE houses >= ?", (int(len(config.HOUSES) * 0.9),)).fetchone()[0]


RECO = {
    "stuck_on": "ตรวจเครื่องปรับอากาศ/ฮีตเตอร์/ปั๊มน้ำว่าตัดตามเทอร์โมสตัทหรือไม่ · ล้างฟิลเตอร์แอร์ · ตั้งเวลาปิดอัตโนมัติ",
    "spike": "ตรวจเบรกเกอร์และปลั๊กพ่วงที่ใช้โหลดสูงพร้อมกัน · หลีกเลี่ยงเปิดเครื่องทำน้ำอุ่น+เตารีด+แอร์พร้อมกัน · ถ้าเกิดซ้ำให้ช่างตรวจสายไฟ (เสี่ยงลัดวงจร/อัคคีภัย)",
    "baseload": "โหลดพื้นฐานสูงขึ้นต่อเนื่อง: ตรวจขอบยางตู้เย็น/น้ำยาแอร์รั่ว · หาอุปกรณ์ Standby · ทดสอบกระแสรั่วลงดิน (RCD)",
    "night": "มีการใช้ไฟช่วงกลางดึกผิดจากปกติของบ้านนี้: ตรวจอุปกรณ์ที่ลืมปิด หรือยืนยันผู้อยู่อาศัย (ความปลอดภัย)",
    "dropout": "ค่าที่มิเตอร์อ่านได้ต่ำกว่าที่ควรเป็นมาก: ตรวจสอบมิเตอร์/สายสื่อสาร และความเป็นไปได้ของการบายพาสมิเตอร์ (Integrity)",
    "flat": "มิเตอร์ส่งค่าเดิมซ้ำต่อเนื่อง (Stuck sensor): ตรวจการสื่อสาร/เฟิร์มแวร์ และยืนยันว่าไม่มีการปลอมแปลงข้อมูล",
    "cold_degradation": "พลังงานของตู้เย็น/ตู้แช่ (ประมาณจาก NILM) สูงกว่าปกติ: ตรวจขอบยางประตู ทำความสะอาดคอยล์ร้อน ตรวจน้ำยา",
}

TYPE_TH = {**A.FAULTS, "flat": "มิเตอร์ค้าง/ส่งค่าซ้ำ (Stuck meter / data integrity)",
           "cold_degradation": "ตู้เย็นทำงานหนักผิดปกติ (Appliance health - NILM)"}


def explain(typ, e, dur, excess, deficit):
    kw = e.kw.mean()
    exp = e.p50.mean()
    ratio = kw / max(exp, 0.01)
    t = pd.to_datetime(e.ts.iloc[0], unit="s").strftime("%d/%m/%Y %H:%M")
    if typ == "dropout":
        return (f"เริ่ม {t} นาน {dur} ชม. ค่าที่อ่านได้เฉลี่ย {kw:.2f} kW ต่ำกว่าที่โมเดลคาด ({exp:.2f} kW) "
                f"รวม {deficit:.1f} kWh ที่ 'หายไป' จากมิเตอร์")
    return (f"เริ่ม {t} นาน {dur} ชม. ใช้ไฟเฉลี่ย {kw:.2f} kW = {ratio:.1f} เท่าของที่คาดไว้ ({exp:.2f} kW) · "
            f"สูงกว่าปกติของบ้านนี้ ณ เวลาเดียวกัน {e.z.mean():.1f}σ · พีคสูงสุด {e.kw_max.max():.2f} kW · "
            f"พลังงานส่วนเกิน ≈ {excess:.1f} kWh")


def integrity_alerts(con):
    rows = pd.read_sql_query("SELECT house_id, ts, quality, kw FROM hourly WHERE quality='flat' ORDER BY house_id, ts", con)
    ends = demo_now(con)
    out = []
    for h, g in rows.groupby("house_id"):
        brk = np.where(np.diff(g.ts.to_numpy()) > 3600)[0] + 1
        for seg in np.split(np.arange(len(g)), brk):
            e = g.iloc[seg]
            dur = len(e)
            out.append(dict(house_id=int(h), ts_start=int(e.ts.iloc[0]), ts_end=int(e.ts.iloc[-1]), type="flat",
                            severity="warning" if dur >= 24 else "info", score=1.0, excess_kwh=0.0, detector="integrity-rule",
                            explanation=f"มิเตอร์ส่งค่า {e.kw.iloc[0]:.3f} kW ซ้ำกัน {dur} ชั่วโมงติดต่อกัน "
                                        f"(บ้านจริงไม่มีทางใช้ไฟคงที่ขนาดนี้) → ข้อมูลช่วงนี้ถูกตัดออกจากการเทรน",
                            recommendation=RECO["flat"], recent=e.ts.iloc[-1] >= ends - 60 * 86400))
    return out


# =====================================================================================
def train_nilm(con, metrics):
    log("Model 1 - NILM: per-house ExtraTrees disaggregation (10-min)")
    appl = pd.read_sql_query("SELECT * FROM appliances", con)
    per_house, cat_err, health = {}, {}, []
    files = {}
    base_tot = {"abs": 0.0, "y": 0.0}
    ours_tot = {"abs": 0.0, "y": 0.0}
    for h in config.HOUSES:
        df = N.load_10m(h, con)
        b = N.fit(df)
        est = N.predict(b, df)
        te = (df.split == "test").to_numpy()
        y = df[N.CH].to_numpy()
        base = df.agg_w.to_numpy()[:, None] * b["share"][None, :]
        ah = appl[appl.house_id == h].set_index("ch")
        rows = {}
        for i in range(9):
            cat = ah.loc[i + 1, "category"]
            if cat == "unused":
                continue
            s_o, s_b = N.scores(y[te, i], est[te, i]), N.scores(y[te, i], base[te, i])
            rows[i + 1] = {"name": ah.loc[i + 1, "name"], "category": cat, "ours": s_o, "baseline": s_b}
            m = ~(np.isnan(y[te, i]) | np.isnan(est[te, i]))
            ours_tot["abs"] += np.abs(est[te, i][m] - y[te, i][m]).sum()
            base_tot["abs"] += np.abs(base[te, i][m] - y[te, i][m]).sum()
            ours_tot["y"] += y[te, i][m].sum()
            base_tot["y"] += y[te, i][m].sum()
            c = cat_err.setdefault(cat, {"o": 0.0, "b": 0.0, "y": 0.0, "f1": []})
            c["o"] += np.abs(est[te, i][m] - y[te, i][m]).sum()
            c["b"] += np.abs(base[te, i][m] - y[te, i][m]).sum()
            c["y"] += y[te, i][m].sum()
            if s_o["F1_onoff"] is not None:
                c["f1"].append(s_o["F1_onoff"])
        per_house[h] = rows
        # hourly NILM estimates for the dashboard
        hrs = pd.DataFrame(est, columns=N.CH).assign(ts=(df.ts // 3600) * 3600).groupby("ts").mean()
        con.executemany("INSERT OR REPLACE INTO nilm_hourly VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        [(h, int(t), *[nn(v) for v in r]) for t, r in zip(hrs.index, hrs.to_numpy())])
        # appliance health: weekly energy of cold appliances (from NILM) vs train median
        cold = [i for i in range(9) if ah.loc[i + 1, "category"] == "cold"]
        if cold:
            wk = pd.DataFrame({"ts": df.ts, "e": np.nansum(est[:, cold], axis=1), "t": np.nansum(y[:, cold], axis=1),
                               "n": ~np.isnan(est[:, 0])})
            wk["week"] = wk.ts // (7 * 86400)
            w = wk.groupby("week").agg(e=("e", "sum"), t=("t", "sum"), n=("n", "sum"), ts=("ts", "min"))
            w = w[w.n > 0.7 * 1008]
            ref = w[w.ts < df.ts[df.split != "train"].min()].e.median()
            for wid, r in w.iterrows():
                if ref and r.e > 1.5 * ref:
                    health.append((h, int(r.ts), float(r.e / ref), float(r.t / max(w.t.median(), 1))))
        path = config.MODEL_DIR / f"nilm_h{h}.joblib"
        joblib.dump(b, path, compress=3)
        files[path.name] = path
        log(f"   house {h:>2}: " + ", ".join(f"{v['category']}:{v['ours']['EA']}" for v in rows.values()))
    ea = lambda d: round(1 - d["abs"] / (2 * max(d["y"], 1e-9)), 3)
    metrics["nilm"] = {
        "overall_EA": {"ExtraTrees window model (ours)": float(ea(ours_tot)), "Fixed-share baseline": float(ea(base_tot))},
        "by_category": {k: {"EA_ours": round(1 - v["o"] / (2 * v["y"]), 3), "EA_baseline": round(1 - v["b"] / (2 * v["y"]), 3),
                            "mean_F1_onoff": round(float(np.mean(v["f1"])), 3) if v["f1"] else None} for k, v in cat_err.items()},
        "per_house": per_house}
    log(f"   overall EA ours={metrics['nilm']['overall_EA']}")
    return files, health


def health_alerts(con, health):
    ends = demo_now(con)
    out = []
    for h, ts, ratio, true_ratio in health:
        out.append(dict(house_id=h, ts_start=ts, ts_end=ts + 7 * 86400 - 3600, type="cold_degradation",
                        severity="warning" if ratio >= 2 else "info", score=min(ratio / 3, 1), excess_kwh=0.0,
                        detector="nilm-health",
                        explanation=f"สัปดาห์นี้ตู้เย็น/ตู้แช่ใช้พลังงาน {ratio:.1f} เท่าของสัปดาห์ปกติ (ประมาณจาก NILM; "
                                    f"มิเตอร์ย่อยจริงในชุดข้อมูลยืนยัน {true_ratio:.1f} เท่าของค่ากลาง)",
                        recommendation=RECO["cold_degradation"], recent=ts >= ends - 60 * 86400))
    return out


# =====================================================================================
def train_persona(con, df, metrics):
    log("Analytics - personas (KMeans on daily load shape)")
    shape = P.daily_shapes(df)
    b = P.fit(shape)
    metrics["persona"] = P.evaluate(b, shape)
    lab = b["kmeans"].predict(shape[list(range(24))].to_numpy())
    con.executemany("UPDATE daily SET persona=? WHERE house_id=? AND day=?",
                    [(int(l), int(h), d) for l, (h, d) in zip(lab, shape.index)])
    s = pd.Series(lab, index=shape.index)
    drift = {}
    for h, g in s.groupby(level=0):
        g = g.droplevel(0).sort_index()
        con.execute("UPDATE houses SET persona=? WHERE house_id=?", (int(g.tail(90).mode().iloc[0]), int(h)))
        k = b["k"]
        recent = np.bincount(g.tail(30), minlength=k).astype(float)
        hist = np.bincount(g.iloc[:-30], minlength=k).astype(float)
        drift[int(h)] = round(P.js_distance(recent, hist), 3)
    metrics["persona"]["names"] = b["names"]
    metrics["persona"]["drift_js"] = drift
    metrics["persona"]["house_mix"] = {int(h): np.bincount(g, minlength=b["k"]).tolist() for h, g in s.groupby(level=0)}
    return b


# =====================================================================================
def main():
    config.MODEL_DIR.mkdir(parents=True, exist_ok=True)
    con = db.connect()
    metrics = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "env": {"python": platform.python_version(), "sklearn": sklearn.__version__, "pandas": pd.__version__},
               "split": {"train": config.SPLIT[0], "val": config.SPLIT[1], "test": config.SPLIT[2],
                         "method": "chronological per house"}}
    df = F.load_hourly(con)
    metrics["data"] = {"houses": len(config.HOUSES), "hours": int(len(df)), "ok_hours": int(df.kw.notna().sum()),
                       "rows_by_split": df.split.value_counts().to_dict()}
    fc, fc_pred = train_forecast(df, metrics)
    det, profiles, X = train_anomaly(df, fc, metrics)
    con.execute("DELETE FROM alerts")
    alerts = deploy_anomaly(con, df, det, X, fc_pred)
    alerts += integrity_alerts(con)
    nilm_files, health = train_nilm(con, metrics)
    alerts += health_alerts(con, health)
    persona_b = train_persona(con, df, metrics)

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    con.executemany(
        "INSERT INTO alerts(house_id,ts_start,ts_end,type,severity,score,excess_kwh,detector,explanation,recommendation,"
        "status,note,updated_by,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(a["house_id"], a["ts_start"], a["ts_end"], a["type"], a["severity"], a["score"], a["excess_kwh"], a["detector"],
          a["explanation"], a["recommendation"], "open" if a["recent"] else "archived",
          None if a["recent"] else "เหตุการณ์ย้อนหลัง (historical) - ปิดอัตโนมัติ", "system", now) for a in alerts])
    metrics["alerts"] = {"total": len(alerts),
                         "by_type": pd.Series([a["type"] for a in alerts]).value_counts().to_dict(),
                         "open": int(sum(a["recent"] for a in alerts)),
                         "type_names": TYPE_TH}
    legacy_n = con.execute("SELECT COUNT(*) FROM legacy_alerts").fetchone()[0]
    metrics["alerts"]["legacy_rule_count"] = legacy_n
    con.commit()

    files = dict(nilm_files)
    for name, obj in [("forecast.joblib", fc), ("anomaly.joblib", {"det": det}), ("persona.joblib", persona_b)]:
        p = config.MODEL_DIR / name
        joblib.dump(obj, p, compress=3)
        files[name] = p
    manifest = {"created": now, "sklearn": sklearn.__version__, "python": platform.python_version(),
                "threshold": det.threshold,
                "files": {n: {"sha256": sha256(p), "bytes": p.stat().st_size} for n, p in files.items()}}
    config.MANIFEST_FILE.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    from .services import clean_json
    metrics = clean_json(json.loads(json.dumps(metrics, default=lambda o: o.item() if hasattr(o, "item") else str(o))))
    config.METRICS_FILE.write_text(json.dumps(metrics, indent=1, allow_nan=False, ensure_ascii=False, default=lambda o: o.item()
                                              if hasattr(o, "item") else str(o)), encoding="utf-8")
    con.close()
    log(f"done: {len(alerts)} alerts, metrics -> {config.METRICS_FILE}")


if __name__ == "__main__":
    main()
