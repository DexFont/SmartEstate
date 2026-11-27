"""ANALYTICS - Behaviour personas (unsupervised clustering of daily load shapes) -> fair peer benchmarking,
targeted advice and 'behaviour drift' detection (a house suddenly living differently = occupancy change / fault)."""
import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import adjusted_rand_score, davies_bouldin_score, silhouette_score

from .. import config


def daily_shapes(df: pd.DataFrame) -> pd.DataFrame:
    d = df.dropna(subset=["kw"]).assign(day=lambda x: x.time.dt.strftime("%Y-%m-%d"), hour=lambda x: x.time.dt.hour)
    piv = d.pivot_table(index=["house_id", "day"], columns="hour", values="kw")
    piv = piv.dropna()                                   # complete days only
    split = d.groupby(["house_id", "day"]).split.first().reindex(piv.index)
    tot = piv.sum(axis=1)
    piv = piv[tot > 0.5]
    shape = piv.div(piv.sum(axis=1), axis=0)
    shape["split"] = split.reindex(shape.index).values
    shape["kwh"] = piv.sum(axis=1)
    return shape


def name_cluster(c: np.ndarray) -> str:
    night, morning, day, evening = c[0:6].sum(), c[6:10].sum(), c[10:17].sum(), c[17:23].sum()
    peak = int(np.argmax(c))
    if c.max() / c.mean() < 1.6:
        return "ใช้ไฟสม่ำเสมอทั้งวัน (Always-on)"
    if night > 0.3:
        return "ใช้ไฟช่วงกลางคืน-เช้ามืด (Night / off-peak)"
    if day > 0.38:
        return "อยู่บ้านกลางวัน (Daytime home)"
    if morning > 0.2 and evening > 0.3:
        return "เช้า-เย็น แบบคนทำงาน (Commuter)"
    if 17 <= peak <= 22:
        return "พีคหัวค่ำ (Evening peaker)"
    return f"พีคช่วง {peak:02d}:00 (Peak @{peak})"


def fit(shape: pd.DataFrame):
    hours = list(range(24))
    tr = shape[shape.split == "train"][hours].to_numpy()
    rng = np.random.default_rng(config.SEED)
    samp = tr[rng.choice(len(tr), min(4000, len(tr)), replace=False)]
    search = {}
    for k in range(3, 8):
        km = KMeans(n_clusters=k, n_init=10, random_state=config.SEED).fit(samp)
        search[k] = round(float(silhouette_score(samp, km.labels_)), 4)
    k_best = max(search, key=search.get)
    km = KMeans(n_clusters=k_best, n_init=20, random_state=config.SEED).fit(tr)
    names = [name_cluster(c) for c in km.cluster_centers_]
    # de-duplicate names
    seen = {}
    for i, n in enumerate(names):
        seen[n] = seen.get(n, 0) + 1
        if seen[n] > 1:
            names[i] = f"{n} #{seen[n]}"
    return {"kmeans": km, "names": names, "k_search": search, "k": k_best}


def baseline_labels(X: np.ndarray) -> np.ndarray:
    """rule baseline: segment by peak-hour bucket (night / morning / afternoon / evening)."""
    p = X.argmax(axis=1)
    return np.digitize(p, [6, 12, 17])


def evaluate(bundle, shape: pd.DataFrame) -> dict:
    hours = list(range(24))
    te = shape[shape.split == "test"][hours].to_numpy()
    rng = np.random.default_rng(config.SEED + 1)
    samp = te[rng.choice(len(te), min(4000, len(te)), replace=False)]
    lab = bundle["kmeans"].predict(samp)
    base = baseline_labels(samp)
    # stability: refit on two disjoint halves of train, compare assignments on test
    tr = shape[shape.split == "train"][hours].to_numpy()
    perm = rng.permutation(len(tr))
    a = KMeans(n_clusters=bundle["k"], n_init=10, random_state=1).fit(tr[perm[: len(tr) // 2]])
    b = KMeans(n_clusters=bundle["k"], n_init=10, random_state=2).fit(tr[perm[len(tr) // 2:]])
    return {
        "k_search_silhouette": bundle["k_search"], "k": bundle["k"],
        "kmeans": {"silhouette": round(float(silhouette_score(samp, lab)), 4),
                   "davies_bouldin": round(float(davies_bouldin_score(samp, lab)), 4),
                   "stability_ARI": round(float(adjusted_rand_score(a.predict(samp), b.predict(samp))), 4)},
        "rule_baseline": {"silhouette": round(float(silhouette_score(samp, base)), 4),
                          "davies_bouldin": round(float(davies_bouldin_score(samp, base)), 4)},
        "centroids": {bundle["names"][i]: c.round(4).tolist() for i, c in enumerate(bundle["kmeans"].cluster_centers_)},
    }


def js_distance(p: np.ndarray, q: np.ndarray) -> float:
    p = p / max(p.sum(), 1e-9)
    q = q / max(q.sum(), 1e-9)
    m = (p + q) / 2

    def kl(a, b):
        nz = a > 0
        return float((a[nz] * np.log2(a[nz] / b[nz])).sum())
    return float(np.sqrt(max(0.5 * kl(p, m) + 0.5 * kl(q, m), 0)))
