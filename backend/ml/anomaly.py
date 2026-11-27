"""MODEL 2 - Anomaly detection (primary task) : Hybrid = Isolation Forest + forecast-residual + meta-classifier.

Evaluation problem: real data has no anomaly labels. Solution (documented in the proposal):
Synthetic Anomaly Injection - we inject realistic, physically-motivated faults into the VALIDATION and TEST
periods (never into TRAIN), then measure precision / recall / PR-AUC per detector and per fault type.
  * the meta-classifier is trained on validation injections, thresholds are chosen on validation (out-of-fold),
  * the test set uses a different random seed and is touched once for the final report.
"""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_curve
from sklearn.model_selection import GroupKFold, cross_val_predict

from .. import config
from .features import ANOMALY_FEATURES, anomaly_features

FAULTS = {
    "stuck_on": "เครื่องใช้ไฟฟ้าค้าง/แอร์ไม่ตัด (Stuck-on load)",
    "spike": "โหลดกระชาก/เสี่ยงลัดวงจร (Overload spike)",
    "baseload": "ไฟรั่ว/อุปกรณ์เสื่อม ทำให้โหลดพื้นฐานสูงขึ้น (Baseload drift)",
    "night": "ใช้ไฟกลางดึกผิดปกติ (Unexpected night load)",
    "dropout": "ค่ามิเตอร์ต่ำผิดปกติ - สงสัยมิเตอร์ถูกดัดแปลง/บายพาส (Meter tamper)",
}
META_FEATURES = ANOMALY_FEATURES + ["if_score"]


# ----------------------------------------------------------------- injection
def inject(df: pd.DataFrame, split: str, seed: int, rate_per_hour: float = 1 / 120):
    """returns (copy of df with faults injected into `split`, label array, fault-type array, event list)."""
    rng = np.random.default_rng(seed)
    d = df.copy()
    label = np.zeros(len(d), dtype=int)
    ftype = np.array([""] * len(d), dtype=object)
    events = []
    for h, g in d[d.split == split].groupby("house_id"):
        idx = g.index.to_numpy()
        n_ev = max(2, int(len(idx) * rate_per_hour))
        base_lvl = float(np.nanmedian(g.kw)) if g.kw.notna().any() else 0.3
        for _ in range(n_ev):
            kind = rng.choice(list(FAULTS))
            dur = {"stuck_on": rng.integers(3, 11), "spike": rng.integers(1, 3), "baseload": rng.integers(24, 73),
                   "night": rng.integers(2, 5), "dropout": rng.integers(4, 13)}[kind]
            pos = rng.integers(0, len(idx) - dur)
            if kind == "night":                               # align to 00:00-04:00
                hrs = d.loc[idx, "time"].dt.hour.to_numpy()
                cands = np.where(hrs == 0)[0]
                cands = cands[cands < len(idx) - dur]
                if len(cands) == 0:
                    continue
                pos = rng.choice(cands) + rng.integers(0, 2)
            sel = idx[pos:pos + dur]
            if label[d.index.get_indexer(sel)].any() or d.loc[sel, "kw"].isna().mean() > 0.3:
                continue
            kw = d.loc[sel, "kw"]
            if kind == "stuck_on":
                add = rng.uniform(0.7, 2.0)
                d.loc[sel, "kw"] = kw + add
                d.loc[sel, "kw_max"] = d.loc[sel, "kw_max"] + add
            elif kind == "spike":
                d.loc[sel, "kw"] = kw + rng.uniform(1.5, 4.0)
                d.loc[sel, "kw_max"] = np.minimum(d.loc[sel, "kw_max"] + rng.uniform(3, 8), 20)
            elif kind == "baseload":
                add = rng.uniform(0.15, 0.4)
                d.loc[sel, "kw"] = kw + add
                d.loc[sel, "kw_max"] = d.loc[sel, "kw_max"] + add
            elif kind == "night":
                add = rng.uniform(0.5, 1.5)
                d.loc[sel, "kw"] = kw + add
                d.loc[sel, "kw_max"] = d.loc[sel, "kw_max"] + add * 1.3
            elif kind == "dropout":                           # meter reads ~10 % of real (bypass)
                d.loc[sel, "kw"] = kw * 0.1
                d.loc[sel, "kw_max"] = d.loc[sel, "kw_max"] * 0.1
            ii = d.index.get_indexer(sel)
            label[ii] = 1
            ftype[ii] = kind
            events.append({"house_id": int(h), "kind": kind, "rows": ii, "base": base_lvl})
    return d, label, ftype, events


