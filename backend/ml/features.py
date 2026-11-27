"""Feature engineering shared by training and inference (one code path -> no train/serve skew).
Leakage rules:
  * forecast features only use values >= 24 h in the past (true day-ahead setting)
  * per-house profiles (mean/std by hour) are fitted on the TRAIN split only
  * splits are chronological per house (train -> validation -> test), never shuffled
"""
import numpy as np
import pandas as pd

from .. import config, db


def load_hourly(con=None) -> pd.DataFrame:
    own = con is None
    con = con or db.connect()
    df = pd.read_sql_query(
        "SELECT h.house_id, h.ts, h.kw, h.kw_max, h.quality, s.split_val_ts, s.split_test_ts "
        "FROM hourly h JOIN houses s USING(house_id) ORDER BY h.house_id, h.ts", con)
    if own:
        con.close()
    df["time"] = pd.to_datetime(df.ts, unit="s")
    df["split"] = np.where(df.ts < df.split_val_ts, "train", np.where(df.ts < df.split_test_ts, "val", "test"))
    df.loc[df.quality != "ok", ["kw", "kw_max"]] = np.nan          # never learn from bad readings
    return df.drop(columns=["split_val_ts", "split_test_ts"])


def calendar(df: pd.DataFrame) -> pd.DataFrame:
    t = df["time"]
    out = pd.DataFrame(index=df.index)
    out["hour"] = t.dt.hour
    out["dow"] = t.dt.dayofweek
    out["weekend"] = (out.dow >= 5).astype(int)
    out["hour_sin"] = np.sin(2 * np.pi * out.hour / 24)
    out["hour_cos"] = np.cos(2 * np.pi * out.hour / 24)
    m = t.dt.month
    out["month_sin"] = np.sin(2 * np.pi * m / 12)
    out["month_cos"] = np.cos(2 * np.pi * m / 12)
    return out


FORECAST_FEATURES = ["house_id", "hour", "dow", "weekend", "hour_sin", "hour_cos", "month_sin", "month_cos",
                     "lag24", "lag48", "lag72", "lag168", "same_hour_7d", "prev_day_mean", "prev_day_max",
                     "prev_day_min", "prev_week_mean", "house_level", "prof_mu"]


def forecast_features(df: pd.DataFrame, house_level: dict, profiles: pd.DataFrame) -> pd.DataFrame:
    """df must be sorted by house, time and contain a continuous hourly index per house (pipeline guarantees)."""
    X = calendar(df)
    X["house_id"] = df.house_id.values
    g = df.groupby("house_id")["kw"]
    for L in (24, 48, 72, 168):
        X[f"lag{L}"] = g.shift(L)
    X["same_hour_7d"] = pd.concat([g.shift(24 * d) for d in range(1, 8)], axis=1).mean(axis=1)
    s24 = g.shift(24)
    gs = s24.groupby(df.house_id)
    X["prev_day_mean"] = gs.transform(lambda s: s.rolling(24, min_periods=12).mean())
    X["prev_day_max"] = gs.transform(lambda s: s.rolling(24, min_periods=12).max())
    X["prev_day_min"] = gs.transform(lambda s: s.rolling(24, min_periods=12).min())
    X["prev_week_mean"] = gs.transform(lambda s: s.rolling(168, min_periods=48).mean())
    X["house_level"] = df.house_id.map(house_level)
    # train-only typical value for this house/hour/weekend: a strong prior when recent lags are missing (data gaps)
    key = pd.DataFrame({"house_id": df.house_id.values, "hour": X.hour.values, "weekend": X.weekend.values})
    X["prof_mu"] = key.merge(profiles[["house_id", "hour", "weekend", "mu"]], on=["house_id", "hour", "weekend"],
                             how="left")["mu"].values
    return X[FORECAST_FEATURES]


def fit_profiles(train: pd.DataFrame) -> pd.DataFrame:
    """per-house typical behaviour by (hour, weekend): mean/std of kW and peak (fitted on train only)."""
    t = train.dropna(subset=["kw"]).copy()
    t["hour"] = t.time.dt.hour
    t["weekend"] = (t.time.dt.dayofweek >= 5).astype(int)
    p = t.groupby(["house_id", "hour", "weekend"]).agg(
        mu=("kw", "mean"), sd=("kw", "std"), mx_mu=("kw_max", "mean"), mx_sd=("kw_max", "std")).reset_index()
    p["sd"] = p.sd.clip(lower=0.03)
    p["mx_sd"] = p.mx_sd.clip(lower=0.05)
    return p


ANOMALY_FEATURES = ["z", "zmax", "r", "r_roll3", "r_roll6", "z_roll6", "dz", "hour_sin", "hour_cos"]


def anomaly_features(df: pd.DataFrame, profiles: pd.DataFrame) -> pd.DataFrame:
    """df needs kw, kw_max, p10, p50, p90 (forecast band). Features are house-normalised deviations."""
    c = calendar(df)
    key = pd.DataFrame({"house_id": df.house_id.values, "hour": c.hour.values, "weekend": c.weekend.values})
    m = key.merge(profiles, on=["house_id", "hour", "weekend"], how="left")
    X = pd.DataFrame(index=df.index)
    X["z"] = (df.kw.values - m.mu.values) / m.sd.values
    X["zmax"] = (df.kw_max.values - m.mx_mu.values) / m.mx_sd.values
    X["r"] = (df.kw - df.p50) / (df.p90 - df.p10 + 0.05)
    g = X.groupby(df.house_id)
    X["r_roll3"] = g["r"].transform(lambda s: s.rolling(3, min_periods=1).mean())
    X["r_roll6"] = g["r"].transform(lambda s: s.rolling(6, min_periods=2).mean())
    X["z_roll6"] = g["z"].transform(lambda s: s.rolling(6, min_periods=2).mean())
    X["dz"] = g["z"].diff()
    X["hour_sin"] = c.hour_sin
    X["hour_cos"] = c.hour_cos
    return X[ANOMALY_FEATURES]
