# Smart Estate AI — เอกสารออกแบบระบบ (System Design)

## 1. Problem → User → Impact
| | |
|---|---|
| ปัญหา | (1) ค่าไฟพุ่งโดยไม่รู้สาเหตุ (2) อุปกรณ์เสื่อมแบบเงียบ เช่นตู้เย็น/แอร์ทำงานหนัก 24 ชม. (3) ซ่อมแบบตั้งรับ (4) มิเตอร์ค้าง/ถูกบายพาสโดยไม่มีใครรู้ |
| ผู้ใช้ | **นิติบุคคล** (เห็นทั้งหมู่บ้าน, จัดลำดับงาน, ดูภาระหม้อแปลง) · **ช่าง** (รับงาน-ปิดงาน) · **ลูกบ้าน** (เห็นบ้านตัวเอง, คำแนะนำ, จำลอง what-if) |
| Decision support | ทุกการตรวจพบ → ประเภทเหตุ + คำอธิบาย + พลังงาน/เงิน/CO₂ ที่เสีย + สิ่งที่ควรทำ → workflow รอดำเนินการ → กำลังทำ → แก้ไขแล้ว/แจ้งเตือนผิด (feedback) |
| Impact ที่วัดได้ | kWh ส่วนเกินของเหตุที่เปิดอยู่/ปิดแล้ว, ชั่วโมงแจ้งเตือนผิดต่อบ้านต่อสัปดาห์ (ต้นทุนช่าง), พีคหม้อแปลง, kgCO₂e |
| SDG | 7 (พลังงานสะอาด/ประหยัด), 11 (ชุมชนปลอดภัย: ลดเสี่ยงลัดวงจร), 12 (ยืดอายุอุปกรณ์ ลด e-waste) |

## 2. สถาปัตยกรรม
```
REFIT CLEAN_HouseN.csv (8 s)  --prepare_data.py-->  house{N}_10min.csv
        │  pipeline.py: ตัดค่าผิดพิกัด, รวมรายชั่วโมง, flag คุณภาพ (ok / missing / flat / zero)
        ▼
SQLite (readings_10m, hourly, daily, estate_hourly, appliances, alerts, users, audit_log)
        │  train.py
        ├─ Model 1 NILM (ExtraTrees/บ้าน) ──► nilm_hourly + appliance-health alerts
        ├─ Model 3 Forecast (HistGB P10/P50/P90) ──► "ช่วงปกติ" ทุกชั่วโมง + โหลดหมู่บ้านที่คาด
        ├─ Model 2 Hybrid Anomaly (IF + residual + meta) ──► score/ชม. → event → alert + XAI
        └─ Persona K-Means ──► persona/วัน, drift, peer benchmark
        ▼
Flask REST API (JWT cookie, RBAC, CSRF, rate-limit, audit)  ──►  SPA + charts.js (offline)
```
เหตุผลการเลือกเทคโนโลยี: Python ทั้ง ML และ API (ไม่มี train/serve skew), SQLite ไฟล์เดียว (เปิดได้ทุกเครื่อง), ไม่มี CDN (demo ได้แม้ไม่มีเน็ต)

## 3. ข้อมูล (CSI413)
- **Provenance**: REFIT Electrical Load Measurements (Murray et al., 2017), 20 บ้านในสหราชอาณาจักร, 2556–2558, aggregate + 9 ช่องเครื่องใช้ไฟฟ้า
- **Quality audit (ค้นพบสำคัญ)**: ไฟล์ `refit_hourly_summary_all.csv` เดิม มี **11.7% ของแถวเป็นค่าซ้ำ ≥24 ชม.** (forward-fill จากช่วงมิเตอร์ดับ) + 29,139 แถวเป็น 0 kW + 150 แถวพีค >20 kW → ถ้าเทรนบนไฟล์นี้ โมเดลจะเรียนรู้ "มิเตอร์ดับ" เป็นพฤติกรรมปกติ ระบบใหม่จึงย้อนไปใช้ข้อมูล 10 นาทีที่ช่องว่างเป็น NaN และ flag ทุกชั่วโมง
- **Split**: แบ่งตามเวลา *ต่อบ้าน* Train 60% → Validation 20% (เลือก threshold/เทรน meta) → Test 20% (รายงานครั้งเดียว)
- **Leakage control**: forecast ใช้ lag ≥24 ชม. เท่านั้น · profile ปกติคำนวณจาก Train · fault injection ไม่แตะ Train · GroupKFold แยกบ้านตอนเทรน meta-classifier · ไม่มีการ normalize ด้วยสถิติจากอนาคต

