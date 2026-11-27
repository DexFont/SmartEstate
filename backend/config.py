"""Central configuration. Every tunable constant lives here (no magic numbers in code)."""
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
PROCESSED_DIR = Path(os.environ.get("SE_PROCESSED_DIR", DATA_DIR / "processed"))   # house{N}_10min.csv
LEGACY_HOURLY = DATA_DIR / "raw" / "refit_hourly_summary_all.csv"                 # old pandas summary (for comparison)
LEGACY_ALERTS = DATA_DIR / "raw" / "anomaly_logs.csv"                            # old rule-based log (baseline)
APPLIANCE_NAMES = DATA_DIR / "appliance_names.json"                             # editable names per channel
ARTIFACTS = ROOT / "artifacts"
MODEL_DIR = ARTIFACTS / "models"
METRICS_FILE = ARTIFACTS / "metrics.json"
MANIFEST_FILE = ARTIFACTS / "model_manifest.json"
INSTANCE = ROOT / "instance"
DB_PATH = Path(os.environ.get("SE_DB_PATH", INSTANCE / "smart_estate.db"))
FRONTEND = ROOT / "frontend"

HOUSES = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15, 16, 17, 18, 19, 20, 21]   # REFIT has no house 14
N_APPL = 9
SEED = 42

# ---------- data quality ----------
MAX_HOUSE_W = 20_000          # > 20 kW on a single-phase home = physically implausible -> sensor error
MIN_SLOTS_PER_HOUR = 4        # need >= 4 of 6 ten-minute slots for an hourly value to be trusted
FLATLINE_HOURS = 6            # identical non-zero hourly value for >= 6 h  -> stuck meter / tamper suspect
ZERO_HOURS = 3                # whole-house exactly 0 W for >= 3 h          -> meter bypass / outage suspect

# ---------- chronological split (per house, no shuffling) ----------
SPLIT = (0.6, 0.2, 0.2)       # train / validation (threshold tuning) / test (reported once)

# ---------- estate & impact (editable assumptions, shown in UI) ----------
TRANSFORMER_KVA = float(os.environ.get("SE_TRANSFORMER_KVA", 50))
POWER_FACTOR = 0.9
TARIFF_THB_PER_KWH = float(os.environ.get("SE_TARIFF", 3.99))       # ค่าเฉลี่ย/หน่วย — อัปเดตตามประกาศ กกพ. งวดปัจจุบัน
EMISSION_KG_PER_KWH = float(os.environ.get("SE_EF", 0.4999))        # Grid EF (TGO) — อัปเดตตามประกาศ อบก. ล่าสุด
TECH_VISIT_COST_THB = 500     # cost of a false alarm (one technician visit) — used in cost-aware threshold

# ---------- security ----------
INSTANCE.mkdir(parents=True, exist_ok=True)
_key_file = INSTANCE / "secret.key"
if os.environ.get("SE_SECRET_KEY"):
    SECRET_KEY = os.environ["SE_SECRET_KEY"]
else:
    if not _key_file.exists():
        _key_file.write_text(secrets.token_hex(32))
        try:
            os.chmod(_key_file, 0o600)
        except OSError:
            pass
    SECRET_KEY = _key_file.read_text().strip()

JWT_ALG = "HS256"
JWT_TTL_MIN = 60
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_MIN = 5
RATE_LIMIT_PER_MIN = 240      # per IP for API calls
MAX_BODY_BYTES = 64 * 1024
COOKIE_SECURE = os.environ.get("SE_COOKIE_SECURE", "0") == "1"   # set 1 behind HTTPS