# ----------------------------------------------------------------- detectors
class HybridDetector:
    def __init__(self):
        self.iforest = IsolationForest(n_estimators=200, max_samples=4096, contamination="auto",
                                       random_state=config.SEED)
        self.meta = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.06, max_leaf_nodes=31,
                                                   class_weight="balanced", random_state=config.SEED)
        self.threshold = 0.5
        self.profiles = None

    def fit_unsupervised(self, X_train: pd.DataFrame):
        Xc = X_train[ANOMALY_FEATURES].dropna()
        self.iforest.fit(Xc.to_numpy())
        return self

    def if_score(self, X: pd.DataFrame) -> np.ndarray:
        s = np.full(len(X), np.nan)
        ok = X[ANOMALY_FEATURES].notna().all(axis=1).to_numpy()
        if ok.any():
            s[ok] = -self.iforest.score_samples(X.loc[ok, ANOMALY_FEATURES].to_numpy())   # higher = stranger
        return s

    def meta_X(self, X: pd.DataFrame) -> pd.DataFrame:
        return X.assign(if_score=self.if_score(X))[META_FEATURES]

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        M = self.meta_X(X)
        p = self.meta.predict_proba(M)[:, 1]
        p[M["z"].isna().to_numpy()] = np.nan
        return p


def best_threshold(y, s):
    """threshold maximising F1 on (out-of-fold) validation scores."""
    m = ~np.isnan(s)
    p, r, t = precision_recall_curve(y[m], s[m])
    f1 = 2 * p * r / np.clip(p + r, 1e-9, None)
    i = int(np.nanargmax(f1[:-1]))
    return float(t[i])


def evaluate_scores(y, s, thr, ftype, house, hours_per_week=168):
    m = ~np.isnan(s)
    y, s, ftype, house = y[m], s[m], ftype[m], house[m]
    pred = s >= thr
    tp = int((pred & (y == 1)).sum())
    fp = int((pred & (y == 0)).sum())
    fn = int((~pred & (y == 1)).sum())
    prec = tp / max(tp + fp, 1)
    rec = tp / max(tp + fn, 1)
    weeks = (y == 0).sum() / hours_per_week
    per_type = {k: round(float(pred[ftype == k].mean()), 3) for k in FAULTS if (ftype == k).any()}
    return {"PR_AUC": round(float(average_precision_score(y, s)), 3), "precision": round(prec, 3),
            "recall": round(rec, 3), "F1": round(2 * prec * rec / max(prec + rec, 1e-9), 3),
            "false_alarm_hours_per_house_week": round(fp / max(weeks, 1e-9), 3),
            "recall_by_fault": per_type, "threshold": round(float(thr), 4)}


def event_recall(events, s, thr):
    out = {}
    for k in FAULTS:
        evs = [e for e in events if e["kind"] == k]
        if evs:
            hit = [np.nanmax(np.where(np.isnan(s[e["rows"]]), -np.inf, s[e["rows"]])) >= thr for e in evs]
            out[k] = round(float(np.mean(hit)), 3)
    return out


def pr_curve_points(y, s, n=60):
    m = ~np.isnan(s)
    p, r, _ = precision_recall_curve(y[m], s[m])
    idx = np.linspace(0, len(p) - 1, min(n, len(p))).astype(int)
    return {"precision": p[idx].round(4).tolist(), "recall": r[idx].round(4).tolist()}


def build_features(df: pd.DataFrame, fc_bundle, profiles) -> pd.DataFrame:
    from . import forecast
    pred = forecast.predict(fc_bundle, df)
    d = df.assign(p10=pred.p10, p50=pred.p50, p90=pred.p90)
    X = anomaly_features(d, profiles)
    return X, pred
