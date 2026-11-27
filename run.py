"""One command to run everything:  python run.py
  1) builds the SQLite DB from data/processed if it does not exist
  2) trains models if artifacts are missing or were made with another scikit-learn version
  3) starts the web app on http://127.0.0.1:8000
Options: --rebuild (DB + models from scratch)  --retrain (models only)  --port 8000  --host 127.0.0.1
"""
import argparse
import json
import sys

if sys.version_info < (3, 9):
    sys.exit("ต้องใช้ Python 3.9 ขึ้นไป")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Thai text on Windows consoles
except Exception:
    pass

from backend import config  # noqa: E402


def need_training() -> bool:
    if not config.MANIFEST_FILE.exists() or not config.METRICS_FILE.exists():
        return True
    import sklearn
    m = json.loads(config.MANIFEST_FILE.read_text(encoding="utf-8"))
    if m.get("sklearn") != sklearn.__version__:
        print(f"! โมเดลถูกเทรนด้วย scikit-learn {m.get('sklearn')} แต่เครื่องนี้ใช้ {sklearn.__version__} -> เทรนใหม่")
        return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--retrain", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()

    if a.rebuild or not config.DB_PATH.exists():
        if not any(config.PROCESSED_DIR.glob("house*_10min.csv")):
            sys.exit(f"ไม่พบไฟล์ข้อมูลใน {config.PROCESSED_DIR}  (ต้องมี house1_10min.csv ... house21_10min.csv)")
        print("== STEP 1: สร้างฐานข้อมูล SQLite จาก REFIT ==")
        from backend import pipeline
        pipeline.build()
        a.retrain = True
    if a.retrain or need_training():
        print("== STEP 2: เทรนและประเมินโมเดล (3-5 นาที) ==")
        from backend import train
        train.main()

    from backend.app import app, init
    init()
    print(f"\n✅ เปิดเว็บ: http://{a.host}:{a.port}\n   admin / Admin@2026!   tech / Tech@2026!   house02 / House02@2026!\n")
    try:
        from waitress import serve          # production WSGI server if installed
        serve(app, host=a.host, port=a.port, threads=8)
    except ImportError:
        app.run(host=a.host, port=a.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
