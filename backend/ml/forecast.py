"""MODEL 3 - Day-ahead load forecasting with uncertainty (quantile gradient boosting).
Used for: estate peak / transformer planning, the 'normal band' on every chart,
and as an input to the anomaly detector (actual vs expected)."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .. import config
from .features import FORECAST_FEATURES, fit_profiles, forecast_features

QUANTILES = {"p10": 0.1, "p50": 0.5, "p90": 0.9}


def _hgb(q):
    return HistGradientBoostingRegressor(
        loss="quantile", quantile=q, max_iter=300, learning_rate=0.06, max_leaf_nodes=31,
        min_samples_leaf=40, l2_regularization=1.0, categorical_features=[0], random_state=config.SEED)


def fit(df: pd.DataFrame):
    train = df[df.split == "train"]
    house_level = train.groupby("house_id").kw.mean().to_dict()
    profiles = fit_profiles(train)
    X = forecast_features(df, house_level, profiles)
    m = (df.split == "train") & df.kw.notna()
    Xtr, ytr = X[m], df.kw[m]
    # house_id as categorical needs codes 0..n-1
    hmap = {h: i for i, h in enumerate(config.HOUSES)}
    Xtr = Xtr.assign(house_id=Xtr.house_id.map(hmap))
    models = {k: _hgb(q).fit(Xtr, ytr) for k, q in QUANTILES.items()}
    ridge = make_pipeline(SimpleImputer(), StandardScaler(), Ridge(alpha=1.0)).fit(Xtr.drop(columns="house_id"), ytr)
    return {"models": models, "ridge": ridge, "house_level": house_level, "hmap": hmap, "profiles": profiles}


def predict(bundle, df: pd.DataFrame) -> pd.DataFrame:
    X = forecast_features(df, bundle["house_level"], bundle["profiles"]).assign(house_id=df.house_id.map(bundle["hmap"]))
    out = pd.DataFrame(index=df.index)
    for k, m in bundle["models"].items():
        out[k] = m.predict(X)
    out = out.clip(lower=0)
    # enforce monotone quantiles (avoid crossing)
    q = np.sort(out[["p10", "p50", "p90"]].to_numpy(), axis=1)
    out[["p10", "p50", "p90"]] = q
    out["ridge"] = np.clip(bundle["ridge"].predict(X.drop(columns="house_id")), 0, None)
    out["naive24"] = X["lag24"].values
    out["naive168"] = X["lag168"].values
    return out


def _metrics(y, yhat):
    m = ~(np.isnan(y) | np.isnan(yhat))
    e = yhat[m] - y[m]
    return {"MAE": round(float(np.abs(e).mean()), 4), "RMSE": round(float(np.sqrt((e ** 2).mean())), 4), "n": int(m.sum())}


def evaluate(df: pd.DataFrame, pred: pd.DataFrame, bundle) -> dict:
    test = (df.split == "test") & df.kw.notna() & pred.naive168.notna()
    y = df.kw[test].to_numpy()
    res = {}
    for name, col in [("Seasonal naive (same hour last week)", "naive168"), ("Naive (same hour yesterday)", "naive24"),
                      ("Ridge regression (linear)", "ridge"), ("HistGB quantile (ours)", "p50")]:
        r = _metrics(y, pred.loc[test, col].to_numpy())
        peak = test & df.time.dt.hour.between(17, 21)
        r["MAE_peak_17_21"] = _metrics(df.kw[peak].to_numpy(), pred.loc[peak, col].to_numpy())["MAE"]
        res[name] = r
    base = res["Seasonal naive (same hour last week)"]["MAE"]
    for r in res.values():
        r["skill_vs_naive_pct"] = round((1 - r["MAE"] / base) * 100, 1)
    inside = (df.kw[test] >= pred.p10[test]) & (df.kw[test] <= pred.p90[test])
    # estate-level (sum of houses) day-ahead accuracy - what the transformer sees
    t = df[test].assign(p50=pred.p50[test], nv=pred.naive168[test])
    est = t.groupby("ts")[["kw", "p50", "nv"]].sum()
    per_house = (df[test].assign(err=(pred.p50[test] - df.kw[test]).abs(), nv=(pred.naive168[test] - df.kw[test]).abs())
                 .groupby("house_id")[["err", "nv"]].mean().round(4))
    imp = _perm_importance(bundle, df, test)
    return {"models": res,
            "interval_80_coverage_pct": round(float(inside.mean() * 100), 1),
            "interval_mean_width_kw": round(float((pred.p90 - pred.p10)[test].mean()), 3),
            "estate_MAE_kw": round(float((est.p50 - est.kw).abs().mean()), 3),
            "estate_naive_MAE_kw": round(float((est.nv - est.kw).abs().mean()), 3),
            "per_house": {int(h): {"MAE": float(r.err), "naive_MAE": float(r.nv)} for h, r in per_house.iterrows()},
            "top_features": imp.sort_values(ascending=False).head(8).round(4).to_dict(),
            "sample": _sample(df, pred)}


def _perm_importance(bundle, df, test, n=15000):
    """permutation importance of the p50 model on held-out test rows (MAE increase when a feature is shuffled)."""
    from sklearn.inspection import permutation_importance
    X = forecast_features(df, bundle["house_level"], bundle["profiles"]).assign(house_id=df.house_id.map(bundle["hmap"]))
    idx = df.index[test]
    idx = np.random.default_rng(config.SEED).choice(idx, size=min(n, len(idx)), replace=False)
    r = permutation_importance(bundle["models"]["p50"], X.loc[idx], df.kw.loc[idx], n_repeats=3,
                               scoring="neg_mean_absolute_error", random_state=config.SEED)
    return pd.Series(r.importances_mean, index=FORECAST_FEATURES)


def _sample(df, pred, house=None, hours=24 * 7):
    test = df[df.split == "test"]
    h = house or int(test.house_id.value_counts().index[0])
    t = test[test.house_id == h].tail(hours)
    p = pred.loc[t.index]
    return {"house_id": h, "ts": t.ts.tolist(), "actual": t.kw.round(3).where(t.kw.notna(), None).tolist(),
            **{c: p[c].round(3).where(p[c].notna(), None).tolist() for c in ["p10", "p50", "p90", "naive168"]}}
