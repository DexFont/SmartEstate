"""MODEL 1 - NILM (Non-Intrusive Load Monitoring): estimate what each appliance draws from ONE whole-house meter.
Why it matters: an estate can afford one smart meter per house, not 9 plugs per house.
Approach: per-house multi-output ExtraTrees on a centred window of the aggregate signal (10-min resolution).
Baseline: 'fixed share' (each appliance = its average share of the aggregate), the standard naive NILM benchmark."""
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesRegressor

from .. import config, db

CH = [f"a{i}" for i in range(1, 10)]
ON_W = 20.0


def load_10m(house: int, con=None) -> pd.DataFrame:
    own = con is None
    con = con or db.connect()
    df = pd.read_sql_query("SELECT ts, agg_w, " + ",".join(CH) + " FROM readings_10m WHERE house_id=? ORDER BY ts",
                           con, params=(house,))
    sp = con.execute("SELECT split_val_ts, split_test_ts FROM houses WHERE house_id=?", (house,)).fetchone()
    if own:
        con.close()
    full = pd.DataFrame({"ts": np.arange(df.ts.min(), df.ts.max() + 600, 600)})
    df = full.merge(df, on="ts", how="left")              # continuous grid so shifts are real time shifts
    df["split"] = np.where(df.ts < sp[0], "train", np.where(df.ts < sp[1], "val", "test"))
    return df


def window_features(df: pd.DataFrame) -> pd.DataFrame:
    a = df.agg_w
    X = pd.DataFrame({"agg": a})
    for k in (1, 2, 3, 6):
        X[f"prev{k}"] = a.shift(k)
        X[f"next{k}"] = a.shift(-k)
    X["d_prev"] = a - a.shift(1)
    X["d_next"] = a.shift(-1) - a
    for w in (7, 13, 37):
        r = a.rolling(w, center=True, min_periods=2)
        X[f"mean{w}"] = r.mean()
        X[f"std{w}"] = r.std()
        X[f"min{w}"] = r.min()
    X["max13"] = a.rolling(13, center=True, min_periods=2).max()
    X["base_6h"] = a.rolling(37, center=True, min_periods=6).quantile(0.1)
    hour = (df.ts // 3600) % 24
    X["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    X["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    return X.fillna(-1.0)             # sentinel (works on every scikit-learn version)


def fit(df: pd.DataFrame, max_rows: int = 45000):
    X = window_features(df)
    m = (df.split == "train") & df.agg_w.notna() & df[CH].notna().all(axis=1)
    idx = df.index[m]
    if len(idx) > max_rows:
        idx = np.random.default_rng(config.SEED).choice(idx, max_rows, replace=False)
    model = ExtraTreesRegressor(n_estimators=30, min_samples_leaf=40, max_features=0.6,
                                n_jobs=-1, random_state=config.SEED)
    model.fit(X.loc[idx].to_numpy(np.float32), df.loc[idx, CH].to_numpy(np.float32))
    share = (df.loc[m, CH].sum() / max(df.loc[m, "agg_w"].sum(), 1)).to_numpy()
    return {"model": model, "share": share}


def predict(bundle, df: pd.DataFrame) -> np.ndarray:
    X = window_features(df).to_numpy(np.float32)
    est = bundle["model"].predict(X)
    est = np.clip(est, 0, None)
    agg = df.agg_w.to_numpy()
    over = est.sum(axis=1) > np.nan_to_num(agg, nan=0)            # physical constraint: parts <= whole
    est[over] *= (np.nan_to_num(agg[over], nan=0) / est[over].sum(axis=1))[:, None]
    est[np.isnan(agg)] = np.nan
    return est


def scores(y: np.ndarray, yhat: np.ndarray) -> dict:
    """MAE (W), Estimation Accuracy EA = 1 - sum|e| / (2 sum y)  [Kolter & Johnson], on/off F1."""
    m = ~(np.isnan(y) | np.isnan(yhat))
    y, yhat = y[m], yhat[m]
    mae = float(np.abs(yhat - y).mean()) if len(y) else np.nan
    ea = float(1 - np.abs(yhat - y).sum() / (2 * max(y.sum(), 1e-9)))
    on_t, on_p = y > ON_W, yhat > ON_W
    tp = (on_t & on_p).sum()
    prec = tp / max(on_p.sum(), 1)
    rec = tp / max(on_t.sum(), 1)
    f1 = float(2 * prec * rec / max(prec + rec, 1e-9))
    e_kwh = float(y.sum() / 6000)
    if e_kwh < 1.0:                       # appliance (almost) unused in this period -> EA undefined
        ea, f1 = None, None
    return {"MAE_W": round(mae, 1), "EA": None if ea is None else round(ea, 3),
            "F1_onoff": None if f1 is None else round(f1, 3), "energy_true_kwh": round(e_kwh, 2)}
