"""แสดงโมเดลที่เทรนแล้ว + ตัวเลขในสไลด์ ว่ามาจากตรงไหน (ใช้ตอนอาจารย์ขอดู)

รัน:  python scripts/show_models.py
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import joblib  # noqa: E402

ART = ROOT / "artifacts"
MODELS = ART / "models"


def line(t):
    print("\n" + "=" * 70 + f"\n{t}\n" + "=" * 70)


# 1) ไฟล์โมเดล + ตรวจ SHA-256 กับ manifest
line("1) ไฟล์โมเดลใน artifacts/models และการตรวจ SHA-256")
man = json.loads((ART / "model_manifest.json").read_text(encoding="utf-8"))
print(f"เทรนเมื่อ {man['created']} · scikit-learn {man['sklearn']} · threshold Hybrid = {man['threshold']:.3f}")
ok = 0
for name, meta in man["files"].items():
    p = MODELS / name
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    good = h == meta["sha256"]
    ok += good
    print(f"  {'OK ' if good else 'BAD'}  {name:<18} {meta['bytes'] / 1e6:5.1f} MB  sha256 {h[:16]}…")
print(f"ตรงกับ manifest {ok}/{len(man['files'])} ไฟล์ (ถ้าไม่ตรง ระบบจะไม่ยอมโหลดโมเดล)")

# 2) ข้างในไฟล์โมเดลมีอะไร
line("2) ข้างในไฟล์โมเดล")
a = joblib.load(MODELS / "anomaly.joblib")["det"]
print("Anomaly (anomaly.joblib) =", type(a).__name__)
print("  ชิ้นที่ 1 Isolation Forest :", a.iforest)
print("  ชิ้นที่ 2 Meta-classifier  :", a.meta)
print(f"  threshold ที่เลือกจาก Val : {a.threshold:.3f}")

f = joblib.load(MODELS / "forecast.joblib")
print("\nForecast (forecast.joblib) = 3 โมเดล quantile:", ", ".join(f["models"]))
print("  P50 :", f["models"]["p50"])
print("  baseline Ridge :", f["ridge"])

n = joblib.load(MODELS / "nilm_h1.joblib")
print("\nNILM (nilm_h1.joblib … บ้านละ 1 ไฟล์) =", n["model"])

# 3) ตัวเลขในสไลด์มาจาก metrics.json ตรงไหน
line("3) ตัวเลขในสไลด์ ← artifacts/metrics.json")
m = json.loads((ART / "metrics.json").read_text(encoding="utf-8"))
print(f"แบ่งข้อมูล: {m['split']}")

d = m["anomaly"]["detectors"]
print(f"\n[Anomaly] anomaly → detectors   (Test: {m['anomaly']['n_test_events']} เหตุ)")
print(f"  {'ตัวตรวจจับ':<44}{'PR-AUC':>8}{'F1':>8}{'แจ้งผิด':>9}")
for k, v in d.items():
    print(f"  {k:<44}{v['PR_AUC']:>8.3f}{v['F1']:>8.3f}{v['false_alarm_hours_per_house_week']:>9.1f}")
hy = d["Hybrid (IF + residual + meta-classifier)"]
print("  จับเหตุได้รายประเภท (event_recall_by_fault):",
      ", ".join(f"{k} {v:.0%}" for k, v in hy["event_recall_by_fault"].items()))

print("\n[NILM] nilm → overall_EA")
for k, v in m["nilm"]["overall_EA"].items():
    print(f"  {k:<44}{v:>8.3f}")

print("\n[Forecast] forecast → models")
for k, v in m["forecast"]["models"].items():
    print(f"  {k:<44} MAE {v['MAE']:.3f}  พีค {v['MAE_peak_17_21']:.3f}")
print(f"  ช่วง P10–P90 ครอบได้จริง {m['forecast']['interval_80_coverage_pct']}%")

line("สรุป: ชนะ baseline ทั้ง 3 โมเดล" if (
    all(hy["PR_AUC"] >= v["PR_AUC"] for v in d.values())
    and m["nilm"]["overall_EA"]["ExtraTrees window model (ours)"] > m["nilm"]["overall_EA"]["Fixed-share baseline"]
    and m["forecast"]["models"]["HistGB quantile (ours)"]["MAE"]
    < m["forecast"]["models"]["Seasonal naive (same hour last week)"]["MAE"]
) else "มีบางโมเดลไม่ชนะ baseline — ตรวจสอบ")