## 4. โมเดล (CSI411) — 3 ตัว ทุกตัวเทียบ baseline
### Model 1 · NILM (Non-Intrusive Load Monitoring)
- **ทำไม**: บ้านจัดสรรติดมิเตอร์หลักได้ 1 ตัว/หลัง แต่ต้องการรู้ว่า "อะไรกินไฟ" และ "ตู้เย็นเสื่อมไหม"
- **Input**: หน้าต่าง aggregate 10 นาที (±1,2,3,6 ช่วง, diff, rolling mean/std/min/max, baseload, เวลา) **Output**: กำลังไฟ 9 ช่อง
- **โมเดล**: ExtraTreesRegressor multi-output ต่อบ้าน + ข้อจำกัดทางฟิสิกส์ (ผลรวมเครื่อง ≤ aggregate)
- **Baseline**: Fixed-share (สัดส่วนเฉลี่ยจาก train) · **Metric**: Estimation Accuracy (Kolter & Johnson), F1 on/off, MAE
- **ใช้ต่อ**: Appliance-health monitor — พลังงานตู้เย็นรายสัปดาห์ >1.5× ปกติ → แจ้ง "ตู้เย็นทำงานหนัก"

### Model 2 · Hybrid Anomaly Detection (Primary task)
- **ฟีเจอร์**: z เทียบโปรไฟล์บ้าน (ชั่วโมง×วันหยุด), z ของพีค, residual เทียบช่วงพยากรณ์ (P10–P90), rolling 3/6 ชม., การเปลี่ยนแปลงฉับพลัน, เวลา
- **ชั้น 1** Isolation Forest (unsupervised, train) · **ชั้น 2** Forecast residual · **ชั้น 3** HistGB meta-classifier เรียนจากเหตุจำลองใน validation
- **การประเมิน (Synthetic Fault Injection)** 5 ประเภทที่สมจริง: โหลดค้าง/แอร์ไม่ตัด (+0.7–2 kW, 3–10 ชม.), โหลดกระชาก, baseload drift (+0.15–0.4 kW, 1–3 วัน), ใช้ไฟกลางดึก, **มิเตอร์อ่านต่ำผิดปกติ (tamper)** — seed ต่างกันระหว่าง val/test
- **Baselines**: rule เดิม (≥4.5 kW, จาก anomaly_logs), Z-score, IF อย่างเดียว, residual อย่างเดียว
- **Metric ตรงต้นทุน**: PR-AUC (ข้อมูลไม่สมดุล), precision/recall, **ชั่วโมงแจ้งเตือนผิด/บ้าน/สัปดาห์** (ค่าช่าง), recall ระดับเหตุการณ์ต่อประเภท
- **XAI**: คำอธิบายเป็นภาษาคน (กี่เท่าของที่คาด, กี่ σ, นานกี่ชม., kWh ส่วนเกิน) + permutation importance + ปุ่ม "สแกนสด" แสดงปัจจัยหลักรายชั่วโมง

### Model 3 · Day-ahead Quantile Forecasting
- HistGradientBoosting 3 ตัว (quantile 0.1/0.5/0.9) บน lag 24/48/72/168, same-hour 7 วัน, สถิติวันก่อน/สัปดาห์ก่อน, ปฏิทิน, house + โปรไฟล์ train (prior ตอนข้อมูลขาด)
- Baselines: naive เมื่อวาน, seasonal naive สัปดาห์ก่อน, Ridge · Metric: MAE, MAE ช่วงพีค 17–21 น., interval coverage (ต้องใกล้ 80%)
- ใช้ใน: ช่วงปกติบนกราฟ, input ของ Model 2, พยากรณ์ภาระหม้อแปลงหมู่บ้าน

### Analytics · Behaviour Personas
K-Means บน shape รายวัน 24 มิติ (normalize) เลือก k ด้วย silhouette บน train, เทียบ rule baseline, วัด stability (ARI) → peer benchmark ที่ยุติธรรม (เทียบบ้านพฤติกรรมเดียวกัน) + behaviour drift (Jensen-Shannon)

