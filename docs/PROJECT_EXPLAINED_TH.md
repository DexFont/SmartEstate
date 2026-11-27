# Smart Estate AI — คำอธิบายโปรเจคฉบับละเอียด (ภาษาไทย)

> เอกสารนี้อธิบายโค้ดทั้งโปรเจค แบ่งเป็น 4 ส่วน: ภาพรวม → Tech Stack → Architecture → อธิบายโค้ดทีละบล็อก
> ระดับผู้อ่าน: นักศึกษา / นักพัฒนาทั่วไป ที่รู้ Python และ JavaScript พื้นฐาน

---

## สารบัญ
1. [ภาพรวมของโปรเจค](#1-ภาพรวมของโปรเจค-project-overview)
2. [เทคโนโลยีและเครื่องมือที่ใช้](#2-เทคโนโลยีและเครื่องมือที่ใช้-tech-stack--dependencies)
3. [โครงสร้างการทำงานของโค้ด](#3-โครงสร้างการทำงานของโค้ด-architecture--file-structure)
4. [อธิบายโค้ดแบบละเอียด](#4-อธิบายโค้ดแบบละเอียด-line-by-line-explanation)
   - 4.1 `run.py` · 4.2 `config.py` · 4.3 `db.py` · 4.4 `pipeline.py` · 4.5 `ml/features.py`
   - 4.6 `ml/forecast.py` · 4.7 `ml/anomaly.py` · 4.8 `ml/nilm.py` · 4.9 `ml/persona.py`
   - 4.10 `train.py` · 4.11 `security.py` · 4.12 `services.py` · 4.13 `app.py`
   - 4.14 Frontend (`index.html`, `app.js`, `charts.js`) · 4.15 `tests/test_system.py`

---

## 1. ภาพรวมของโปรเจค (Project Overview)

### 1.1 โปรเจคนี้คืออะไร
**Smart Estate AI** เป็นเว็บแอปสำหรับ **บริหารพลังงานไฟฟ้าของหมู่บ้านจัดสรร** (20 หลัง) ใช้ข้อมูลไฟฟ้าจริงจากชุดข้อมูล **REFIT** (บ้านในอังกฤษ ปี 2013–2015) ที่วัดทุก 10 นาที ทั้ง "มิเตอร์รวมของบ้าน" (aggregate) และ "มิเตอร์ย่อย 9 ช่อง" (เครื่องใช้ไฟฟ้าแต่ละตัว)

### 1.2 ปัญหาที่ต้องการแก้
| ปัญหา | ระบบแก้อย่างไร |
|---|---|
| ค่าไฟพุ่งโดยไม่รู้สาเหตุ | ตรวจจับการใช้ไฟผิดปกติ (Anomaly Detection) แล้วอธิบายเป็นภาษาคน |
| อุปกรณ์เสื่อมแบบเงียบ (เช่น ตู้เย็นทำงานหนัก) | NILM แยกพลังงานรายเครื่องจากมิเตอร์ตัวเดียว → แจ้งเตือนสุขภาพเครื่อง |
| มิเตอร์ค้าง / ถูกบายพาส (ขโมยไฟ) | ตรวจค่าซ้ำ (flatline) และค่าต่ำผิดปกติ (dropout/tamper) |
| หม้อแปลงร่วมของหมู่บ้านอาจรับโหลดไม่ไหว | พยากรณ์โหลดล่วงหน้า 24 ชม. + เกจเทียบพิกัด 50 kVA + จำลอง What-if |
| ซ่อมแบบตั้งรับ ไม่มี workflow | ระบบแจ้งเตือน → มอบหมายช่าง → แก้แล้ว/แจ้งเตือนผิด (feedback) |

### 1.3 Core Features
1. **โมเดล 1 – NILM** (Non-Intrusive Load Monitoring): ประมาณว่าเครื่องใช้ไฟฟ้าแต่ละตัวกินไฟเท่าไรจากมิเตอร์รวม
2. **โมเดล 2 – Hybrid Anomaly Detection** (งานหลัก): Isolation Forest + ค่าคลาดเคลื่อนจากการพยากรณ์ + Meta-classifier
3. **โมเดล 3 – Day-ahead Quantile Forecast**: พยากรณ์โหลดพร้อม "ช่วงปกติ" P10–P90
4. **Analytics – Persona (K-Means)**: จัดกลุ่มพฤติกรรมการใช้ไฟรายวัน → เทียบกับบ้านพฤติกรรมเดียวกัน + ตรวจ drift
5. **Data Quality Audit**: ตรวจข้อมูลหาย/ค่าค้าง/ค่าศูนย์ ไม่เติมค่ามั่ว
6. **Security**: JWT cookie, RBAC 3 บทบาท, CSRF, rate limit, lockout, audit log, ตรวจ SHA-256 ของไฟล์โมเดล
7. **Web Dashboard**: ผังหมู่บ้าน, กราฟ, คิวงาน, Replay เวลา, What-if, AI Model Lab, Security Center

### 1.4 Flow การทำงานตั้งแต่ต้นจนจบ
```
python run.py
   │
   ├─ STEP 1  pipeline.build()   : CSV 10 นาที → ทำความสะอาด → SQLite (+ flag คุณภาพ)
   │
   ├─ STEP 2  train.main()       : เทรน Forecast → Anomaly → สร้าง Alerts → NILM → Persona
   │                               → บันทึกโมเดล .joblib + metrics.json + SHA-256 manifest
   │
   └─ STEP 3  app (Flask)        : เปิด REST API + เสิร์ฟหน้าเว็บ
                                      │
            Browser (index.html + app.js + charts.js)
            login → เรียก /api/... → วาดกราฟ/ตาราง → ผู้ใช้กดจัดการ alert / สแกนสด / What-if
```

---

## 2. เทคโนโลยีและเครื่องมือที่ใช้ (Tech Stack & Dependencies)

| หมวด | เครื่องมือ | หน้าที่ในโปรเจคนี้ |
|---|---|---|
| ภาษา | **Python ≥ 3.9** | Backend ทั้งหมด: data pipeline, ML, API |
| ภาษา | **JavaScript (Vanilla, ES2017+)** | Frontend SPA ไม่มี framework ไม่มี build step |
| ภาษา | **HTML / CSS** | โครงหน้าเว็บ + ธีม light/dark |
| Web framework | **Flask ≥ 3.0** | สร้าง REST API (`/api/...`) และเสิร์ฟไฟล์ static |
| WSGI server | **Waitress ≥ 3.0** | รัน Flask แบบ production (multi-thread) แทน dev server |
| Data | **pandas ≥ 2.0** | อ่าน CSV, resample รายชั่วโมง/รายวัน, groupby, pivot |
| Data | **NumPy ≥ 1.24** | คำนวณเชิงตัวเลขแบบ vectorized, จัดการ NaN |
| ML | **scikit-learn ≥ 1.3** | `ExtraTreesRegressor` (NILM), `HistGradientBoostingRegressor/Classifier` (Forecast/Meta), `IsolationForest`, `KMeans`, `Ridge`, metrics ต่างๆ |
| Model I/O | **joblib** | บันทึก/โหลดโมเดลเป็นไฟล์ `.joblib` (บีบอัด) |
| Auth | **PyJWT ≥ 2.8** | สร้างและตรวจ JSON Web Token (HS256) |
| Auth | **Werkzeug** (มากับ Flask) | hash รหัสผ่านแบบ scrypt/PBKDF2 + salt |
| Database | **SQLite** (มากับ Python: `sqlite3`) | ฐานข้อมูลไฟล์เดียว ไม่ต้องติดตั้ง server |
| Chart | **charts.js (เขียนเอง)** | ไลบรารีกราฟบน `<canvas>` ไม่โหลด CDN → ใช้ได้แม้ไม่มีเน็ต |
| Test | **unittest** (มากับ Python) | 12 test ทั้ง functional และ security |
| Data source | **REFIT dataset** (CC BY 4.0) | ข้อมูลไฟฟ้า 20 บ้าน |

> **ไม่มี API ภายนอก** — ทุกอย่างทำงาน offline ได้ 100%

---

## 3. โครงสร้างการทำงานของโค้ด (Architecture & File Structure)

### 3.1 โครงสร้างไฟล์
```
SmartEstate-main/
├─ run.py                  ← จุดเริ่มโปรแกรม (orchestrator)
├─ requirements.txt
├─ backend/
│  ├─ config.py            ← ค่าคงที่ทั้งหมด + secret key
│  ├─ db.py                ← schema + ฟังก์ชันเชื่อม SQLite
│  ├─ pipeline.py          ← STEP 1: CSV → DB
│  ├─ train.py             ← STEP 2: เทรน/ประเมิน/สร้าง alert
│  ├─ security.py          ← auth, RBAC, CSRF, rate-limit, headers
│  ├─ services.py          ← query + inference สด + what-if (ใช้โดย API)
│  ├─ app.py               ← STEP 3: Flask routes
│  └─ ml/
│     ├─ features.py       ← feature engineering (ใช้ร่วม train/serve)
│     ├─ forecast.py       ← โมเดล 3
│     ├─ anomaly.py        ← โมเดล 2
│     ├─ nilm.py           ← โมเดล 1
│     └─ persona.py        ← K-Means analytics
├─ frontend/
│  ├─ index.html           ← โครงหน้า login + shell
│  ├─ css/app.css
│  └─ js/ charts.js (ไลบรารีกราฟ) · app.js (SPA logic)
├─ data/processed/house{N}_10min.csv   ← ข้อมูลหลัก
├─ data/raw/*.csv                     ← ไฟล์เก่า ใช้เป็น baseline/audit
├─ artifacts/ metrics.json, data_quality.json, models/*.joblib, model_manifest.json
├─ instance/ smart_estate.db, secret.key   ← สร้างตอนรัน (ไม่ commit)
└─ tests/test_system.py
```

### 3.2 ใครเรียกใคร (Dependency graph)
```
run.py ──► config
       ├─► pipeline.build() ──► db, config
       ├─► train.main() ──► db, ml.features, ml.forecast, ml.anomaly, ml.nilm, ml.persona, services.clean_json
       └─► app.init() + waitress.serve(app)
                 app.py ──► security (S), services (SV), db, config
                 services.ModelStore ──► โหลด forecast.joblib, anomaly.joblib (หลังตรวจ SHA-256)
                 services.rescan() ──► ml.forecast.predict + ml.features.anomaly_features
```

### 3.3 การไหลของข้อมูล (Data flow)
| ขั้น | Input | ประมวลผล | Output (เก็บที่) |
|---|---|---|---|
| pipeline | `house{N}_10min.csv` | ตัดค่าเกิน 20 kW → NaN, resample 1h, flag คุณภาพ | ตาราง `readings_10m`, `hourly`, `daily`, `appliances`, `houses`, `estate_hourly`, `legacy_alerts` + `data_quality.json` |
| forecast | `hourly` (kw) | lag features → HistGB quantile | คอลัมน์ `p10/p50/p90` ใน `hourly` และ `estate_hourly` |
| anomaly | kw + p10/p50/p90 + profiles | IF score + meta-classifier → prob | `hourly.score`, `hourly.is_anom` → รวมเป็น event → ตาราง `alerts` |
| nilm | `readings_10m` | ExtraTrees ต่อบ้าน | `nilm_hourly` + alert `cold_degradation` |
| persona | `hourly` → shape 24 มิติ/วัน | KMeans | `daily.persona`, `houses.persona`, drift ใน metrics |
| API | HTTP request + cookie | ตรวจสิทธิ์ → query/inference | JSON |
| Frontend | JSON | วาด DOM + canvas | หน้าจอผู้ใช้ |

### 3.4 ตารางในฐานข้อมูล (สรุป)
| ตาราง | เก็บอะไร | Primary key |
|---|---|---|
| `houses` | ข้อมูลบ้าน, รหัส A-01.., ตำแหน่งในผัง, จุดแบ่ง split, persona, coverage | house_id |
| `appliances` | 9 ช่องต่อบ้าน + หมวด (cold/heat/...) | (house_id, ch) |
| `readings_10m` | ค่าดิบ 10 นาที (W) | (house_id, ts) |
| `hourly` | ค่ารายชั่วโมง (kW) + quality + forecast + anomaly score | (house_id, ts) |
| `nilm_hourly` | ค่าที่ NILM ประมาณรายชั่วโมง | (house_id, ts) |
| `daily` | kWh/วัน, พีค, โหลดกลางคืน, persona | (house_id, day) |
| `estate_hourly` | โหลดรวมทั้งหมู่บ้าน + forecast | ts |
| `alerts` | การแจ้งเตือน + workflow status | id |
| `legacy_alerts` | log ระบบเก่า (rule ≥ 4.5 kW) | – |
| `users` | บัญชี, hash, role, lockout | id |
| `audit_log` | บันทึกเหตุการณ์ความปลอดภัย | id |

---

## 4. อธิบายโค้ดแบบละเอียด (Line-by-Line Explanation)

> สัญลักษณ์: `Lxx` = บรรทัดที่ xx ในไฟล์นั้น

---

### 4.1 `run.py` — จุดเริ่มต้นของทั้งระบบ

```python
import argparse, json, sys
if sys.version_info < (3, 9):
    sys.exit("ต้องใช้ Python 3.9 ขึ้นไป")
```
- `argparse` ใช้อ่าน option บน command line เช่น `--rebuild`
- เช็คเวอร์ชัน Python ก่อน เพราะโค้ดใช้ syntax/ฟีเจอร์ที่ต้องการ 3.9+ — ถ้าต่ำกว่าจะจบโปรแกรมทันทีพร้อมข้อความ

```python
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
```
- บน Windows console มัก encoding เป็น cp874/cp1252 → พิมพ์ภาษาไทยแล้ว error. บรรทัดนี้บังคับให้เป็น UTF-8; `errors="replace"` คือถ้าแสดงตัวไหนไม่ได้ให้แทนด้วย `?` แทนการ crash

```python
from backend import config  # noqa: E402
```
- import หลังโค้ดอื่น (ผิดกฎ PEP8 E402) จึงใส่ `# noqa` บอก linter ว่าตั้งใจ — ต้อง reconfigure stdout ก่อน เพราะ `config` อาจ print/สร้างไฟล์

```python
def need_training() -> bool:
    if not config.MANIFEST_FILE.exists() or not config.METRICS_FILE.exists():
        return True
    import sklearn
    m = json.loads(config.MANIFEST_FILE.read_text(encoding="utf-8"))
    if m.get("sklearn") != sklearn.__version__:
        print(...); return True
    return False
```
- ตัดสินว่าต้องเทรนใหม่ไหม: (1) ยังไม่มีไฟล์โมเดล/metrics (2) โมเดลถูกเทรนด้วย scikit-learn คนละเวอร์ชัน — **สำคัญ** เพราะไฟล์ pickle ของ sklearn ข้ามเวอร์ชันอาจโหลดไม่ได้หรือทำงานผิด

```python
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")   # flag ไม่มีค่า: มี = True
    ap.add_argument("--retrain", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
```
- กำหนด option; `action="store_true"` แปลว่าถ้าใส่ flag ค่าจะเป็น True

```python
    if a.rebuild or not config.DB_PATH.exists():
        if not any(config.PROCESSED_DIR.glob("house*_10min.csv")):
            sys.exit(...)
        from backend import pipeline
        pipeline.build()
        a.retrain = True
```
- ถ้าสั่ง rebuild หรือยังไม่มี DB → ตรวจว่ามีไฟล์ CSV ไหม → สร้าง DB → บังคับเทรนใหม่ด้วย (เพราะ DB ใหม่ alert เก่าหายหมด)
- import ไว้ในฟังก์ชัน (lazy import) เพื่อไม่ต้องโหลด pandas ถ้าไม่จำเป็น

```python
    if a.retrain or need_training():
        from backend import train
        train.main()
    from backend.app import app, init
    init()
    try:
        from waitress import serve
        serve(app, host=a.host, port=a.port, threads=8)
    except ImportError:
        app.run(host=a.host, port=a.port, debug=False, threaded=True)
```
- `init()` สร้าง schema/ผู้ใช้เริ่มต้น/โหลด META
- ใช้ **waitress** (production server) ถ้าติดตั้งไว้ ไม่งั้น fallback เป็น Flask dev server; `debug=False` สำคัญด้านความปลอดภัย (debug mode เปิด console รันโค้ดได้)

---

### 4.2 `backend/config.py` — ค่าคงที่ทั้งหมด

```python
ROOT = Path(__file__).resolve().parent.parent
```
- `__file__` = path ของ config.py → `.resolve()` ทำเป็น absolute → `.parent.parent` ขึ้นไป 2 ชั้น = โฟลเดอร์โปรเจค. ทำให้รันจากโฟลเดอร์ไหนก็หาไฟล์เจอ

```python
PROCESSED_DIR = Path(os.environ.get("SE_PROCESSED_DIR", DATA_DIR / "processed"))
DB_PATH = Path(os.environ.get("SE_DB_PATH", INSTANCE / "smart_estate.db"))
```
- `os.environ.get(KEY, default)` = อ่าน environment variable ถ้าไม่มีใช้ค่า default → เปลี่ยน path ได้โดยไม่แก้โค้ด (test ใช้ประโยชน์จากตรงนี้)

```python
HOUSES = [1, 2, ..., 13, 15, ..., 21]   # REFIT has no house 14
N_APPL = 9
SEED = 42
```
- รายชื่อบ้าน (ไม่มีบ้าน 14 ในชุดข้อมูล), จำนวนช่องเครื่องใช้ไฟฟ้า, `SEED` ทำให้การสุ่มทุกครั้งได้ผลเหมือนเดิม (reproducible)

```python
MAX_HOUSE_W = 20_000      # เกิน 20 kW = sensor error
MIN_SLOTS_PER_HOUR = 4    # ใน 1 ชม. ต้องมีอย่างน้อย 4 จาก 6 ช่อง 10 นาที
FLATLINE_HOURS = 6        # ค่าเดิมซ้ำ ≥ 6 ชม. = มิเตอร์ค้าง
ZERO_HOURS = 3            # 0 W ≥ 3 ชม. = ไฟดับ/บายพาส
SPLIT = (0.6, 0.2, 0.2)   # train/val/test ตามเวลา
```
- `20_000` คือ 20000 (underscore ช่วยอ่าน)
- เกณฑ์คุณภาพข้อมูลรวมไว้ที่เดียว → "no magic numbers"

```python
TRANSFORMER_KVA = float(os.environ.get("SE_TRANSFORMER_KVA", 50))
POWER_FACTOR = 0.9
TARIFF_THB_PER_KWH = float(os.environ.get("SE_TARIFF", 3.99))
EMISSION_KG_PER_KWH = float(os.environ.get("SE_EF", 0.4999))
TECH_VISIT_COST_THB = 500
```
- พิกัดหม้อแปลง 50 kVA × PF 0.9 = **45 kW** คือโหลดสูงสุดที่รับได้
- ค่าไฟ/หน่วย และค่าการปล่อย CO₂ ต่อ kWh ใช้คำนวณ "บาท" และ "kgCO₂e"

```python
INSTANCE.mkdir(parents=True, exist_ok=True)
_key_file = INSTANCE / "secret.key"
if os.environ.get("SE_SECRET_KEY"):
    SECRET_KEY = os.environ["SE_SECRET_KEY"]
else:
    if not _key_file.exists():
        _key_file.write_text(secrets.token_hex(32))   # 32 bytes = 256 bit
        try: os.chmod(_key_file, 0o600)               # อ่าน/เขียนได้เฉพาะเจ้าของ
        except OSError: pass                          # Windows ไม่รองรับ chmod แบบนี้
    SECRET_KEY = _key_file.read_text().strip()
```
- **SECRET_KEY** ใช้เซ็น JWT ถ้าหลุด = ปลอม token ได้ → จึงสุ่มด้วย `secrets` (cryptographically secure ต่างจาก `random`) และเก็บในไฟล์สิทธิ์ 600
- รันครั้งแรกสร้าง key; ครั้งต่อไปอ่านไฟล์เดิม → token ไม่หมดอายุทุกครั้งที่รีสตาร์ท

```python
JWT_ALG = "HS256"; JWT_TTL_MIN = 60
LOGIN_MAX_FAILS = 5; LOGIN_LOCK_MIN = 5
RATE_LIMIT_PER_MIN = 240; MAX_BODY_BYTES = 64 * 1024
COOKIE_SECURE = os.environ.get("SE_COOKIE_SECURE", "0") == "1"
```
- ค่าด้าน security: token อายุ 60 นาที, ผิด 5 ครั้งล็อก 5 นาที, 240 request/นาที/IP, body ไม่เกิน 64 KB, cookie `Secure` เปิดเมื่อใช้ HTTPS

---

### 4.3 `backend/db.py` — ชั้นเชื่อมฐานข้อมูล

```python
SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS houses(...);
...
"""
```
- `PRAGMA journal_mode=WAL` (Write-Ahead Logging) ให้ **อ่านพร้อมกับเขียนได้** → เว็บหลาย thread ไม่ล็อกกัน
- `CREATE TABLE IF NOT EXISTS` รันซ้ำได้ไม่ error (idempotent)
- `WITHOUT ROWID` = SQLite เก็บข้อมูลเรียงตาม primary key โดยตรง → ประหยัดที่และค้นตาม (house_id, ts) เร็ว เหมาะกับ time-series
- `CHECK(role IN ('admin','technician','resident'))` บังคับให้ role มีได้ 3 ค่าเท่านั้นระดับ DB
- `CREATE INDEX idx_alerts_house ON alerts(house_id, ts_start)` เร่งการค้น alert รายบ้าน

```python
def connect(readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True, check_same_thread=False)
    else:
        con = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con
```
- `mode=ro` เปิดแบบอ่านอย่างเดียว (ผ่าน URI)
- `check_same_thread=False` อนุญาตให้ใช้ connection ข้าม thread (Flask/waitress หลาย thread)
- `row_factory = sqlite3.Row` ทำให้แถวที่ได้เข้าถึงด้วยชื่อคอลัมน์ได้ เช่น `row["kw"]` และแปลงเป็น `dict(row)` ได้

```python
@contextmanager
def session():
    con = connect()
    try:
        yield con
        con.commit()
    finally:
        con.close()
```
- `@contextmanager` ทำให้ใช้กับ `with db.session() as con:` ได้
- โค้ดก่อน `yield` = ตอนเข้า `with`; หลัง `yield` = ตอนออก. ถ้าไม่มี error → `commit()`; `finally` รับประกันว่าปิด connection เสมอ แม้เกิด exception (ถ้า error จะไม่ commit = rollback อัตโนมัติ)

---

### 4.4 `backend/pipeline.py` — STEP 1: CSV → SQLite

```python
APP_COLS = [f"appliance{i}" for i in range(1, 10)]   # ["appliance1", ..., "appliance9"]
CATEGORY_TH = {"cold": "ตู้เย็น/ตู้แช่ ...", "heat": ..., ...}
```
- list comprehension สร้างชื่อคอลัมน์ 9 ช่อง; dict ชื่อหมวดภาษาไทย

```python
def to_epoch(idx) -> np.ndarray:
    return (pd.DatetimeIndex(idx).astype("datetime64[ns]").asi8 // 10**9).astype(np.int64)
```
- แปลงเวลาเป็น **Unix epoch (วินาที)**: `.asi8` ได้ค่าเป็น nanosecond (int64) → `// 10**9` หารปัดลงเป็นวินาที
- เก็บเวลาเป็นตัวเลข → เปรียบเทียบ/คำนวณง่าย ไม่มีปัญหา timezone (ถือเป็น "wall clock")

```python
def categorize(series):
    s = series.dropna()
    on = s[s > 20]                                  # ช่วงที่เครื่อง "เปิด" (> 20 W)
    duty = float(len(on) / max(len(s), 1))          # สัดส่วนเวลาที่เปิด (duty cycle)
    on_w = float(on.median()) if len(on) else 0.0   # กำลังไฟตอนเปิด (median)
    if duty < 0.003 or on_w == 0:            cat = "unused"
    elif 25 <= on_w <= 200 and 0.12 <= duty <= 0.75: cat = "cold"     # ตู้เย็น: กินไฟน้อย เปิด-ปิดเป็นรอบ
    elif duty >= 0.5:                        cat = "standby"  # เปิดเกือบตลอด
    elif on_w >= 700 and duty < 0.15:        cat = "heat"     # กำลังสูง ใช้ไม่บ่อย (กาต้มน้ำ)
    elif on_w >= 150 and duty < 0.12:        cat = "cycle"
    else:                                    cat = "general"
```
- **จำแนกประเภทเครื่องด้วย "ลายเซ็นไฟฟ้า" (signature)** เพราะชื่อช่องใน REFIT แต่ละบ้านไม่เหมือนกัน. `max(len(s),1)` กันหารด้วยศูนย์

```python
def run_lengths(values):
    n = len(values); out = np.ones(n, dtype=int); start = 0
    for i in range(1, n + 1):
        if i == n or not (values[i] == values[i - 1]):
            out[start:i] = i - start
            start = i
    return out
```
- หาว่า "แต่ละค่าอยู่ใน run ของค่าซ้ำติดกันยาวเท่าไร" เช่น `[5,5,5,2,2]` → `[3,3,3,2,2]`
- เมื่อเจอค่าเปลี่ยน (หรือถึงท้าย) เขียนความยาว run ลงทุกช่องใน run นั้น
- `not (a == b)` แทน `a != b` เพราะ **NaN == NaN เป็น False** → NaN จะตัด run เสมอ (ตั้งใจ)

```python
def quality_flags(kw, slots):
    q = pd.Series("ok", index=kw.index, dtype=object)
    vals = kw.round(4).to_numpy()
    rl = run_lengths(vals)
    q[(rl >= config.FLATLINE_HOURS) & (vals > 0)] = "flat"
    q[(rl >= config.ZERO_HOURS) & (vals == 0)] = "zero"
    q[slots < config.MIN_SLOTS_PER_HOUR] = "missing"
    q[kw.isna()] = "missing"
    return q
```
- เริ่มทุกชั่วโมง = "ok" แล้วเขียนทับตามเงื่อนไข (ลำดับสำคัญ: missing เขียนท้าย = สำคัญสุด)
- `.round(4)` กันค่าทศนิยมต่างกันเล็กน้อยจนนับเป็นคนละค่า
- `&` คือ AND แบบ element-wise ของ array (ต้องใส่วงเล็บแต่ละเงื่อนไข)

```python
def load_house(h):
    df = pd.read_csv(..., parse_dates=["time"]).set_index("time")
    df = df[~df.index.duplicated()].sort_index()
    cols = ["aggregate"] + APP_COLS
    df[cols] = df[cols].where((df[cols] >= 0) & (df[cols] <= config.MAX_HOUSE_W))
    return df
```
- `parse_dates` แปลงคอลัมน์ time เป็น datetime; `set_index` ทำให้ resample ตามเวลาได้
- `~df.index.duplicated()` = ตัดเวลาซ้ำ (`~` คือ NOT)
- `.where(cond)` = เก็บค่าที่ตรงเงื่อนไข **ที่เหลือกลายเป็น NaN** → ค่าติดลบ/เกิน 20 kW ถือว่าเสีย ไม่ลบแถว ไม่เติมค่ามั่ว

**ฟังก์ชัน `build()`** — หัวใจของ STEP 1
```python
    if config.DB_PATH.exists(): config.DB_PATH.unlink()
    for ext in ("-wal", "-shm"): ...unlink()
    con = db.connect(); db.init_schema(con)
    names = json.loads(config.APPLIANCE_NAMES.read_text(...)) if ...exists() else {}
```
- ลบ DB เก่าพร้อมไฟล์ WAL/SHM (ไฟล์ประกอบของโหมด WAL) แล้วสร้าง schema ใหม่; โหลดชื่อเครื่องที่ผู้ใช้กำหนดเอง (ถ้ามี)

```python
    for k, h in enumerate(config.HOUSES):
        df = load_house(h)
        ts = to_epoch(df.index)
        rows = np.column_stack([np.full(len(df), h), ts, df[["aggregate"] + APP_COLS].to_numpy(dtype=float)])
        rows = [tuple(None if (isinstance(v, float) and np.isnan(v)) else v for v in r) for r in rows.tolist()]
        rows = [(int(r[0]), int(r[1]), *r[2:]) for r in rows]
        con.executemany("INSERT INTO readings_10m VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
```
- `enumerate` ให้ทั้งลำดับ `k` (0..19) และเลขบ้าน `h`
- `np.column_stack` ต่อคอลัมน์: [house_id, ts, aggregate, a1..a9] = 12 คอลัมน์
- แปลง NaN → `None` เพราะ SQLite เก็บ `None` เป็น `NULL` (NaN ใน SQL ไม่มีความหมาย)
- `*r[2:]` = unpacking ใส่ค่าที่เหลือต่อท้าย tuple
- `executemany` + `?` placeholder = insert หลายแถวเร็ว และ **กัน SQL injection**

```python
        g = df["aggregate"].resample("1h")
        hr = pd.DataFrame({"kw": g.mean() / 1000, "kw_max": g.max() / 1000, "slots": g.count()})
        hr["quality"] = quality_flags(hr["kw"], hr["slots"])
        hr.loc[hr.quality == "missing", ["kw", "kw_max"]] = np.nan
```
- `resample("1h")` จัดกลุ่มข้อมูล 10 นาทีเป็นรายชั่วโมง → mean (เฉลี่ย, หาร 1000 = W→kW), max (พีค), count (มีกี่ช่องที่ไม่ใช่ NaN)
- ชั่วโมงที่ "missing" ให้ค่าเป็น NaN (มีข้อมูลน้อยเกินจะเชื่อได้)

```python
        ok = hr[hr.quality == "ok"]
        d = ok.kw.resample("1D").agg(["mean", "count", "max"])
        night = ok.kw[(ok.index.hour >= 1) & (ok.index.hour <= 4)].resample("1D").min()
        ...  None if c < 20 else float(m * 24) ...
```
- สรุปรายวันจากชั่วโมงที่ ok เท่านั้น; kWh/วัน = kW เฉลี่ย × 24 แต่ถ้าวันนั้นมีข้อมูลดี < 20 ชม. → None (ไม่น่าเชื่อถือ)
- `night` = โหลดต่ำสุดช่วงตี 1–4 = **baseload** (อุปกรณ์ที่เปิดค้างตลอด) ใช้ตรวจไฟรั่ว/standby

```python
        for i, col in enumerate(APP_COLS, start=1):
            info = categorize(df[col])
            nm = names.get(str(h), {}).get(str(i)) or f"{CATEGORY_TH[info['category']].split(' (')[0]} #{i}"
```
- ชื่อเครื่อง: ใช้ที่ผู้ใช้ตั้งใน json ถ้ามี (`or` = fallback) ไม่งั้นใช้ชื่อหมวดภาษาไทยตัดส่วนวงเล็บภาษาอังกฤษ + เลขช่อง

```python
        n = len(hr)
        v_ts = int(hts[int(n * config.SPLIT[0])])                       # เวลาที่ 60%
        t_ts = int(hts[int(n * (config.SPLIT[0] + config.SPLIT[1]))])  # เวลาที่ 80%
        zone = "ABCD"[k // 5]
        ... f"{zone}-{k % 5 + 1:02d}" ...
```
- **แบ่ง train/val/test ตามเวลา ต่อบ้าน** (ไม่สุ่ม) → กันโมเดล "เห็นอนาคต" (data leakage)
- `k // 5` = หารปัดลง → บ้าน 0–4 = A, 5–9 = B ...; `k % 5 + 1` = ลำดับในโซน; `:02d` = เติม 0 ให้ครบ 2 หลัก → "A-01"

```python
    est = pd.concat(estate, axis=1, sort=True)
    est_sum = est.sum(axis=1, min_count=1)
```
- รวมโหลดทุกบ้านต่อชั่วโมง = โหลดหมู่บ้าน; `min_count=1` ถ้าทุกบ้าน NaN ผลจะเป็น NaN (ไม่ใช่ 0 หลอกๆ); บันทึกจำนวนบ้านที่มีข้อมูล (`houses`) ด้วย

```python
    if config.LEGACY_HOURLY.exists():
        lh = pd.read_csv(...).sort_values(["house_id", "time_stamp"])
        rl = np.concatenate([run_lengths(g.avg_power.round(5).to_numpy()) for _, g in lh.groupby("house_id")])
        legacy = {"flat24_pct": round(float((rl >= 24).mean() * 100), 1), ...}
```
- **Audit ไฟล์เก่า**: นับว่ากี่ % ของแถวเป็นค่าซ้ำ ≥ 24 ชม. (ผลคือ 11.7% = ถูก forward-fill) → หลักฐานว่าทำไมไม่ใช้ไฟล์เก่าเทรน
- `(rl >= 24).mean()` ค่าเฉลี่ยของ boolean = สัดส่วนที่เป็น True

---

### 4.5 `backend/ml/features.py` — Feature Engineering (ใช้ร่วม train/serve)

> ใช้ฟังก์ชันเดียวกันทั้งตอนเทรนและตอนใช้งานจริง → ไม่มี **train/serve skew** (ฟีเจอร์ไม่ตรงกัน)

```python
def load_hourly(con=None):
    own = con is None
    con = con or db.connect()
    df = pd.read_sql_query("SELECT h.house_id, h.ts, ... FROM hourly h JOIN houses s USING(house_id) ORDER BY h.house_id, h.ts", con)
    if own: con.close()
    df["time"] = pd.to_datetime(df.ts, unit="s")
    df["split"] = np.where(df.ts < df.split_val_ts, "train", np.where(df.ts < df.split_test_ts, "val", "test"))
    df.loc[df.quality != "ok", ["kw", "kw_max"]] = np.nan
```
- `own` = ถ้าฟังก์ชันเปิด connection เอง ต้องปิดเอง (ถ้ารับมาจากข้างนอกไม่ปิด)
- `JOIN ... USING(house_id)` เอาจุดแบ่ง split ของแต่ละบ้านมาด้วย
- `np.where` ซ้อน = if/elif/else แบบ vectorized → ติดป้าย train/val/test
- ชั่วโมงที่ไม่ ok → NaN: **"never learn from bad readings"**

```python
def calendar(df):
    out["hour"] = t.dt.hour; out["dow"] = t.dt.dayofweek
    out["weekend"] = (out.dow >= 5).astype(int)
    out["hour_sin"] = np.sin(2*np.pi*out.hour/24); out["hour_cos"] = np.cos(...)
    out["month_sin"] / out["month_cos"] ...
```
- **Cyclical encoding**: ชั่วโมง 23 กับ 0 อยู่ติดกันจริง แต่ตัวเลขห่างกัน 23 → แปลงเป็นจุดบนวงกลม (sin, cos) ทำให้โมเดลรู้ว่ามันใกล้กัน

```python
def forecast_features(df, house_level, profiles):
    g = df.groupby("house_id")["kw"]
    for L in (24, 48, 72, 168):
        X[f"lag{L}"] = g.shift(L)
```
- `shift(L)` เลื่อนค่าลง L แถว = ค่าเมื่อ L ชั่วโมงก่อน (ทำใน groupby → ไม่ข้ามบ้าน)
- ใช้ lag ≥ 24 เท่านั้น เพราะโจทย์คือ **พยากรณ์ล่วงหน้า 1 วัน** (ตอนพยากรณ์ยังไม่รู้ค่า 1–23 ชม.ก่อน) → กัน leakage

```python
    X["same_hour_7d"] = pd.concat([g.shift(24 * d) for d in range(1, 8)], axis=1).mean(axis=1)
    s24 = g.shift(24); gs = s24.groupby(df.house_id)
    X["prev_day_mean"] = gs.transform(lambda s: s.rolling(24, min_periods=12).mean())
    ... prev_day_max / prev_day_min / prev_week_mean (rolling 168)
```
- `same_hour_7d` = เฉลี่ยค่าชั่วโมงเดียวกันของ 7 วันก่อน
- สถิติ rolling ทำบนค่าที่ shift 24 แล้ว → ทุกอย่างอยู่ในอดีต ≥ 24 ชม.
- `transform` คืนค่าขนาดเท่าเดิม (ต่างจาก `agg` ที่ยุบเป็นแถวเดียว); `min_periods=12` ต้องมีข้อมูลอย่างน้อย 12 ค่าถึงคำนวณ

```python
    X["house_level"] = df.house_id.map(house_level)
    key = pd.DataFrame({...})
    X["prof_mu"] = key.merge(profiles[[...,"mu"]], on=["house_id","hour","weekend"], how="left")["mu"].values
```
- `house_level` = ค่าเฉลี่ยของบ้านใน train; `prof_mu` = ค่าปกติของบ้านนี้ ชั่วโมงนี้ วันธรรมดา/หยุด → **prior** ที่ช่วยเมื่อ lag หาย (ข้อมูลขาด)
- `merge(how="left")` = left join; `.values` ใช้ตำแหน่งแทน index (กัน index ไม่ตรง)

```python
def fit_profiles(train):
    p = t.groupby(["house_id","hour","weekend"]).agg(mu=("kw","mean"), sd=("kw","std"), mx_mu=..., mx_sd=...).reset_index()
    p["sd"] = p.sd.clip(lower=0.03); p["mx_sd"] = p.mx_sd.clip(lower=0.05)
```
- "พฤติกรรมปกติ" ของแต่ละบ้าน × ชั่วโมง × วันหยุด (fit บน train เท่านั้น)
- `.clip(lower=...)` กัน sd ใกล้ 0 → ตอนหาร z-score จะไม่ระเบิดเป็นค่ามหาศาล
- `agg(ชื่อใหม่=(คอลัมน์, ฟังก์ชัน))` = named aggregation ของ pandas

```python
def anomaly_features(df, profiles):
    X["z"]    = (df.kw - mu) / sd                          # เบี่ยงจากปกติกี่ σ
    X["zmax"] = (df.kw_max - mx_mu) / mx_sd                # พีคเบี่ยงกี่ σ
    X["r"]    = (df.kw - df.p50) / (df.p90 - df.p10 + 0.05)# residual เทียบความกว้างช่วงพยากรณ์
    X["r_roll3"], X["r_roll6"], X["z_roll6"]               # ค่าเฉลี่ยเคลื่อนที่ → จับเหตุที่ "ต่อเนื่อง"
    X["dz"] = g["z"].diff()                                # การเปลี่ยนแปลงฉับพลัน
    X["hour_sin"], X["hour_cos"]
```
- ทุกฟีเจอร์ **normalize ต่อบ้าน** → บ้านใช้ไฟมาก/น้อยเปรียบเทียบด้วยสเกลเดียวกันได้
- `+ 0.05` ในตัวหารกันหารศูนย์เมื่อช่วงพยากรณ์แคบมาก

---

### 4.6 `backend/ml/forecast.py` — โมเดล 3: พยากรณ์ล่วงหน้า 24 ชม.

```python
QUANTILES = {"p10": 0.1, "p50": 0.5, "p90": 0.9}
def _hgb(q):
    return HistGradientBoostingRegressor(loss="quantile", quantile=q, max_iter=300, learning_rate=0.06,
        max_leaf_nodes=31, min_samples_leaf=40, l2_regularization=1.0, categorical_features=[0], random_state=config.SEED)
```
- **Quantile regression**: แทนที่จะทำนายค่าเฉลี่ย ให้ทำนาย "เปอร์เซ็นไทล์" → P10 (ค่าที่ 10% ของเวลาจะต่ำกว่า), P50 (ค่ากลาง), P90 → ได้ **ช่วงความไม่แน่นอน 80%**
- HistGradientBoosting = boosting บนต้นไม้แบบแบ่ง bin (เร็วมาก รองรับ NaN ในตัว)
- `categorical_features=[0]` บอกว่าคอลัมน์ 0 (`house_id`) เป็นหมวดหมู่ ไม่ใช่ตัวเลขต่อเนื่อง
- `min_samples_leaf`, `l2_regularization` ลด overfitting

```python
def fit(df):
    train = df[df.split == "train"]
    house_level = train.groupby("house_id").kw.mean().to_dict()
    profiles = fit_profiles(train)
    X = forecast_features(df, house_level, profiles)
    m = (df.split == "train") & df.kw.notna()
    hmap = {h: i for i, h in enumerate(config.HOUSES)}
    Xtr = Xtr.assign(house_id=Xtr.house_id.map(hmap))
    models = {k: _hgb(q).fit(Xtr, ytr) for k, q in QUANTILES.items()}
    ridge = make_pipeline(SimpleImputer(), StandardScaler(), Ridge(alpha=1.0)).fit(Xtr.drop(columns="house_id"), ytr)
```
- สร้างฟีเจอร์ทั้ง df (เพราะ lag ต้องดูแถวก่อนหน้า) แต่เทรนเฉพาะแถว train ที่มีค่า y
- `hmap` แปลงเลขบ้าน 1..21 เป็น 0..19 (categorical ใน HistGB ต้องเป็นรหัส 0..n-1)
- dict comprehension เทรน 3 โมเดล (p10/p50/p90)
- **Ridge** = baseline เชิงเส้น; `make_pipeline` ต่อขั้นตอน: เติม NaN ด้วยค่าเฉลี่ย → standardize → Ridge (Ridge รับ NaN ไม่ได้)

```python
def predict(bundle, df):
    ...
    out = out.clip(lower=0)
    q = np.sort(out[["p10","p50","p90"]].to_numpy(), axis=1)
    out[["p10","p50","p90"]] = q
    out["naive24"] = X["lag24"].values; out["naive168"] = X["lag168"].values
```
- `clip(lower=0)` ไฟฟ้าติดลบไม่ได้
- **Quantile crossing**: 3 โมเดลเทรนแยกกัน บางทีได้ p10 > p50 → `np.sort` ตามแถวบังคับให้ p10 ≤ p50 ≤ p90
- naive baselines: "เท่าเมื่อวาน" และ "เท่าสัปดาห์ก่อน"

```python
def evaluate(df, pred, bundle):
    test = (df.split == "test") & df.kw.notna() & pred.naive168.notna()
    for name, col in [...]:
        r = _metrics(y, pred.loc[test, col].to_numpy())
        peak = test & df.time.dt.hour.between(17, 21)
        r["MAE_peak_17_21"] = ...
    for r in res.values(): r["skill_vs_naive_pct"] = round((1 - r["MAE"]/base)*100, 1)
    inside = (df.kw[test] >= pred.p10[test]) & (df.kw[test] <= pred.p90[test])
```
- เทียบทุกโมเดลบน **ชุด test เดียวกัน** (ต้องมี naive168 ด้วย ให้ยุติธรรม)
- MAE (ผิดเฉลี่ยกี่ kW), RMSE, MAE ช่วงพีค 17–21 น. (สำคัญต่อหม้อแปลง)
- **skill** = ลด error กี่ % เทียบ seasonal naive
- **coverage**: % ของค่าจริงที่ตกในช่วง P10–P90 (ควรใกล้ 80%)
- `estate_MAE_kw` วัดความแม่นของโหลดรวมทั้งหมู่บ้าน

```python
def _perm_importance(bundle, df, test, n=15000):
    r = permutation_importance(bundle["models"]["p50"], X.loc[idx], df.kw.loc[idx], n_repeats=3,
                               scoring="neg_mean_absolute_error", random_state=config.SEED)
```
- **Permutation importance**: สลับค่าฟีเจอร์ทีละตัวแบบสุ่ม แล้วดูว่า error เพิ่มเท่าไร → ฟีเจอร์ไหนสำคัญ (XAI). สุ่มมา 15,000 แถวเพื่อให้เร็ว

`_sample()` ดึงตัวอย่าง 7 วันสุดท้ายของบ้านที่มีข้อมูล test มากที่สุด ไปแสดงในหน้า Model Lab (`.where(notna, None)` แปลง NaN → null ใน JSON)

---

### 4.7 `backend/ml/anomaly.py` — โมเดล 2: Hybrid Anomaly Detection

**ปัญหา:** ข้อมูลจริงไม่มี label ว่าชั่วโมงไหนผิดปกติ → วัดผลไม่ได้
**ทางแก้:** **Synthetic Fault Injection** — ฉีดเหตุผิดปกติจำลองที่สมจริงลงในช่วง val/test (ไม่แตะ train) แล้ววัดว่าโมเดลจับได้ไหม

```python
FAULTS = {"stuck_on": ..., "spike": ..., "baseload": ..., "night": ..., "dropout": ...}
META_FEATURES = ANOMALY_FEATURES + ["if_score"]
```
- 5 ประเภทเหตุ; ฟีเจอร์ของ meta-classifier = ฟีเจอร์ anomaly + คะแนน Isolation Forest

```python
def inject(df, split, seed, rate_per_hour=1/120):
    rng = np.random.default_rng(seed)
    d = df.copy(); label = np.zeros(len(d), dtype=int); ftype = np.array([""]*len(d), dtype=object)
    for h, g in d[d.split == split].groupby("house_id"):
        idx = g.index.to_numpy()
        n_ev = max(2, int(len(idx) * rate_per_hour))       # ~1 เหตุ ต่อ 120 ชม. (อย่างน้อย 2)
        for _ in range(n_ev):
            kind = rng.choice(list(FAULTS))
            dur = {"stuck_on": rng.integers(3, 11), ...}[kind]   # ความยาวเหตุตามประเภท
            pos = rng.integers(0, len(idx) - dur)
```
- `default_rng(seed)` = ตัวสุ่มสมัยใหม่ของ NumPy; seed ต่างกัน (101 val / 202 test) → เหตุไม่ซ้ำกัน กันโมเดล "จำ"
- `df.copy()` ไม่แก้ข้อมูลต้นฉบับ
- dict + `[kind]` = เลือกค่าตามประเภทแบบกระชับ (แทน if/elif)

```python
            if kind == "night":
                hrs = d.loc[idx, "time"].dt.hour.to_numpy()
                cands = np.where(hrs == 0)[0]; cands = cands[cands < len(idx) - dur]
                if len(cands) == 0: continue
                pos = rng.choice(cands) + rng.integers(0, 2)
            sel = idx[pos:pos + dur]
            if label[d.index.get_indexer(sel)].any() or d.loc[sel, "kw"].isna().mean() > 0.3:
                continue
```
- เหตุ "night" ต้องเริ่มเที่ยงคืน–ตี 1
- ข้ามถ้าทับเหตุเดิม หรือช่วงนั้นข้อมูลหาย > 30% (ฉีดลงช่องว่างไม่มีความหมาย)
- `get_indexer` แปลง label ของ index → ตำแหน่ง (0..n-1) ใน array

```python
            if kind == "stuck_on":  add = U(0.7, 2.0); kw += add; kw_max += add      # แอร์ไม่ตัด
            elif kind == "spike":   kw += U(1.5, 4); kw_max = min(kw_max + U(3,8), 20) # กระชาก
            elif kind == "baseload":add = U(0.15,0.4) นาน 1–3 วัน                       # ไฟรั่ว
            elif kind == "night":   add = U(0.5,1.5); kw_max += add*1.3                 # ใช้ไฟกลางดึก
            elif kind == "dropout": kw *= 0.1; kw_max *= 0.1                            # มิเตอร์อ่านได้แค่ 10%
            label[ii] = 1; ftype[ii] = kind; events.append({...})
```
- แต่ละเหตุออกแบบจาก "ฟิสิกส์จริง" ของความผิดปกติ (มีขนาดและความยาวสมเหตุสมผล)

```python
class HybridDetector:
    def __init__(self):
        self.iforest = IsolationForest(n_estimators=200, max_samples=4096, contamination="auto", random_state=...)
        self.meta = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.06, max_leaf_nodes=31,
                                                   class_weight="balanced", random_state=...)
        self.threshold = 0.5; self.profiles = None
```
- **ชั้น 1 – Isolation Forest** (unsupervised): จุดที่ "แยกออกได้ด้วยการตัดน้อยครั้ง" = ผิดปกติ ไม่ต้องใช้ label
- **ชั้น 3 – Meta-classifier** (supervised): เรียนจากเหตุจำลองใน validation ว่าอะไรคือผิดปกติ; `class_weight="balanced"` ชดเชยข้อมูลไม่สมดุล (ผิดปกติน้อยมาก)
- (ชั้น 2 – residual จาก forecast อยู่ในฟีเจอร์ `r`, `r_roll3`, `r_roll6`)

```python
    def fit_unsupervised(self, X_train):
        Xc = X_train[ANOMALY_FEATURES].dropna(); self.iforest.fit(Xc.to_numpy()); return self
    def if_score(self, X):
        s = np.full(len(X), np.nan)
        ok = X[ANOMALY_FEATURES].notna().all(axis=1).to_numpy()
        if ok.any(): s[ok] = -self.iforest.score_samples(X.loc[ok, ANOMALY_FEATURES].to_numpy())
        return s
```
- `score_samples` คืนค่ายิ่งต่ำยิ่งผิดปกติ → ใส่ `-` กลับด้านให้ "ยิ่งสูงยิ่งแปลก"
- คำนวณเฉพาะแถวที่ฟีเจอร์ครบ แถวอื่นเป็น NaN
- `return self` ให้เรียกต่อกันได้ (method chaining)

```python
    def meta_X(self, X): return X.assign(if_score=self.if_score(X))[META_FEATURES]
    def predict_proba(self, X):
        M = self.meta_X(X); p = self.meta.predict_proba(M)[:, 1]
        p[M["z"].isna().to_numpy()] = np.nan
        return p
```
- `predict_proba` คืน [P(ปกติ), P(ผิดปกติ)] → `[:, 1]` เอาคอลัมน์ผิดปกติ
- ชั่วโมงที่ไม่มีข้อมูล (z เป็น NaN) → ไม่ให้คะแนน (ไม่เดา)

```python
def best_threshold(y, s):
    p, r, t = precision_recall_curve(y[m], s[m])
    f1 = 2*p*r / np.clip(p + r, 1e-9, None)
    i = int(np.nanargmax(f1[:-1])); return float(t[i])
```
- ไล่ทุก threshold ที่เป็นไปได้ → เลือกตัวที่ F1 สูงสุด. `f1[:-1]` เพราะ sklearn คืน p, r ยาวกว่า t อยู่ 1 ตัว

```python
def evaluate_scores(y, s, thr, ftype, house, hours_per_week=168):
    pred = s >= thr; tp, fp, fn = ...
    weeks = (y == 0).sum() / hours_per_week
    return {"PR_AUC": average_precision_score(y, s), "precision", "recall", "F1",
            "false_alarm_hours_per_house_week": fp / weeks, "recall_by_fault": ...}
```
- **PR-AUC** เหมาะกับข้อมูลไม่สมดุลมากกว่า accuracy/ROC-AUC
- **false alarm ต่อสัปดาห์** = metric ที่ผูกกับต้นทุนจริง (ค่าช่างวิ่งไปดูฟรี)

```python
def event_recall(events, s, thr):
    hit = [np.nanmax(np.where(np.isnan(s[e["rows"]]), -np.inf, s[e["rows"]])) >= thr for e in evs]
```
- ระดับ "เหตุการณ์": ถ้าชั่วโมงไหนก็ได้ในเหตุมีคะแนน ≥ threshold นับว่าจับได้ (แทน NaN ด้วย -∞ เพื่อไม่ให้ max พัง)

`pr_curve_points` สุ่มจุด 60 จุดจาก PR curve ส่งไปวาดกราฟ; `build_features` = เรียก forecast → เติม p10/p50/p90 → สร้าง anomaly features

---

### 4.8 `backend/ml/nilm.py` — โมเดล 1: แยกพลังงานรายเครื่อง

```python
def load_10m(house, con=None):
    df = pd.read_sql_query("SELECT ts, agg_w, a1..a9 FROM readings_10m WHERE house_id=? ORDER BY ts", con, params=(house,))
    full = pd.DataFrame({"ts": np.arange(df.ts.min(), df.ts.max() + 600, 600)})
    df = full.merge(df, on="ts", how="left")
```
- สร้าง "ตารางเวลาต่อเนื่อง" ทุก 600 วินาที แล้ว left join → ช่วงข้อมูลหายจะเป็น NaN แทนที่จะหายแถว → `shift(1)` = 10 นาทีก่อนจริงๆ

```python
def window_features(df):
    a = df.agg_w
    for k in (1, 2, 3, 6): X[f"prev{k}"] = a.shift(k); X[f"next{k}"] = a.shift(-k)
    X["d_prev"] = a - a.shift(1); X["d_next"] = a.shift(-1) - a
    for w in (7, 13, 37):
        r = a.rolling(w, center=True, min_periods=2)
        X[f"mean{w}"], X[f"std{w}"], X[f"min{w}"] = r.mean(), r.std(), r.min()
    X["max13"] = ...; X["base_6h"] = a.rolling(37, center=True, min_periods=6).quantile(0.1)
    ...hour_sin/cos
    return X.fillna(-1.0)
```
- ดูค่าก่อนและ**หลัง** (`shift(-k)`) เพราะ NILM ทำย้อนหลังได้ (ไม่ใช่ real-time) → จับ "ขอบขาขึ้น/ลง" ตอนเครื่องเปิด/ปิด
- `center=True` = หน้าต่างอยู่ตรงกลางจุดปัจจุบัน (37 ช่อง × 10 นาที ≈ 6 ชม.)
- `base_6h` = เปอร์เซ็นไทล์ 10 ของ 6 ชม. ≈ baseload
- `fillna(-1.0)` sentinel แทน NaN (ExtraTrees เวอร์ชันเก่ารับ NaN ไม่ได้)

```python
def fit(df, max_rows=45000):
    m = (df.split == "train") & df.agg_w.notna() & df[CH].notna().all(axis=1)
    if len(idx) > max_rows: idx = rng.choice(idx, max_rows, replace=False)
    model = ExtraTreesRegressor(n_estimators=30, min_samples_leaf=40, max_features=0.6, n_jobs=-1, ...)
    model.fit(X.loc[idx].to_numpy(np.float32), df.loc[idx, CH].to_numpy(np.float32))
    share = (df.loc[m, CH].sum() / max(df.loc[m, "agg_w"].sum(), 1)).to_numpy()
```
- **ExtraTrees multi-output**: โมเดลเดียวทำนาย y 9 ค่าพร้อมกัน (9 เครื่อง)
- สุ่มแถวไม่เกิน 45,000 เพื่อความเร็ว; `float32` ประหยัด RAM; `n_jobs=-1` ใช้ทุก CPU core
- `share` = สัดส่วนเฉลี่ยของแต่ละเครื่อง → ใช้เป็น **baseline "fixed share"**

```python
def predict(bundle, df):
    est = np.clip(bundle["model"].predict(X), 0, None)
    agg = df.agg_w.to_numpy()
    over = est.sum(axis=1) > np.nan_to_num(agg, nan=0)
    est[over] *= (np.nan_to_num(agg[over], nan=0) / est[over].sum(axis=1))[:, None]
    est[np.isnan(agg)] = np.nan
```
- **ข้อจำกัดทางฟิสิกส์**: ผลรวมรายเครื่องต้อง ≤ มิเตอร์รวม → ถ้าเกิน ย่อทุกเครื่องตามสัดส่วน
- `[:, None]` เพิ่มมิติให้เป็นคอลัมน์ เพื่อ **broadcasting** คูณทุกเครื่องในแถวด้วยตัวคูณเดียวกัน

```python
def scores(y, yhat):
    ea = 1 - np.abs(yhat - y).sum() / (2 * max(y.sum(), 1e-9))
    on_t, on_p = y > ON_W, yhat > ON_W  → F1 on/off
    e_kwh = y.sum() / 6000
    if e_kwh < 1.0: ea, f1 = None, None
```
- **Estimation Accuracy (EA)** ของ Kolter & Johnson: 1 = สมบูรณ์, 0 = แย่
- `/6000`: ค่า W ทุก 10 นาที → W×(1/6 ชม.) / 1000 = kWh ⇒ หาร 6000
- เครื่องที่แทบไม่ใช้ (< 1 kWh) ไม่คิด EA (ไม่มีความหมาย)

---

### 4.9 `backend/ml/persona.py` — จัดกลุ่มพฤติกรรม

```python
def daily_shapes(df):
    piv = d.pivot_table(index=["house_id","day"], columns="hour", values="kw").dropna()
    piv = piv[tot > 0.5]
    shape = piv.div(piv.sum(axis=1), axis=0)
```
- แปลงเป็น 1 แถว/วัน × 24 คอลัมน์ (ชั่วโมง); เอาเฉพาะวันที่ครบ 24 ชม.
- **normalize ให้ผลรวม = 1** → เปรียบเทียบ "รูปร่าง" การใช้ไฟ ไม่ใช่ปริมาณ (บ้านใหญ่/เล็กเทียบกันได้)

```python
def name_cluster(c):
    night, morning, day, evening = c[0:6].sum(), c[6:10].sum(), c[10:17].sum(), c[17:23].sum()
    if c.max()/c.mean() < 1.6: return "ใช้ไฟสม่ำเสมอทั้งวัน (Always-on)"
    if night > 0.3: ...  if day > 0.38: ...  if morning > 0.2 and evening > 0.3: "Commuter" ...
```
- ตั้งชื่อกลุ่มอัตโนมัติจาก centroid ด้วยกฎที่อ่านเข้าใจได้

```python
def fit(shape):
    for k in range(3, 8):
        km = KMeans(n_clusters=k, n_init=10, random_state=SEED).fit(samp)
        search[k] = silhouette_score(samp, km.labels_)
    k_best = max(search, key=search.get)
    km = KMeans(n_clusters=k_best, n_init=20, ...).fit(tr)
```
- ลอง k = 3..7 เลือกตัวที่ **silhouette** สูงสุด (วัดว่ากลุ่มแยกกันดีแค่ไหน −1..1)
- `max(dict, key=dict.get)` = หา key ที่ value สูงสุด
- ชื่อซ้ำเติม `#2`, `#3`

```python
def evaluate(bundle, shape):
    ... silhouette, davies_bouldin (ยิ่งต่ำยิ่งดี)
    a = KMeans(...).fit(train ครึ่งแรก); b = KMeans(...).fit(train ครึ่งหลัง)
    "stability_ARI": adjusted_rand_score(a.predict(samp), b.predict(samp))
```
- เทียบกับ rule baseline (`baseline_labels` แบ่งตามชั่วโมงพีคด้วย `np.digitize`)
- **Stability**: เทรน 2 โมเดลจากข้อมูลคนละครึ่ง ถ้าจัดกลุ่มเหมือนกัน (ARI ใกล้ 1) = กลุ่มมีอยู่จริง ไม่ใช่บังเอิญ

```python
def js_distance(p, q):
    m = (p+q)/2
    def kl(a, b): nz = a > 0; return (a[nz]*np.log2(a[nz]/b[nz])).sum()
    return sqrt(0.5*kl(p,m) + 0.5*kl(q,m))
```
- **Jensen-Shannon distance** วัดความต่างของการกระจาย persona "30 วันล่าสุด" vs "อดีต" (0 = เหมือน, 1 = ต่างสุด) → behaviour drift
- `nz = a > 0` ข้ามค่า 0 เพราะ log(0) = −∞

---

### 4.10 `backend/train.py` — STEP 2: เทรน + ประเมิน + Deploy

```python
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()
```
- อ่านไฟล์ทีละ 1 MB (`1 << 20` = 2²⁰) ไม่โหลดทั้งไฟล์เข้า RAM
- `iter(callable, sentinel)` = เรียกฟังก์ชันซ้ำจนได้ค่า `b""` (EOF)

```python
def nn(v): return None if v is None or (isinstance(v, float) and np.isnan(v)) else float(v)
```
- แปลง NaN → None ก่อนเขียน DB

**`train_forecast`**: `FC.fit` → `FC.predict` → `FC.evaluate` เก็บผลใน `metrics["forecast"]`

**`train_anomaly`** — ขั้นตอนสำคัญที่สุด
```python
    profiles = F.fit_profiles(df[df.split == "train"])
    X_clean, _ = A.build_features(df, fc, profiles)
    det = A.HybridDetector(); det.fit_unsupervised(X_clean[df.split == "train"])
```
1. Fit โปรไฟล์ปกติและ Isolation Forest จาก **train (ข้อมูลจริง ไม่ฉีด)**

```python
    def scores_for(d, X):
        return {"Legacy static rule (peak ≥ 4.5 kW)": d.kw_max, "Z-score vs house profile": |z|,
                "Isolation Forest": det.if_score(X), "Forecast residual": |r_roll3|}
```
2. นิยาม 4 baseline ไว้เทียบ

```python
    dv, yv, tv, ev = A.inject(df, "val", seed=101)
    Xv, _ = A.build_features(dv, fc, profiles)
    mv = (dv.split == "val") & Xv.notna().all(axis=1)
    Mv = det.meta_X(Xv)[mv]; groups = dv.house_id[mv]
    oof = cross_val_predict(det.meta, Mv, yv[mv], groups=groups, cv=GroupKFold(n_splits=5), method="predict_proba")[:, 1]
    det.meta.fit(Mv, yv[mv])
    thresholds = {"Hybrid ...": A.best_threshold(yv[mv], oof)}
```
3. ฉีดเหตุลง val → สร้างฟีเจอร์จากข้อมูลที่ถูกฉีด
4. **Out-of-fold (OOF)** ด้วย `GroupKFold` แบ่งตาม **บ้าน** → คะแนนแต่ละแถวได้จากโมเดลที่ไม่เคยเห็นบ้านนั้น → เลือก threshold ได้โดยไม่ลำเอียง (ถ้าใช้คะแนนจากโมเดลที่เห็นข้อมูลนั้นแล้ว จะดูดีเกินจริง)
5. เทรน meta ตัวจริงบน val ทั้งหมด; threshold ของ legacy คงที่ 4.5 kW

```python
    dt, yt, tt, et = A.inject(df, "test", seed=202)
    ... st["Hybrid ..."] = det.predict_proba(Xt)
    for name, s in st.items(): res[name] = A.evaluate_scores(...); curves[...]; ev_rec[...]
```
6. ฉีดเหตุชุดใหม่ลง test (seed ต่าง) → **ประเมินทุกตัวครั้งเดียว** (test touched once)
7. เก็บตัวอย่างเหตุ `stuck_on` หนึ่งเหตุ (±48 ชม.) ไว้แสดงในหน้าเว็บ
8. permutation importance ของ meta-classifier (scoring = average_precision)

**`deploy_anomaly`** — ใช้งานโมเดลกับข้อมูลจริง แล้วสร้าง alerts
```python
    p = det.predict_proba(X)
    df = df.assign(score=p, p10=..., is_anom=(np.nan_to_num(p, nan=0) >= det.threshold).astype(int))
    con.executemany("UPDATE hourly SET p10=?,...,is_anom=? WHERE house_id=? AND ts=?", ...)
```
- ให้คะแนนทุกชั่วโมงจริง และบันทึกกลับ DB

```python
    for h, g in df[df.is_anom == 1].groupby("house_id"):
        ts = g.ts.to_numpy()
        brk = np.where(np.diff(ts) > 3 * 3600)[0] + 1
        for seg in np.split(np.arange(len(g)), brk):
```
- **รวมชั่วโมงผิดปกติเป็น "เหตุการณ์"**: ถ้าห่างกัน > 3 ชม. ถือเป็นเหตุใหม่. `np.diff` หาระยะห่าง → `np.where` หาตำแหน่งที่ขาด → `np.split` ตัดเป็นช่วง

```python
            excess = (e.kw - e.p50).clip(lower=0).sum()   # kWh ที่ใช้เกินที่คาด
            deficit = (e.p50 - e.kw).clip(lower=0).sum()  # kWh ที่ "หาย"
            night = e.time.dt.hour.between(0, 5).mean()
            if zmean < -1.0 and deficit > excess: typ = "dropout"
            elif dur <= 2 and zmax > 3:            typ = "spike"
            elif night >= 0.6:                     typ = "night"
            elif dur >= 12:                        typ = "baseload"
            else:                                  typ = "stuck_on"
```
- โมเดลบอกแค่ "ผิดปกติ" → ใช้กฎจำแนก **ประเภทเหตุ** จากลักษณะ (ต่ำกว่าคาด/สั้นและพีคสูง/กลางคืน/นาน)
- ความรุนแรง: dropout ≥ 6 ชม. = critical; พีค ≥ 8 kW หรือเกิน ≥ 5 kWh = critical; ≥ 1 kWh = warning; อื่นๆ = info
- `recent` = จบภายใน 60 วันก่อน "เวลาปัจจุบันจำลอง" → สถานะ open; เก่ากว่า → archived

`demo_now` = ชั่วโมงล่าสุดที่บ้าน ≥ 90% มีข้อมูล (ใช้เป็น "ตอนนี้" ของการจำลอง)

`RECO` / `TYPE_TH` = ข้อความแนะนำและชื่อประเภทภาษาไทย

`explain()` = **XAI แบบภาษาคน** เช่น "เริ่ม 03/02/2015 18:00 นาน 5 ชม. ใช้ไฟเฉลี่ย 2.10 kW = 3.2 เท่าของที่คาด ... สูงกว่าปกติ 4.1σ ..."

`integrity_alerts()` = แปลงช่วง quality = "flat" (มิเตอร์ค้าง) ให้เป็น alert (≥ 24 ชม. = warning)

**`train_nilm`** — วนทุกบ้าน: fit → predict → เทียบ baseline fixed-share บน test เฉพาะเครื่องที่ไม่ "unused" → สะสม error รวมและรายหมวด → เขียน `nilm_hourly` (`INSERT OR REPLACE`)
- **Appliance health**: รวมพลังงานเครื่องหมวด `cold` รายสัปดาห์ (`ts // (7*86400)` = เลขสัปดาห์) → ใช้เฉพาะสัปดาห์ที่ข้อมูล > 70% ของ 1008 ช่อง (7×144) → ถ้า > 1.5× median ของช่วง train → เก็บไว้ทำ alert `cold_degradation`
- บันทึกโมเดลแต่ละบ้าน `nilm_h{h}.joblib` (`compress=3`)

**`train_persona`** — fit KMeans → ติด label ทุกวันใน `daily` → persona ของบ้าน = **ค่าฐานนิยม (mode) ของ 90 วันล่าสุด** → drift = JS distance ระหว่าง histogram persona 30 วันล่าสุด กับก่อนหน้า (`np.bincount` นับจำนวนแต่ละกลุ่ม)

**`main()`** — ลำดับทั้งหมด
```python
    df = F.load_hourly(con)
    fc, fc_pred = train_forecast(df, metrics)          # ต้องก่อน เพราะ anomaly ใช้ p10/p50/p90
    det, profiles, X = train_anomaly(df, fc, metrics)
    con.execute("DELETE FROM alerts")
    alerts = deploy_anomaly(...) + integrity_alerts(con)
    nilm_files, health = train_nilm(con, metrics); alerts += health_alerts(con, health)
    persona_b = train_persona(con, df, metrics)
    con.executemany("INSERT INTO alerts(...) VALUES (...)", ...)
    for name, obj in [("forecast.joblib", fc), ("anomaly.joblib", {"det": det}), ("persona.joblib", persona_b)]:
        joblib.dump(obj, p, compress=3)
    manifest = {"sklearn": ..., "files": {n: {"sha256": sha256(p), "bytes": ...}}}
    metrics = clean_json(json.loads(json.dumps(metrics, default=lambda o: o.item() if hasattr(o, "item") else str(o))))
    config.METRICS_FILE.write_text(json.dumps(metrics, allow_nan=False, ensure_ascii=False, ...))
```
- **Manifest SHA-256** = ลายนิ้วมือของไฟล์โมเดลทุกไฟล์ → ตอนโหลดจะตรวจก่อน (กันไฟล์ถูกแก้)
- `default=lambda o: o.item()` แปลง numpy scalar (เช่น `np.float64`) เป็น Python ปกติ เพราะ json ไม่รู้จัก
- `json.dumps → json.loads → clean_json` = ทำให้เป็น Python ล้วนแล้วแทน NaN/Inf ด้วย None; `allow_nan=False` ถ้ายังหลุด NaN จะ error ทันที (เบราว์เซอร์อ่าน NaN ใน JSON ไม่ได้)
- `ensure_ascii=False` เก็บภาษาไทยตรงๆ ไม่เป็น `ก`

---

### 4.11 `backend/security.py` — ชั้นความปลอดภัย

```python
COOKIE = "se_session"; CSRF_COOKIE = "se_csrf"
_revoked: set = set()                 # jti ของ token ที่ logout แล้ว
_hits: dict = defaultdict(deque)      # IP → คิวเวลาที่ส่ง request
PW_POLICY = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{10,64}$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")
```
- `defaultdict(deque)` = ถ้า key ยังไม่มีจะสร้าง deque ว่างให้อัตโนมัติ
- regex รหัสผ่าน: `(?=.*[a-z])` คือ **lookahead** = "ต้องมีตัวพิมพ์เล็กสักตัวที่ไหนก็ได้" (ไม่กินตัวอักษร) ×4 เงื่อนไข (เล็ก/ใหญ่/ตัวเลข/สัญลักษณ์) แล้ว `.{10,64}` ยาว 10–64

```python
def audit(action, target="", ok=True, user=None):
    u = user or getattr(g, "user", None) or {}
    with db.session() as con:
        con.execute("INSERT INTO audit_log(...) VALUES (?,?,?,?,?,?)", (..., str(target)[:200], int(ok)))
```
- `g` ของ Flask = ที่เก็บข้อมูลชั่วคราวต่อ 1 request; `getattr(g, "user", None)` ดึงถ้ามี
- ตัด target ที่ 200 ตัวอักษร กัน log ถูกยัดข้อมูลยาว

```python
def hash_password(pw): return generate_password_hash(pw)
```
- Werkzeug ≥ 3 ใช้ **scrypt** + salt สุ่ม (hash เดียวกันจะไม่ซ้ำแม้รหัสเหมือนกัน; ช้าโดยตั้งใจ ต้าน brute-force)

`seed_users` = สร้าง admin, tech, house01..house21 ครั้งแรก (`must_change=1` บังคับเปลี่ยนรหัส); ถ้ามีผู้ใช้แล้วจะ return ทันที

```python
def issue_token(user):
    payload = {"sub": username, "role": ..., "house_id": ..., "jti": uuid.uuid4().hex, "iat": now, "exp": now + 60min}
    return jwt.encode(payload, config.SECRET_KEY, algorithm="HS256")
def decode_token(tok):
    try: p = jwt.decode(tok, SECRET_KEY, algorithms=["HS256"], options={"require": ["exp","iat","sub","jti"]})
    except jwt.PyJWTError: return None
    if p["jti"] in _revoked: return None
```
- **JWT** = ข้อมูลผู้ใช้ + ลายเซ็น HMAC-SHA256 ด้วย SECRET_KEY → ใครแก้ payload ลายเซ็นจะไม่ตรง
- `algorithms=["HS256"]` ต้องระบุเสมอ กันการโจมตีเปลี่ยน alg เป็น `none`
- `jti` (JWT ID) สุ่มไม่ซ้ำ → ใช้ revoke ตอน logout; `exp` หมดอายุ 60 นาที (PyJWT ตรวจให้อัตโนมัติ)

```python
def set_session_cookies(resp, token):
    kw = dict(httponly=True, samesite="Strict", secure=config.COOKIE_SECURE, max_age=..., path="/")
    resp.set_cookie(COOKIE, token, **kw)
    resp.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(24), samesite="Strict", ...)   # ไม่ httponly
```
- `HttpOnly` = JavaScript อ่าน cookie token ไม่ได้ → ถ้าโดน XSS ก็ขโมย token ไม่ได้
- `SameSite=Strict` = เว็บอื่นส่ง request พร้อม cookie นี้ไม่ได้
- CSRF cookie **ไม่** HttpOnly ตั้งใจให้ JS อ่านไปใส่ header (Double-submit pattern)
- `**kw` = แตก dict เป็น keyword arguments

```python
def authenticate(username, password):
    if not USERNAME_RE.match(username or "") or not isinstance(password, str) or len(password) > 128:
        return None, "invalid"
    with db.session() as con:
        u = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u is None:
            check_password_hash(hash_password("dummy-password"), password or "")   # equalise timing
            return None, "invalid"
        if u["locked_until"] and u["locked_until"] > time.time(): return None, "locked"
        if not check_password_hash(u["pw_hash"], password):
            fails = u["failed"] + 1
            lock = time.time() + LOCK_MIN*60 if fails >= MAX_FAILS else 0
            con.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0 if lock else fails, lock, u["id"]))
            return None, "locked" if lock else "invalid"
        con.execute("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (u["id"],))
        return dict(u), "ok"
```
- ตรวจรูปแบบ input ก่อนแตะ DB; จำกัดความยาวรหัส (กัน DoS ด้วยรหัสยาวมากที่ทำให้ hash ช้า)
- **Timing attack defense**: ถ้าไม่มี user ยังทำ hash หลอกให้ใช้เวลาเท่ากัน → ผู้โจมตีเดาไม่ได้ว่า username มีอยู่จริงไหม
- **Lockout**: ผิดครบ 5 → ล็อก 5 นาที แล้ว reset ตัวนับ; ล็อกอินสำเร็จ → reset

```python
def rate_limited():
    now = time.time(); q = _hits[client_ip()]
    while q and q[0] < now - 60: q.popleft()
    q.append(now)
    return len(q) > config.RATE_LIMIT_PER_MIN
```
- **Sliding window**: เก็บเวลาที่ request เข้ามาต่อ IP ลบที่เก่ากว่า 60 วินาที ถ้าเหลือ > 240 = เกิน. `deque.popleft()` เป็น O(1)

```python
def csrf_ok():
    if request.method in ("GET","HEAD","OPTIONS"): return True
    c = request.cookies.get(CSRF_COOKIE); h = request.headers.get("X-CSRF-Token")
    return bool(c and h and secrets.compare_digest(c, h))
```
- method ที่แก้ข้อมูล (POST/PATCH) ต้องส่ง header ให้ตรงกับ cookie — เว็บอื่นอ่าน cookie ของเราไม่ได้ จึงปลอม header ไม่ได้
- `compare_digest` เปรียบเทียบแบบเวลาคงที่ (กัน timing attack)

```python
def login_required(fn):
    @wraps(fn)
    def w(*a, **k):
        if not g.get("user"): return jsonify(error=...), 401
        if not csrf_ok(): audit("csrf_reject", ...); return jsonify(error=...), 403
        return fn(*a, **k)
    return w

def roles(*allowed):
    def deco(fn):
        @wraps(fn)
        @login_required
        def w(*a, **k):
            if g.user["role"] not in allowed: audit("forbidden_role", ...); return ..., 403
            return fn(*a, **k)
        return w
    return deco
```
- **Decorator** = ฟังก์ชันที่ห่อฟังก์ชันอื่นเพื่อเพิ่มพฤติกรรม (ตรวจสิทธิ์ก่อนเข้า route)
- `@wraps(fn)` คงชื่อฟังก์ชันเดิม (Flask ใช้ชื่อเป็น endpoint ถ้าไม่คงจะชนกัน)
- `roles(*allowed)` เป็น **decorator factory** (รับพารามิเตอร์) → 3 ชั้น: `roles(...)` → `deco(fn)` → `w(...)`; ซ้อน `@login_required` ไว้ข้างในด้วย

```python
def can_view_house(house_id): return u["role"] in ("admin","technician") or u["house_id"] == house_id
def require_house(house_id):
    if house_id not in config.HOUSES: abort(404)
    if not can_view_house(house_id): audit("forbidden_house", ...); abort(403)
```
- **กัน IDOR** (Insecure Direct Object Reference): ลูกบ้าน 2 แก้ URL เป็น `/api/houses/3/...` จะได้ 403 และถูกบันทึก

```python
def q_int(name, default=None, lo=None, hi=None):
    v = request.args.get(name)
    if v is None or v == "": return default
    if not re.fullmatch(r"-?\d{1,12}", v): abort(400, ...)
    v = int(v); if out of [lo, hi]: abort(400, ...)
def q_enum(name, allowed, default=None): ... if v not in allowed: abort(400)
```
- **Input validation แบบ whitelist**: ตัวเลขต้องเป็นตัวเลขจริงและอยู่ในช่วง, enum ต้องอยู่ในรายการ

```python
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; ... frame-ancestors 'none'; ..."
    X-Content-Type-Options: nosniff; X-Frame-Options: DENY; Referrer-Policy: no-referrer; Permissions-Policy ...
    if /api/: Cache-Control: no-store
    if COOKIE_SECURE: Strict-Transport-Security ...
    resp.headers.pop("Server", None)
```
- **CSP** บอกเบราว์เซอร์ว่าโหลด script ได้จากเว็บเราเท่านั้น → แม้มี XSS ก็รัน script ภายนอก/inline ไม่ได้
- `nosniff` กันเบราว์เซอร์เดาชนิดไฟล์; `DENY`/`frame-ancestors 'none'` กัน clickjacking; `no-store` ไม่ cache ข้อมูลส่วนตัว; HSTS บังคับ HTTPS; ซ่อน header Server

---

### 4.12 `backend/services.py` — Query + Inference สำหรับ API

```python
def f(v, nd=3):
    if v is None: return None
    try:
        if np.isnan(v): return None
    except TypeError: return v
    return round(float(v), nd)
```
- ตัวช่วยจัดรูปตัวเลข: None/NaN → None, ปัด 3 ตำแหน่ง; ถ้าไม่ใช่ตัวเลข (`np.isnan` ของ string → TypeError) คืนค่าเดิม

`rows(con, sql, params)` = รัน query แล้วคืน list ของ dict

```python
class ModelStore:
    def load(self):
        if not MANIFEST.exists(): problems.append(...); return
        for name, meta in self.manifest["files"].items():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            if h != meta["sha256"]: problems.append("SHA-256 mismatch ... ปฏิเสธการโหลด")
        if self.problems: return
        self.forecast = joblib.load(...forecast.joblib); self.anomaly = joblib.load(...anomaly.joblib)["det"]
        self.ok = True
```
- **ทำไมต้องตรวจก่อน?** `joblib/pickle` เวลา load **รันโค้ดได้** — ถ้ามีคนแก้ไฟล์โมเดลแอบใส่โค้ดอันตราย จะถูกรันทันที → ตรวจ hash ก่อน ถ้าไม่ตรงไม่โหลดเลย (Integrity, OWASP A08)

`meta(con)` = ข้อมูลพื้นฐานที่ frontend ต้องใช้: ช่วงเวลา, default_ts, ค่าไฟ, EF, พิกัดหม้อแปลง, ชื่อ persona, threshold

`clean_json(o)` = recursive แทน NaN/Inf ด้วย None (`o != o` เป็น True เฉพาะ NaN — trick ตรวจ NaN)

`load_metrics()` = อ่าน metrics.json ครั้งเดียวแล้ว cache ใน dict ระดับโมดูล

```python
def snapshot(con, ts, thr):
    ts = ts - ts % HOUR                              # ปัดลงเป็นต้นชั่วโมง
    cur   = ค่าชั่วโมงนั้นของทุกบ้าน
    last6 = MAX(score) และ SUM(kw) ใน 6 ชม.ล่าสุด
    today = kWh ตั้งแต่เที่ยงคืน
    open_al = จำนวน alert ที่คาบเกี่ยว 24 ชม. + ระดับรุนแรงสูงสุด (CASE แปลง critical=3,...)
    status: offline (ไม่มีข้อมูล) → alert (score ≥ thr หรือมี critical) → watch (score ≥ 0.6×thr หรือมี alert) → normal
    estate: kw, p50, p90, จำนวนบ้าน online, load_pct = kw / 45 kW × 100
```
- dict comprehension `{r["house_id"]: r for r in ...}` ทำ lookup ตามบ้าน O(1)

`estate_series` = กราฟโหลดหมู่บ้าน; ถ้าช่วง > 60 วัน ยุบเป็น "พีครายวัน" (ลดจำนวนจุดให้กราฟเบา)

`estate_heatmap` = pivot วันในสัปดาห์ × ชั่วโมง → เมทริกซ์ 7×24 (`reindex` ให้ครบทุกช่อง)

```python
def summary(con, ts):
    sev/by_type = นับ alert ที่ open/in_progress
    excess = SUM(excess_kwh) ของ alert ที่เปิด → แปลงเป็น บาท และ kgCO₂
    top = ORDER BY severity, score * (1 + |excess|) DESC LIMIT 200 → เลือกไม่เกิน 2 ต่อบ้าน รวม 8
    d30 = SUM(kwh) 30 วัน: date(?, 'unixepoch', '-30 day')
```
- คิวงาน **จัดลำดับด้วย ความรุนแรง × ความมั่นใจ × พลังงาน** และจำกัด 2 งาน/บ้าน กันบ้านเดียวยึดคิว
- `date(ts,'unixepoch','-30 day')` = ฟังก์ชันวันที่ของ SQLite

`house_series` = ถ้าช่วง ≤ 3 วัน ส่งข้อมูล 10 นาที (`fine`) ด้วย; ถ้า > 45 วัน ยุบเป็นรายวัน (quality รายวัน = ok ถ้า > 50% ของชั่วโมง ok)

`house_nilm` = ค่าที่ AI ประมาณ (`nilm_hourly`) เทียบมิเตอร์ย่อยจริง (`readings_10m` เฉลี่ยรายชั่วโมงด้วย `GROUP BY ts/3600`) → รวมเป็น kWh ต่อ bucket (ชั่วโมง/วัน)
- `sum(min_count=1) / 1000`: ค่าเฉลี่ย W ต่อชั่วโมง = Wh → /1000 = kWh

```python
def house_insights(con, h, ts, thr):
    piv = heatmap 56 วันล่าสุด
    wk  = kWh เฉลี่ยรายสัปดาห์ + night_kw median (resample("W"))
    peers = บ้านทุกหลัง 30 วันล่าสุด → same = persona เดียวกัน
    recs:
      night_now > 1.25 × night_ref      → "โหลดพื้นฐานกลางคืนสูงขึ้น" + kWh/เดือนที่ประหยัดได้
      peak_share (17–22 น.) > 30%       → "ย้ายโหลดออกจากช่วงพีค"
      my_kwh > 1.15 × median กลุ่ม      → "ใช้ไฟสูงกว่าบ้านพฤติกรรมเดียวกัน" (ไม่งั้นชม)
      drift > 0.25                      → "พฤติกรรมเปลี่ยน แนะนำ retrain"
```
- **Rule-based recommendation** บนผลของโมเดล → ให้คำแนะนำที่ทำได้จริง พร้อมตัวเลข
- `night_ref` = median ของ 1/3 แรกของประวัติ (ช่วง "ปกติเดิม")

```python
def rescan(store, con, h, end):
    start = end - 7*DAY
    df = SELECT ... WHERE ts BETWEEN start - 9*DAY AND end    # ดึงเกิน 9 วันเพื่อคำนวณ lag168
    df.loc[quality != "ok", ...] = NaN
    pred = FC.predict(store.forecast, df); X = anomaly_features(d, store.anomaly.profiles)
    p = store.anomaly.predict_proba(X)
    keep = df.ts >= start → ตัดส่วนเกินทิ้ง
    top 5: np.argsort(-np.nan_to_num(p, nan=-1))[:5]  เฉพาะที่ ≥ threshold พร้อม "why" (z, zmax, r, r_roll6)
```
- **Live inference** (Input → Inference → Explanation): ใช้โค้ดฟีเจอร์ตัวเดียวกับตอนเทรน
- `argsort(-p)` = เรียงจากมากไปน้อย; NaN แทนด้วย −1 ให้ไปท้าย

```python
def whatif(con, h, end, items, shift):
    base = โปรไฟล์ 24 ชม. เฉลี่ย 28 วันล่าสุด
    new  = base + watts/1000 × duty ในชั่วโมงที่เลือก
    shift: ย้าย k kW จาก from_hour ไป to_hour (k ≤ โหลดที่มีจริง)
    eprof_new = eprof - base + new    # โหลดหมู่บ้านใหม่ = เดิม - บ้านนี้เดิม + บ้านนี้ใหม่
    d_kwh = (new - base).sum() * 30   → บาท, CO₂ ต่อเดือน; พีคหมู่บ้านก่อน/หลัง เทียบ 45 kW
```
- คำนวณในหน่วยความจำ **ไม่เขียน DB** (Simulation integrity)

---

### 4.13 `backend/app.py` — STEP 3: Flask REST API

```python
class SafeJSON(DefaultJSONProvider):
    ensure_ascii = False; sort_keys = False
    def dumps(self, obj, **kw): return super().dumps(SV.clean_json(obj), **kw)
    @staticmethod
    def default(o):
        if hasattr(o, "item"): return o.item()
        return DefaultJSONProvider.default(o)
```
- ปรับตัวแปลง JSON ของ Flask: แทน NaN → null ทุกครั้ง, รองรับ numpy scalar (มี `.item()`), ภาษาไทยไม่ถูก escape

```python
app = Flask(__name__, static_folder=None)
app.json = SafeJSON(app)
app.config.update(MAX_CONTENT_LENGTH=config.MAX_BODY_BYTES, ...)
STORE = SV.ModelStore(); META = {}
```
- `static_folder=None` ปิด static route อัตโนมัติ → ควบคุมเองด้วย whitelist (กัน path traversal)
- `MAX_CONTENT_LENGTH` request ใหญ่กว่า 64 KB → 413 อัตโนมัติ
- `STORE` โหลดโมเดลครั้งเดียวตอนเริ่มโปรแกรม

```python
def con():
    if "con" not in g: g.con = db.connect()
    return g.con
@app.teardown_appcontext
def _close(_): c = g.pop("con", None); if c: c.close()
```
- 1 connection ต่อ 1 request (lazy) และปิดอัตโนมัติเมื่อ request จบ

```python
@app.before_request
def _guard():
    if request.path.startswith("/api/"):
        if S.rate_limited(): return jsonify(error=...), 429
        S.load_user()
@app.after_request
def _headers(resp): return S.security_headers(resp)
@app.errorhandler(Exception)
def _err(e):
    if isinstance(e, HTTPException): return jsonify(error=e.description if e.code == 400 else e.name), e.code
    app.logger.exception("unhandled"); return jsonify(error="เกิดข้อผิดพลาดภายใน"), 500
```
- **Middleware**: ก่อนทุก API request → rate limit + อ่าน user จาก cookie; หลังทุก response → ใส่ security headers
- Error handler: ไม่ส่ง stack trace ให้ client (กันข้อมูลภายในรั่ว) แต่ log ไว้ฝั่ง server

```python
def body():
    if not request.is_json: abort(415)
    d = request.get_json(silent=True)
    if not isinstance(d, dict): abort(400, "invalid JSON")
    return d
def now_ts(): return S.q_int("ts", META["default_ts"], META["min_ts"], META["max_ts"])
def time_range(default_days): ... if end - start > 800*86400: abort(400, "range too large")
```
- บังคับ Content-Type JSON (ส่วนหนึ่งของการกัน CSRF แบบ form), จำกัดช่วงเวลา (กัน query หนักเกิน)

**Routes (สรุป)**
| Method | Path | สิทธิ์ | ทำอะไร |
|---|---|---|---|
| POST | `/api/auth/login` | ทุกคน | ตรวจรหัส → audit → ตั้ง cookie JWT + CSRF (ผิด 401, ล็อก 423) |
| POST | `/api/auth/logout` | login | revoke jti + ลบ cookie |
| GET | `/api/auth/me` | login | ข้อมูลผู้ใช้ปัจจุบัน |
| POST | `/api/auth/password` | login | ตรวจรหัสเดิม → ตรวจ policy → hash ใหม่, must_change=0 |
| GET | `/api/health` | ทุกคน | สถานะระบบ/โมเดล |
| GET | `/api/meta` | login | META + user |
| GET | `/api/estate/snapshot` `/series` `/heatmap` `/summary` | admin, tech | ข้อมูลภาพรวมหมู่บ้าน |
| GET | `/api/houses` | login | รายชื่อบ้าน (กรองตาม `can_view_house`) |
| GET | `/api/houses/<h>/series` `/nilm` `/insights` | login + require_house | ข้อมูลรายบ้าน |
| POST | `/api/houses/<h>/rescan` | login + require_house | inference สด (503 ถ้าโมเดลไม่ผ่าน integrity) + วัด latency |
| GET | `/api/alerts` | login | ค้น alert แบบมีตัวกรอง/แบ่งหน้า (ลูกบ้านถูก pin บ้านตัวเอง) |
| PATCH | `/api/alerts/<id>` | login | เปลี่ยนสถานะตามบทบาท |
| GET | `/api/models/metrics` | login | metrics (ลูกบ้านเห็นแบบตัดรายบ้านออก) |
| GET | `/api/quality` | admin, tech | รายงานคุณภาพข้อมูล |
| GET | `/api/security/status` `/audit` | admin | Security Center |
| POST | `/api/whatif` | login + require_house | จำลอง |
| GET | `/`, `/<path>` | ทุกคน | ไฟล์ frontend (whitelist) |

รายละเอียดที่ควรรู้:
```python
# /api/alerts — สร้าง WHERE แบบปลอดภัย
where, params = [], []
if st == "active": where.append("a.status IN ('open','in_progress')")
elif st != "all": where.append("a.status=?"); params.append(st)
...
if g.user["role"] == "resident": h = g.user["house_id"]     # แก้ query ก็ไม่ช่วย
w = ("WHERE " + " AND ".join(where)) if where else ""
rs = SV.rows(con(), f"SELECT ... {w} ORDER BY ... LIMIT ? OFFSET ?", params + [limit, offset])
```
- f-string ใส่เฉพาะ **ชิ้น SQL ที่เราเขียนเอง** ส่วนค่าจากผู้ใช้ไปทาง `?` เท่านั้น → ปลอดภัยจาก SQL injection

```python
# PATCH /api/alerts/<id> — สิทธิ์ตามบทบาท
allowed = {"admin": ALERT_STATUSES, "technician": ("in_progress","resolved","false_alarm"),
           "resident": ("in_progress",)}[g.user["role"]]
... note ≤ 500 ตัว, assignee ตรง regex [\w .-]{0,40}
if role == "resident": assignee = a["assignee"]      # ลูกบ้านเปลี่ยนผู้รับงานไม่ได้
```

```python
# whatif — validate ทุกฟิลด์
if not isinstance(w, (int, float)) or not 0 < w <= 10000: abort(400, ...)
if not isinstance(hrs, list) or not all(isinstance(x, int) and 0 <= x <= 23 for x in hrs) ...
```
- `all(... for x in hrs)` = generator expression ตรวจทุกตัว

```python
@app.get("/<path:p>")
def static_files(p):
    if not re.fullmatch(r"(css|js|img)/[\w.-]+", p): abort(404)
    return send_from_directory(config.FRONTEND, p)
```
- อนุญาตเฉพาะ `css/xxx`, `js/xxx`, `img/xxx` ไม่มี `/` ซ้อน → `../../secret.key` ใช้ไม่ได้ (**กัน path traversal**)

```python
def init():
    with db.session() as c:
        db.init_schema(c); S.seed_users(c); META.update(SV.meta(c))
```

---

### 4.14 Frontend

#### `index.html`
- `<script src="js/charts.js" defer>` แล้ว `app.js` — `defer` = โหลดคู่ขนานแต่รันหลัง HTML parse เสร็จ และรันตามลำดับ (charts ก่อน เพราะ app ใช้ `window.SEC`)
- ไม่มี inline script เลย → สอดคล้องกับ CSP `script-src 'self'`
- 3 ส่วนหลัก: `#login` (ฟอร์ม + ปุ่มบัญชีทดลอง), `#shell` (sidebar `#nav`, header มีแถบเวลา `#clock` + ปุ่ม ▶ Replay + ปุ่มธีม, พื้นที่ `#view`), `#modal` และ `#toast`
- `hidden` attribute ซ่อน element; JS สลับแสดงตามสถานะ login
- input มี `pattern`, `maxlength` = validate ฝั่ง client (ฝั่ง server ตรวจซ้ำเสมอ)

#### `js/app.js` — SPA logic
```js
(function () {
  "use strict";
  const { esc, fmtFull, fmtNum } = window.SEC;
  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const C = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const S = { user: null, meta: null, now: null, charts: [], playing: null, houses: [] };
```
- **IIFE** `(function(){ ... })()` = ฟังก์ชันที่รันทันที → ตัวแปรทั้งหมดอยู่ใน scope ปิด ไม่รั่วไป global
- `"use strict"` เปิดโหมดเข้มงวด (จับ error ง่ายขึ้น)
- **Destructuring** `const { esc, ... } = window.SEC` ดึงฟังก์ชันจาก charts.js
- `$`/`$$` = ทางลัดคล้าย jQuery; `C()` อ่านค่า CSS variable (สีตามธีม)
- `S` = **state กลาง** ของแอป (ผู้ใช้, meta, เวลาจำลอง, กราฟที่เปิดอยู่, timer replay)
- ค่าคงที่ `TYPE_IC`, `TYPE_SHORT`, `SEV_TH`, `ST_TH`, `STATUS_TH` = ไอคอน/ข้อความไทยของแต่ละสถานะ

```js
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
```
- ฟังก์ชันกลางเรียก API ทุกตัว: regex ดึงค่า cookie `se_csrf` → ใส่ header `X-CSRF-Token` สำหรับ non-GET (คู่กับ `csrf_ok()` ฝั่ง server)
- `credentials: "same-origin"` ส่ง cookie ไปด้วย
- `async/await` = เขียนโค้ด asynchronous ให้อ่านเหมือน synchronous
- 401 → กลับหน้า login อัตโนมัติ (token หมดอายุ)

ตัวช่วยอื่น: `toast()` แจ้งเตือนสั้น 2.6 วิ, `qs()` สร้าง query string (`encodeURIComponent` กันอักขระพิเศษ), `dateTH()` แสดงปี พ.ศ. แบบ 2 หลัก (`+543-2500`), `n0/n1/n2/pct` จัดรูปตัวเลขแบบไทย (`toLocaleString("th-TH")`), ค่า null แสดง "–"

```js
$("#loginForm").addEventListener("submit", async (e) => {
  e.preventDefault(); const f = new FormData(e.target);
  try { await api("/api/auth/login", { method: "POST", body: {username: f.get("username"), password: f.get("password")} }); e.target.reset(); await boot(); }
  catch (err) { $("#loginErr").textContent = err.message; }
});
```
- `preventDefault()` หยุดการ submit แบบโหลดหน้าใหม่ → ส่งผ่าน fetch แทน
- ใช้ `textContent` (ไม่ใช่ `innerHTML`) แสดง error → ไม่ตีความเป็น HTML = กัน XSS
- ปุ่ม demo เติม username/password จาก `data-demo="user|pass"`; ปุ่มธีมสลับ `data-theme` และจำใน `localStorage` (ครอบ try/catch เผื่อเบราว์เซอร์บล็อก)

```js
async function boot() {
  S.meta = await api("/api/meta"); S.user = S.meta.user; S.now = S.meta.default_ts;
  S.houses = await api("/api/houses");
  ... clock.min/max/value; $("#clockBox").hidden = S.user.role === "resident";
  const home = S.user.role === "resident" ? `#/house/${S.user.house_id}` : "#/estate";
  ... ถ้าหน้าปัจจุบันไม่อนุญาตสำหรับบทบาทนี้ → location.hash = home  else route();
}
```
- เริ่มแอปหลัง login (และตอนเปิดหน้าครั้งแรก ถ้ายังมี cookie): ดึง meta, ตั้งแถบเวลา, สร้างเมนูตามบทบาท, ไปหน้าที่เหมาะสม
- `esc(S.user.username)` escape ก่อนใส่ `innerHTML`

```js
function startPlay() {
  $("#playBtn").textContent = "❚❚";
  S.playing = setInterval(() => { S.now = Math.min(S.now + 3600, S.meta.max_ts); ...; if (S.onTick) S.onTick(); if (S.now >= max) stopPlay(); }, 900);
}
```
- **Replay mode**: ทุก 0.9 วินาที เวลาจำลองเดิน 1 ชม. แล้วเรียก `S.onTick` (หน้าภาพรวมตั้งไว้ให้รีเฟรชผังบ้าน/เกจ) → เหมือนดูข้อมูลแบบเรียลไทม์

```js
function buildNav() { ... items ตาม role ... $("#nav").innerHTML = items.map(...).join("");
  api("/api/alerts?" + qs({status:"active", severity:"critical", limit:1})).then(d => { badge = d.total }) }
```
- เมนูต่างกันตามบทบาท (ลูกบ้านไม่เห็น "คุณภาพข้อมูล"/หมู่บ้าน); badge แสดงจำนวน alert วิกฤต

```js
window.addEventListener("hashchange", route);
function clearCharts() { S.charts.forEach((c) => c.destroy && c.destroy()); S.charts = []; S.onTick = null; }
function chart(kind, host, opt) { const c = new SEC[kind](host, opt); S.charts.push(c); return c; }
async function route() {
  clearCharts();
  const [, page, arg] = location.hash.split("/");         // "#/house/5" → ["#", "house", "5"]
  const pages = { estate: pageEstate, house: pageHouse, alerts: pageAlerts, models: pageModels, whatif: pageWhatif, quality: pageQuality, security: pageSecurity };
  try { await (pages[page] || pageEstate)(v, arg); } catch (e) { ...แสดง error ที่ escape แล้ว }
}
```
- **Hash-based router**: URL `#/...` เปลี่ยนโดยไม่โหลดหน้าใหม่ → เรียกฟังก์ชันหน้าที่ตรงกัน
- ทำลายกราฟเก่าก่อน (ปลด `ResizeObserver`) กัน memory leak
- `chart("Line", host, opt)` = factory สร้างกราฟจาก `SEC` และจำไว้เพื่อทำลายทีหลัง

**ฟังก์ชันหน้า (page functions)** แต่ละหน้าทำแบบเดียวกัน: `setTitle()` → เขียนโครง HTML ลง `v.innerHTML` → `await Promise.all([api(...), api(...)])` ดึงข้อมูลพร้อมกัน → render
- `pageEstate`: KPI 4 ช่อง, ผังหมู่บ้าน (สีตาม status), เกจหม้อแปลง, คิวงาน, กราฟโหลดรวมจริง vs คาด (เลือก 3/14/60/ทั้งหมด วัน), heatmap พีค, กราฟแท่งประเภทเหตุ (คลิกกรอง)
- `pageHouse`: กราฟรายบ้าน + ช่วงปกติ P10–P90 + จุดผิดปกติ, แท็บ NILM (AI vs มิเตอร์จริง), แท็บพฤติกรรม (persona, peer, คำแนะนำ), ปุ่ม "สแกน 7 วันล่าสุด" → `POST /rescan`
- `pageAlerts`: ตาราง alert กรองตามสถานะ/ความรุนแรง/ประเภท + modal รายละเอียด (กราฟเหตุการณ์, XAI, kWh/บาท/CO₂, เปลี่ยนสถานะ/มอบหมาย → `PATCH`)
- `pageModels` (AI Model Lab): ตาราง baseline vs ของเรา, PR curve, ตัวอย่างการฉีดเหตุ, feature importance, coverage
- `pageWhatif`: ฟอร์มเพิ่มเครื่องใช้ไฟฟ้า/ย้ายโหลด → `POST /api/whatif`
- `pageQuality`, `pageSecurity`: รายงานคุณภาพข้อมูล, Security Center (OWASP, SHA-256, audit log) / เปลี่ยนรหัสผ่าน
- modal ปิดได้ด้วยคลิกพื้นหลังหรือกด `Escape`

> ทุกข้อความจาก server ที่ใส่ใน `innerHTML` ผ่าน `esc()` เสมอ — นี่คือหลักกัน XSS ของ frontend

#### `js/charts.js` — ไลบรารีกราฟที่เขียนเอง (SE-Charts)
```js
const DPR = () => window.devicePixelRatio || 1;
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const TH = ["อา","จ",...]; const MON = ["ม.ค.",...];
function fmtTime(t, span) { ...ช่วงกว้าง > 120 วัน แสดง "เดือน ปี", > 3 วัน "วัน เดือน", ไม่งั้น "วัน เดือน ชม." }
function niceTicks(lo, hi, n) { step จาก [1,2,2.5,5,10] × 10^k ที่ทำให้ได้ ≤ n ขีด }
function timeTicks(lo, hi, n) { เลือก step จาก 1 ชม. … 6 เดือน }
function esc(s) { return String(s).replace(/[&<>"']/g, c => ({"&":"&amp;", ...})[c]); }
```
- `devicePixelRatio` ทำให้กราฟคมบนจอ Retina (วาด canvas ใหญ่ขึ้นตามความละเอียดจอ)
- อ่านสีจาก CSS variable → กราฟเปลี่ยนสีตามธีมอัตโนมัติ
- `niceTicks` = อัลกอริทึม "ตัวเลขสวย" ของแกน (0, 2.5, 5, 7.5 …)
- `esc` = แปลง `& < > " '` เป็น HTML entity (ฟังก์ชันกัน XSS ที่ app.js ใช้)
- ใช้เวลา UTC ทั้งหมด (`getUTCHours`) เพราะ backend เก็บเวลาแบบ "wall clock" ไม่มี timezone

**คลาสฐาน (Base)**: `constructor(host, opt)` สร้าง canvas + tooltip + legend, ใช้ `ResizeObserver` วาดใหม่เมื่อขนาดเปลี่ยน; `size()` ปรับขนาด canvas × DPR; `theme()` อ่านสี; `legend()` ปุ่มคลิกซ่อน/แสดง series; `showTip/hideTip`; `destroy()` ปลด observer

**กราฟเส้น/เวลา (extends Base)**: `update(opt)` เปลี่ยนข้อมูลแล้ววาดใหม่; `xr()` ช่วงแกน x (รองรับซูม `this.view`); `series()` กรอง series ที่ถูกซ่อน; `yr(i0,i1)` หาช่วงแกน y ในช่วงที่มองเห็น (stacked จะรวมค่าก่อน); `idxRange()` binary search หาดัชนีในช่วงเวลา; `draw()` วาดแกน, แถบพื้นหลัง (เช่น ช่วง test), band P10–P90, เส้น (ตัดเส้นเมื่อเจอ null = ข้อมูลหาย ไม่ลากเชื่อมมั่ว), marker ที่คลิกได้, crosshair + tooltip ตอน hover, **ลากเพื่อซูม** และ **ดับเบิลคลิกรีเซ็ต**
- นอกจากนี้มีชนิด bar, heatmap, stacked area ใช้กลไกเดียวกัน แล้ว export ออกเป็น `window.SEC = { Line, Bar, Heatmap, ..., esc, fmtFull, fmtNum, MON }`

**ทำไมเขียนเอง?** ห้องสอบอาจไม่มีอินเทอร์เน็ต → ไม่มี CDN = กราฟขึ้นเสมอ และสอดคล้องกับ CSP ที่ห้าม script ภายนอก

---

### 4.15 `tests/test_system.py` — 12 Tests
ใช้ `unittest` + Flask `test_client()` (จำลอง HTTP request โดยไม่ต้องเปิด server จริง); `setUpClass` เตรียม app ครั้งเดียว, `setUp` สร้าง client ใหม่ทุก test

| Test | ตรวจอะไร |
|---|---|
| `test_admin_endpoints` | admin เรียก endpoint หลักได้ 200 |
| `test_live_inference` | `/rescan` ทำงาน คืนผลพร้อม latency |
| `test_models_beat_baselines` | โมเดลของเราชนะ baseline ตาม metrics.json |
| `test_requires_login` | ไม่ login → 401 |
| `test_idor_blocked` | ลูกบ้านเปิดบ้านอื่น → 403 |
| `test_csrf_required` | POST ไม่มี CSRF header → 403 |
| `test_input_validation` | ค่าแปลก/เกินช่วง → 400 |
| `test_forged_token` | JWT ปลอม/เซ็นผิด → ถูกปฏิเสธ |
| `test_resident_cannot_resolve` | ลูกบ้านปิดงานเป็น resolved ไม่ได้ |
| `test_security_headers` | มี CSP, X-Frame-Options ฯลฯ |
| `test_lockout` | ผิด 5 ครั้ง → ล็อก (423) |
| `test_path_traversal` | `/../...` → 404 |

รัน:
```powershell
python -m unittest tests/test_system.py -v
```

---

## สรุปแนวคิดสำคัญที่ควรจำ
1. **Chronological split ต่อบ้าน** + lag ≥ 24 ชม. + profile จาก train เท่านั้น = กัน data leakage
2. **ไม่เติมค่ามั่ว** — ข้อมูลเสียเป็น NaN และติด flag; โมเดลไม่เรียนจากข้อมูลเสีย
3. **Synthetic fault injection** ทำให้วัดผล anomaly detection ได้จริง ทั้งที่ข้อมูลไม่มี label
4. **ทุกโมเดลมี baseline** ให้เทียบ และรายงาน test ครั้งเดียว
5. **Train/serve ใช้โค้ดฟีเจอร์ชุดเดียวกัน** (`features.py`)
6. **Security by design**: parameterized SQL, RBAC + IDOR check, JWT HttpOnly + CSRF double-submit, lockout, rate limit, CSP, SHA-256 ก่อน unpickle, audit log
7. **Offline-first**: SQLite + กราฟเขียนเอง → demo ได้ทุกที่
