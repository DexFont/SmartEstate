"""STEP 1 - Data pipeline: REFIT 10-min CSV -> cleaned SQLite (raw kept, quality flagged, never silently filled).

Run:  python -m backend.pipeline
"""
import json
import time

import numpy as np
import pandas as pd

from . import config, db

APP_COLS = [f"appliance{i}" for i in range(1, 10)]

CATEGORY_TH = {
    "cold": "ตู้เย็น/ตู้แช่ (Cold appliance)",
    "heat": "เครื่องใช้ความร้อนสูง (กาต้มน้ำ/ซักผ้า/อบผ้า)",
    "cycle": "เครื่องใช้ไฟฟ้าทำงานเป็นรอบ (ล้างจาน/ไมโครเวฟ)",
    "standby": "อุปกรณ์เปิดตลอด (IT/Standby)",
    "general": "อุปกรณ์ทั่วไป/บันเทิง",
    "unused": "ไม่ได้ใช้งาน/ไม่มีข้อมูล",
}


def to_epoch(idx) -> np.ndarray:
    """naive local (UK) timestamps -> int seconds; treated as 'wall clock' everywhere (UTC formatting in JS)."""
    return (pd.DatetimeIndex(idx).astype("datetime64[ns]").asi8 // 10**9).astype(np.int64)


def categorize(series: pd.Series) -> dict:
    """Signature-based appliance typing (REFIT channel names differ per house; editable in data/appliance_names.json)."""
    s = series.dropna()
    on = s[s > 20]
    duty = float(len(on) / max(len(s), 1))
    on_w = float(on.median()) if len(on) else 0.0
    if duty < 0.003 or on_w == 0:
        cat = "unused"
    elif 25 <= on_w <= 200 and 0.12 <= duty <= 0.75:
        cat = "cold"
    elif duty >= 0.5:
        cat = "standby"
    elif on_w >= 700 and duty < 0.15:
        cat = "heat"
    elif on_w >= 150 and duty < 0.12:
        cat = "cycle"
    else:
        cat = "general"
    return {"category": cat, "on_w": round(on_w, 1), "duty": round(duty, 3), "mean_w": round(float(s.mean()), 1)}


def run_lengths(values: np.ndarray) -> np.ndarray:
    """length of the run of identical consecutive values that each element belongs to (NaN breaks runs)."""
    n = len(values)
    out = np.ones(n, dtype=int)
    start = 0
    for i in range(1, n + 1):
        if i == n or not (values[i] == values[i - 1]):
            out[start:i] = i - start
            start = i
    return out


def quality_flags(kw: pd.Series, slots: pd.Series) -> pd.Series:
    q = pd.Series("ok", index=kw.index, dtype=object)
    vals = kw.round(4).to_numpy()
    rl = run_lengths(vals)
    q[(rl >= config.FLATLINE_HOURS) & (vals > 0)] = "flat"
    q[(rl >= config.ZERO_HOURS) & (vals == 0)] = "zero"
    q[slots < config.MIN_SLOTS_PER_HOUR] = "missing"
    q[kw.isna()] = "missing"
    return q


def load_house(h: int) -> pd.DataFrame:
    df = pd.read_csv(config.PROCESSED_DIR / f"house{h}_10min.csv", parse_dates=["time"]).set_index("time")
    df = df[~df.index.duplicated()].sort_index()
    cols = ["aggregate"] + APP_COLS
    df[cols] = df[cols].where((df[cols] >= 0) & (df[cols] <= config.MAX_HOUSE_W))   # sensor errors -> NaN
    return df


def build(verbose=True):
    t0 = time.time()
    if config.DB_PATH.exists():
        config.DB_PATH.unlink()
    for ext in ("-wal", "-shm"):
        p = config.DB_PATH.with_name(config.DB_PATH.name + ext)
        if p.exists():
            p.unlink()
    con = db.connect()
    db.init_schema(con)
    names = json.loads(config.APPLIANCE_NAMES.read_text(encoding="utf-8")) if config.APPLIANCE_NAMES.exists() else {}

    estate = []
    quality_report = {}
    for k, h in enumerate(config.HOUSES):
        df = load_house(h)
        ts = to_epoch(df.index)
        rows = np.column_stack([np.full(len(df), h), ts, df[["aggregate"] + APP_COLS].to_numpy(dtype=float)])
        rows = [tuple(None if (isinstance(v, float) and np.isnan(v)) else v for v in r) for r in rows.tolist()]
        rows = [(int(r[0]), int(r[1]), *r[2:]) for r in rows]
        con.executemany("INSERT INTO readings_10m VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)

        # hourly aggregate (kW)
        g = df["aggregate"].resample("1h")
        hr = pd.DataFrame({"kw": g.mean() / 1000, "kw_max": g.max() / 1000, "slots": g.count()})
        hr["quality"] = quality_flags(hr["kw"], hr["slots"])
        hr.loc[hr.quality == "missing", ["kw", "kw_max"]] = np.nan
        hts = to_epoch(hr.index)
        con.executemany(
            "INSERT INTO hourly(house_id,ts,kw,kw_max,slots,quality) VALUES (?,?,?,?,?,?)",
            [(h, int(t), None if np.isnan(a) else float(a), None if np.isnan(b) else float(b), int(s), q)
             for t, a, b, s, q in zip(hts, hr.kw, hr.kw_max, hr.slots, hr.quality)])

        # daily
        ok = hr[hr.quality == "ok"]
        d = ok.kw.resample("1D").agg(["mean", "count", "max"])
        night = ok.kw[(ok.index.hour >= 1) & (ok.index.hour <= 4)].resample("1D").min()
        d["night"] = night
        con.executemany(
            "INSERT INTO daily(house_id,day,kwh,kw_max,hours,night_kw) VALUES (?,?,?,?,?,?)",
            [(h, i.strftime("%Y-%m-%d"), None if c < 20 else float(m * 24), None if np.isnan(mx) else float(mx), int(c),
              None if np.isnan(n) else float(n)) for i, m, c, mx, n in zip(d.index, d["mean"], d["count"], d["max"], d["night"])])

        # appliances
        for i, col in enumerate(APP_COLS, start=1):
            info = categorize(df[col])
            nm = names.get(str(h), {}).get(str(i)) or f"{CATEGORY_TH[info['category']].split(' (')[0]} #{i}"
            con.execute("INSERT INTO appliances VALUES (?,?,?,?,?,?,?)",
                        (h, i, nm, info["category"], info["on_w"], info["duty"], info["mean_w"]))

        # chronological split boundaries (per house)
        n = len(hr)
        v_ts = int(hts[int(n * config.SPLIT[0])])
        t_ts = int(hts[int(n * (config.SPLIT[0] + config.SPLIT[1]))])
        cov = float((hr.quality == "ok").mean())
        zone = "ABCD"[k // 5]
        con.execute("INSERT INTO houses(house_id,code,zone,grid_r,grid_c,start_ts,end_ts,split_val_ts,split_test_ts,coverage)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (h, f"{zone}-{k % 5 + 1:02d}", zone, k // 5, k % 5, int(hts[0]), int(hts[-1]), v_ts, t_ts, cov))
        quality_report[h] = {q: int(c) for q, c in hr.quality.value_counts().items()}
        estate.append(ok.kw.rename(h))
        if verbose:
            print(f"  house {h:>2}: {len(df):>6,} x10min  {len(hr):>6,} h  ok={cov:.0%}  [{time.time() - t0:.0f}s]")

    est = pd.concat(estate, axis=1, sort=True)
    est_sum = est.sum(axis=1, min_count=1)
    con.executemany("INSERT INTO estate_hourly(ts,kw,houses) VALUES (?,?,?)",
                    [(int(t), float(v), int(c)) for t, v, c in zip(to_epoch(est.index), est_sum, est.notna().sum(axis=1))])

    # legacy rule-based log (old system) - kept for baseline comparison
    if config.LEGACY_ALERTS.exists():
        la = pd.read_csv(config.LEGACY_ALERTS, parse_dates=["time_stamp"])
        con.executemany("INSERT INTO legacy_alerts VALUES (?,?,?,?)",
                        [(int(r.house_id), int(t), float(r.power_kw), r.severity)
                         for r, t in zip(la.itertuples(), to_epoch(la.time_stamp))])

    # legacy hourly summary audit: how much of it was forward-filled (identical values for >= 24 h)?
    legacy = {}
    if config.LEGACY_HOURLY.exists():
        lh = pd.read_csv(config.LEGACY_HOURLY).sort_values(["house_id", "time_stamp"])
        rl = np.concatenate([run_lengths(g.avg_power.round(5).to_numpy()) for _, g in lh.groupby("house_id")])
        legacy = {"rows": int(len(lh)), "flat24_rows": int((rl >= 24).sum()),
                  "flat24_pct": round(float((rl >= 24).mean() * 100), 1),
                  "zero_rows": int((lh.avg_power == 0).sum()),
                  "over20kw_rows": int((lh.max_power > 20).sum())}
    config.ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (config.ARTIFACTS / "data_quality.json").write_text(json.dumps(
        {"per_house": quality_report, "legacy_hourly_audit": legacy}, indent=1), encoding="utf-8")

    con.executescript("""
      CREATE INDEX IF NOT EXISTS idx_hourly_ts ON hourly(ts);
      CREATE INDEX IF NOT EXISTS idx_daily_day ON daily(day);""")
    con.commit()
    con.close()
    if verbose:
        print(f"DB built -> {config.DB_PATH}  ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    build()