## 5. Cyber Security (พื้นฐานตาม OWASP Top 10)
| ความเสี่ยง | การควบคุม | ทดสอบใน `tests/test_system.py` |
|---|---|---|
| A01 Broken access control / IDOR | RBAC 3 บทบาท + ตรวจสิทธิ์รายบ้านทุก endpoint, ลูกบ้านถูก pin บ้านตัวเองแม้แก้ query | `test_idor_blocked`, `test_resident_cannot_resolve` |
| A02 Crypto | scrypt salted hash, JWT HS256 key สุ่ม 256-bit (ไฟล์ 600), HttpOnly+SameSite=Strict cookie, HSTS เมื่อ HTTPS | `test_forged_token` |
| A03 Injection / XSS | SQL parameter binding 100%, whitelist enum/int bounds, escape ทุกข้อความ, CSP `script-src 'self'` | `test_input_validation`, `test_security_headers` |
| A04 Insecure design | What-if อยู่ในหน่วยความจำเท่านั้น, ลูกบ้านทำได้แค่ "รับทราบ" | — |
| A05 Misconfiguration | ปิด debug, error ทั่วไป, จำกัด body 64KB, static whitelist (กัน path traversal) | `test_path_traversal` |
| A07 Auth failures | lockout 5 ครั้ง/5 นาที, rate limit 240 req/นาที/IP, token 60 นาที, revoke ตอน logout, บังคับเปลี่ยนรหัสเริ่มต้น | `test_lockout` |
| A08 Integrity | **SHA-256 manifest ตรวจไฟล์โมเดลก่อน unpickle** (pickle รันโค้ดได้), CSRF double-submit, AI ตรวจมิเตอร์ค้าง/ค่าหาย | `test_csrf_required` |
| A09 Logging | audit_log: login, ถูกปฏิเสธ, CSRF reject, แก้ alert, rescan | หน้า Security Center |
| Privacy | data minimization ตามบทบาท, peer comparison ไม่ระบุตัวตนสำหรับลูกบ้าน | — |

## 6. นวัตกรรม (ไม่ใช่แค่ "ทำนายค่าไฟ")
1. **Hybrid detector ที่วัดผลได้จริง** ด้วย synthetic fault injection แทนการเดา label
2. **NILM → Appliance health**: รู้ว่าตู้เย็นเสื่อมจากมิเตอร์ตัวเดียว
3. **Energy-theft / meter-tamper & stuck-meter detection** — มุม cyber-physical security ของ smart grid
4. **Transformer-aware estate view**: โหลดรวมเทียบพิกัด 50 kVA + P90 ที่คาด + what-if ก่อนอนุมัติ EV charger
5. **Persona-based fair benchmarking + behaviour drift** (behavioural nudge)
6. **Replay mode** เล่นข้อมูลย้อนหลังเหมือนเรียลไทม์ + ปุ่มสแกนสด (Input→Inference→Explanation→Action ภายใน ~150 ms)
7. **Data-quality audit** ที่พบว่า 11.7% ของไฟล์เดิมเป็นค่าเติม → ป้องกันโมเดลเรียนรู้สิ่งผิด
8. **Offline-first**: ไม่มี CDN/DB server — demo ไม่มีวันล่ม

## 7. สคริปต์ Demo 5 นาที
1. Login `admin` → ผังหมู่บ้าน (Grid Status) → กด ▶ Replay ให้เห็นสีบ้านเปลี่ยนตามเวลา + เกจหม้อแปลง
2. คลิกงานแรกในคิว → modal: กราฟเหตุการณ์ vs ช่วงปกติ, XAI, kWh/บาท/CO₂, ข้อความ LINE → มอบหมาย `tech` → บันทึก
3. เข้าบ้าน A-02 → แท็บ NILM สลับ "AI vs มิเตอร์ย่อยจริง" → แท็บพฤติกรรม (persona, peer, คำแนะนำ) → กด "สแกน 7 วันล่าสุด"
4. AI Model Lab → ตาราง baseline vs ของเรา, PR curve, ตัวอย่างฉีดเหตุ, permutation importance, coverage 80%
5. คุณภาพข้อมูล (11.7% forward-fill) → Security Center (OWASP checklist, SHA-256, audit log) → logout แล้ว login `house02` ลองเปิด `/api/houses/3/series` = 403 และเห็นใน audit log
6. What-if: เพิ่ม EV charger 7.4 kW ช่วง 18–20 น. → ผลต่อค่าไฟและพีคหมู่บ้าน

## 8. ข้อจำกัด
- REFIT เป็นบ้านอังกฤษ (ใช้ฮีตเตอร์/ไม่มีแอร์เป็นหลัก) — ต้อง retrain ด้วยข้อมูลโครงการจริง (ระบบทำได้ด้วย `python run.py --rebuild`)
- เหตุผิดปกติที่ใช้ประเมินเป็นแบบจำลอง; ข้อมูลจริงมีเหตุที่ไม่มี label → precision จริงอาจต่าง จึงออกแบบสถานะ "แจ้งเตือนผิด" เป็น feedback loop
- ชื่อเครื่องใน NILM ระบุจาก signature (แก้ได้ใน `data/appliance_names.json`)
- บ้านที่พฤติกรรมเปลี่ยนมาก (เช่น A-02 ช่วงท้าย) จะถูกแจ้งเตือนถี่ → แสดงค่า drift และแนะนำ retrain
- การเตือน "สงสัยมิเตอร์ถูกดัดแปลง" เป็นข้อสังเกตให้ตรวจสอบ ไม่ใช่หลักฐานความผิด
