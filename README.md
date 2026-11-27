# ⚡ Smart Estate AI — ระบบบริหารพลังงานบ้านจัดสรรอัจฉริยะ

**กลุ่ม 26 · CSI411 (ML & DL for AIoT) × CSI413 (Data Analytics)** · Domain: Energy & Industry × Primary task: **Detect (Time-series Anomaly Detection)** · SDG 7, 11, 12

> Problem → Data → Evidence → Decision → Impact: ตรวจจับการใช้ไฟผิดปกติ/อุปกรณ์เสื่อม/มิเตอร์ถูกดัดแปลง ในบ้านจัดสรร 20 หลัง แล้วเปลี่ยนเป็น "งานที่ต้องทำ" ให้นิติบุคคล ช่าง และลูกบ้าน พร้อมวัดผลเป็น kWh / บาท / kgCO₂e

## วิธีรัน (Windows / macOS / Linux) — คำสั่งเดียว

```bash
cd smart-estate-ai
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run.py                     # ครั้งแรก: สร้าง DB (~20 วิ) + เทรน 3 โมเดล (~2-4 นาที) แล้วเปิดเว็บ
```

เปิด **http://127.0.0.1:8000**

| บัญชีทดลอง | รหัสผ่าน | สิทธิ์ |
|---|---|---|
| `admin` | `Admin@2026!` | นิติบุคคล: เห็นทั้งหมู่บ้าน, จัดการแจ้งเตือน, Security Center, audit log |
| `tech` | `Tech@2026!` | ช่าง: รับงาน/ปิดงาน/แจ้งเตือนผิด |
| `house02` … `house21` | `House02@2026!` … | ลูกบ้าน: เห็นเฉพาะบ้านตัวเอง, รับทราบการแจ้งเตือน |

คำสั่งอื่น: `python run.py --rebuild` (สร้าง DB + เทรนใหม่ทั้งหมด) · `python run.py --retrain` · `python -m unittest tests/test_system.py -v` (12 tests ทั้ง functional + security) python scripts/show_models.py

**ไม่ต้องติดตั้ง MySQL และไม่ต้องใช้อินเทอร์เน็ต** — ฐานข้อมูลเป็น SQLite ไฟล์เดียว, กราฟใช้ไลบรารีที่เขียนเอง (ไม่โหลด CDN) → เปิดเว็บได้ทุกครั้งแม้ห้องสอบไม่มีเน็ต (แก้ปัญหาเวอร์ชันเก่าที่ต่อฐานข้อมูลไม่ได้แล้วกราฟไม่ขึ้น)

## โครงสร้าง

```
run.py                     จุดเริ่ม: build DB → train → serve
backend/
  config.py                ค่าคงที่ทั้งหมด (เกณฑ์คุณภาพข้อมูล, split, ค่าไฟ, EF, security)
  pipeline.py              STEP 1  REFIT 10-min → SQLite + quality flags (ไม่เติมค่ามั่ว)
  ml/features.py           ฟีเจอร์ร่วม train/serve (กัน leakage)
  ml/nilm.py               โมเดล 1  NILM แยกพลังงานรายเครื่องใช้ไฟฟ้า
  ml/anomaly.py            โมเดล 2  Hybrid anomaly detector + synthetic fault injection
  ml/forecast.py           โมเดล 3  Day-ahead quantile forecasting
  ml/persona.py            Analytics: K-Means behaviour personas + drift
  train.py                 STEP 2  เทรน + ประเมินเทียบ baseline + สร้าง alerts + metrics.json + SHA-256 manifest
  security.py              JWT cookie, RBAC, lockout, rate-limit, CSRF, headers, audit
  services.py              query + live inference + what-if
  app.py                   STEP 3  REST API (Flask)
frontend/                  SPA (vanilla JS) + js/charts.js (interactive canvas charts)
data/processed/            house{N}_10min.csv (จาก ml/prepare_data.py ของกลุ่ม)
data/raw/                  ไฟล์ pandas เดิม (hourly/daily summary, anomaly_logs) ใช้เทียบ/ตรวจคุณภาพ
docs/DESIGN.md             เอกสารออกแบบระบบ + mapping rubric + สคริปต์ demo
tests/test_system.py       functional + security tests
```

## ผลการทดลอง (ช่วงทดสอบ 20% สุดท้ายของแต่ละบ้าน, รายงานครั้งเดียว)

| โมเดล | Baseline | ของเรา | Metric |
|---|---|---|---|
| **2. Anomaly (หลัก)** | Legacy rule ≥4.5 kW: 0.14 · Z-score 0.37 · Isolation Forest 0.40 · Forecast residual 0.38 | **Hybrid 0.62** (F1 0.60, แจ้งเตือนผิดน้อยกว่า Z-score ~1.7×) | PR-AUC บน 289 เหตุจำลอง 5 ประเภท |
| **1. NILM** | Fixed-share EA 0.30 | **ExtraTrees EA 0.52** (ตู้เย็น 0.61, เครื่องความร้อน 0.47) | Estimation Accuracy |
| **3. Forecast 24h** | Seasonal-naive MAE 0.268 · Ridge 0.228 kW | **HistGB quantile 0.202 kW (−24%)**, ช่วง 80% ครอบคลุมจริง 76.5% | MAE, interval coverage |
| Persona (analytics) | Rule by peak-hour silhouette 0.068 | **K-Means k=3 silhouette 0.141** | Silhouette / DB / ARI |

ตัวเลขจริงจะถูกคำนวณใหม่ทุกครั้งที่เทรน และแสดงในหน้า **AI Model Lab** (อาจต่างเล็กน้อยตามเวอร์ชัน scikit-learn)

## ข้อควรรู้
- ค่าไฟเฉลี่ย (`SE_TARIFF`, ค่าเริ่มต้น 3.99 บ./หน่วย) และ Grid EF (`SE_EF`, 0.4999 kgCO₂e/kWh) เป็นค่าตั้งต้น — อัปเดตตามประกาศ กกพ./อบก. ล่าสุดใน `backend/config.py` หรือ env var
- ก่อน deploy จริง: เปลี่ยนรหัสผ่านทุกบัญชี, ตั้ง `SE_COOKIE_SECURE=1` หลัง HTTPS, ตั้ง `SE_SECRET_KEY`
- เวลาในระบบคือ "เวลาจำลอง" บนชุดข้อมูล REFIT (2556–2558) — ใช้แถบเวลา/ปุ่ม ▶ ด้านบนเพื่อเล่นย้อนหลังแบบเรียลไทม์

## ที่มาของข้อมูล
ข้อมูลไฟฟ้าจากชุด REFIT: Murray, D., Stankovic, L. & Stankovic, V. (2017). An electrical load measurements dataset of United Kingdom households from a two-year longitudinal study. *Scientific Data*, 4, 160122. (CC BY 4.0)
