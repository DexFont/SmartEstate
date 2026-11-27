"""STEP 3 - Web API + static frontend (Flask). Same origin -> no CORS needed (CORS is closed by default)."""
import json
import re
import time
from datetime import datetime, timezone

from flask.json.provider import DefaultJSONProvider
from flask import Flask, abort, g, jsonify, make_response, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import config, db, security as S, services as SV

class SafeJSON(DefaultJSONProvider):
    """browsers reject NaN in JSON -> always emit null; also handles numpy scalars."""
    ensure_ascii = False
    sort_keys = False

    def dumps(self, obj, **kw):
        return super().dumps(SV.clean_json(obj), **kw)

    @staticmethod
    def default(o):
        if hasattr(o, "item"):
            return o.item()
        return DefaultJSONProvider.default(o)


app = Flask(__name__, static_folder=None)
app.json = SafeJSON(app)
app.config.update(MAX_CONTENT_LENGTH=config.MAX_BODY_BYTES, JSON_AS_ASCII=False, PROPAGATE_EXCEPTIONS=False)
STORE = SV.ModelStore()
META = {}

ALERT_STATUSES = ("open", "in_progress", "resolved", "false_alarm", "archived")
SEVERITIES = ("critical", "warning", "info")
TYPES = ("stuck_on", "spike", "baseload", "night", "dropout", "flat", "cold_degradation")


def con():
    if "con" not in g:
        g.con = db.connect()
    return g.con


@app.teardown_appcontext
def _close(_):
    c = g.pop("con", None)
    if c is not None:
        c.close()


@app.before_request
def _guard():
    if request.path.startswith("/api/"):
        if S.rate_limited():
            return jsonify(error="คำขอถี่เกินไป กรุณารอสักครู่"), 429
        S.load_user()


@app.after_request
def _headers(resp):
    return S.security_headers(resp)


@app.errorhandler(Exception)
def _err(e):
    if isinstance(e, HTTPException):
        return jsonify(error=e.description if e.code == 400 else e.name), e.code
    app.logger.exception("unhandled")
    return jsonify(error="เกิดข้อผิดพลาดภายใน"), 500          # never leak stack traces


def body() -> dict:
    if not request.is_json:
        abort(415)
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        abort(400, "invalid JSON")
    return d


def now_ts():
    return S.q_int("ts", META["default_ts"], META["min_ts"], META["max_ts"])


def time_range(default_days):
    end = S.q_int("end", META["default_ts"], META["min_ts"], META["max_ts"] + 86400)
    start = S.q_int("start", end - default_days * 86400, META["min_ts"] - 86400, end)
    if end - start > 800 * 86400:
        abort(400, "range too large")
    return start, end


# ============================================================ auth
@app.post("/api/auth/login")
def login():
    d = body()
    u, status = S.authenticate(str(d.get("username", ""))[:40], d.get("password", ""))
    if status != "ok":
        S.audit("login_failed" if status == "invalid" else "login_locked", d.get("username", "")[:40], False,
                user={"username": str(d.get("username", ""))[:40], "role": "-"})
        msg = "บัญชีถูกล็อกชั่วคราว (ล็อกอินผิดเกินกำหนด) ลองใหม่ใน 5 นาที" if status == "locked" else "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"
        return jsonify(error=msg), 401 if status == "invalid" else 423
    user = {"username": u["username"], "role": u["role"], "house_id": u["house_id"]}
    S.audit("login", "", True, user=user)
    resp = make_response(jsonify(user={**user, "display": u["display"], "must_change": bool(u["must_change"])}))
    return S.set_session_cookies(resp, S.issue_token(user))


@app.post("/api/auth/logout")
@S.login_required
def logout():
    S.revoke(g.user["jti"])
    S.audit("logout")
    return S.clear_session(make_response(jsonify(ok=True)))


@app.get("/api/auth/me")
@S.login_required
def me():
    u = con().execute("SELECT username, role, house_id, display, must_change FROM users WHERE username=?",
                      (g.user["username"],)).fetchone()
    return jsonify(user={**dict(u), "must_change": bool(u["must_change"])})


@app.post("/api/auth/password")
@S.login_required
def change_password():
    d = body()
    u, st = S.authenticate(g.user["username"], d.get("old", ""))
    if st != "ok":
        S.audit("password_change", "", False)
        return jsonify(error="รหัสผ่านเดิมไม่ถูกต้อง"), 400
    new = d.get("new", "")
    if not isinstance(new, str) or not S.PW_POLICY.match(new):
        return jsonify(error="รหัสผ่านใหม่ต้องยาว 10+ ตัว มีตัวพิมพ์ใหญ่ เล็ก ตัวเลข และสัญลักษณ์"), 400
    with db.session() as c:
        c.execute("UPDATE users SET pw_hash=?, must_change=0 WHERE username=?", (S.hash_password(new), g.user["username"]))
    S.audit("password_change")
    return jsonify(ok=True)


# ============================================================ meta / estate
@app.get("/api/health")
def health():
    return jsonify(ok=True, models_ok=STORE.ok)


@app.get("/api/meta")
@S.login_required
def meta():
    return jsonify({**META, "models_ok": STORE.ok, "user": g.user})


@app.get("/api/estate/snapshot")
@S.roles("admin", "technician")
def estate_snapshot():
    return jsonify(SV.snapshot(con(), now_ts(), META["threshold"]))


@app.get("/api/estate/series")
@S.roles("admin", "technician")
def estate_series():
    return jsonify(SV.estate_series(con(), *time_range(14)))


@app.get("/api/estate/heatmap")
@S.roles("admin", "technician")
def estate_heatmap():
    return jsonify(SV.estate_heatmap(con(), *time_range(56)))


@app.get("/api/estate/summary")
@S.roles("admin", "technician")
def estate_summary():
    return jsonify(SV.summary(con(), now_ts()))


# ============================================================ houses
@app.get("/api/houses")
@S.login_required
def houses():
    rs = SV.rows(con(), "SELECT house_id, code, zone, persona, coverage, start_ts, end_ts, split_val_ts, split_test_ts "
                        "FROM houses ORDER BY grid_r, grid_c")
    return jsonify([r for r in rs if S.can_view_house(r["house_id"])])


@app.get("/api/houses/<int:h>/series")
@S.login_required
def house_series(h):
    S.require_house(h)
    return jsonify(SV.house_series(con(), h, *time_range(14)))


@app.get("/api/houses/<int:h>/nilm")
@S.login_required
def house_nilm(h):
    S.require_house(h)
    return jsonify(SV.house_nilm(con(), h, *time_range(14)))


@app.get("/api/houses/<int:h>/insights")
@S.login_required
def house_insights(h):
    S.require_house(h)
    return jsonify(SV.house_insights(con(), h, now_ts(), META["threshold"]))


@app.post("/api/houses/<int:h>/rescan")
@S.login_required
def house_rescan(h):
    S.require_house(h)
    if not STORE.ok:
        return jsonify(error="โมเดลไม่ผ่านการตรวจสอบความสมบูรณ์ (integrity) จึงไม่ถูกโหลด", problems=STORE.problems), 503
    d = body()
    end = d.get("end", META["default_ts"])
    if not isinstance(end, int) or not META["min_ts"] <= end <= META["max_ts"]:
        abort(400, "bad end")
    t = time.perf_counter()
    out = SV.rescan(STORE, con(), h, end)
    out["latency_ms"] = round((time.perf_counter() - t) * 1000)
    S.audit("model_rescan", f"house {h}")
    return jsonify(out)


# ============================================================ alerts (decision -> action workflow)
@app.get("/api/alerts")
@S.login_required
def alerts():
    where, params = [], []
    st = S.q_enum("status", ALERT_STATUSES + ("active", "all"), "active")
    if st == "active":
        where.append("a.status IN ('open','in_progress')")
    elif st != "all":
        where.append("a.status=?"); params.append(st)
    sev = S.q_enum("severity", SEVERITIES)
    if sev:
        where.append("a.severity=?"); params.append(sev)
    typ = S.q_enum("type", TYPES)
    if typ:
        where.append("a.type=?"); params.append(typ)
    h = S.q_int("house", None, 1, 21)
    if g.user["role"] == "resident":
        h = g.user["house_id"]                       # residents are pinned to their own house
    if h:
        S.require_house(h)
        where.append("a.house_id=?"); params.append(h)
    limit = S.q_int("limit", 100, 1, 500)
    offset = S.q_int("offset", 0, 0, 100000)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = con().execute(f"SELECT COUNT(*) FROM alerts a {w}", params).fetchone()[0]
    rs = SV.rows(con(), f"SELECT a.*, h.code FROM alerts a JOIN houses h USING(house_id) {w} "
                        "ORDER BY CASE a.status WHEN 'open' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END, "
                        "CASE a.severity WHEN 'critical' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, a.ts_start DESC "
                        "LIMIT ? OFFSET ?", params + [limit, offset])
    hw, hp = ("WHERE house_id=?", [h]) if h else ("", [])
    counts = dict(con().execute(f"SELECT status, COUNT(*) FROM alerts {hw} GROUP BY status", hp).fetchall())
    return jsonify(total=total, items=rs, counts=counts)


@app.patch("/api/alerts/<int:aid>")
@S.login_required
def update_alert(aid):
    a = con().execute("SELECT * FROM alerts WHERE id=?", (aid,)).fetchone()
    if a is None:
        abort(404)
    S.require_house(a["house_id"])
    d = body()
    allowed = {"admin": ALERT_STATUSES, "technician": ("in_progress", "resolved", "false_alarm"),
               "resident": ("in_progress",)}[g.user["role"]]          # resident can only acknowledge
    status = d.get("status", a["status"])
    if status not in allowed:
        S.audit("alert_update_denied", f"alert {aid}", False)
        return jsonify(error="สถานะนี้ไม่อนุญาตสำหรับบทบาทของคุณ"), 403
    note = d.get("note", a["note"])
    if note is not None and (not isinstance(note, str) or len(note) > 500):
        abort(400, "note too long")
    assignee = d.get("assignee", a["assignee"])
    if assignee is not None and (not isinstance(assignee, str) or not re.fullmatch(r"[\w .-]{0,40}", assignee)):
        abort(400, "bad assignee")
    if g.user["role"] == "resident":
        assignee = a["assignee"]
    con().execute("UPDATE alerts SET status=?, note=?, assignee=?, updated_by=?, updated_at=? WHERE id=?",
                  (status, note, assignee, g.user["username"], datetime.now(timezone.utc).isoformat(timespec="seconds"), aid))
    con().commit()
    S.audit("alert_update", f"alert {aid} -> {status}")
    return jsonify(SV.rows(con(), "SELECT a.*, h.code FROM alerts a JOIN houses h USING(house_id) WHERE id=?", (aid,))[0])


# ============================================================ evidence / quality / security
@app.get("/api/models/metrics")
@S.login_required
def model_metrics():
    m = SV.load_metrics()
    if g.user["role"] == "resident":                 # residents see aggregate evidence, not other houses' details
        m = {**m, "nilm": {k: v for k, v in m.get("nilm", {}).items() if k != "per_house"},
             "forecast": {k: v for k, v in m.get("forecast", {}).items() if k not in ("per_house", "sample")},
             "persona": {k: v for k, v in m.get("persona", {}).items() if k not in ("house_mix", "drift_js")},
             "anomaly": {k: v for k, v in m.get("anomaly", {}).items() if k != "example"}}
    return jsonify(m)


@app.get("/api/quality")
@S.roles("admin", "technician")
def quality():
    dq = json.loads((config.ARTIFACTS / "data_quality.json").read_text(encoding="utf-8"))
    hs = SV.rows(con(), "SELECT house_id, code, coverage, start_ts, end_ts FROM houses ORDER BY grid_r, grid_c")
    legacy = SV.rows(con(), "SELECT house_id, COUNT(*) n, SUM(severity LIKE 'High%') high FROM legacy_alerts GROUP BY house_id")
    return jsonify(houses=hs, per_house=dq["per_house"], legacy_audit=dq["legacy_hourly_audit"], legacy_alerts=legacy,
                   rules={"max_house_w": config.MAX_HOUSE_W, "flatline_h": config.FLATLINE_HOURS,
                          "zero_h": config.ZERO_HOURS, "min_slots": config.MIN_SLOTS_PER_HOUR})


@app.get("/api/security/status")
@S.roles("admin")
def sec_status():
    fails = con().execute("SELECT COUNT(*) FROM audit_log WHERE ok=0 AND at > datetime('now','-1 day')").fetchone()[0]
    return jsonify(models_ok=STORE.ok, model_problems=STORE.problems,
                   model_files={k: {"sha256": v["sha256"][:16] + "…", "bytes": v["bytes"]}
                                for k, v in STORE.manifest.get("files", {}).items()},
                   cookie_secure=config.COOKIE_SECURE, jwt_ttl_min=config.JWT_TTL_MIN, lockout=config.LOGIN_MAX_FAILS,
                   rate_limit=config.RATE_LIMIT_PER_MIN, failed_events_24h=fails,
                   default_passwords=con().execute("SELECT COUNT(*) FROM users WHERE must_change=1").fetchone()[0])


@app.get("/api/security/audit")
@S.roles("admin")
def sec_audit():
    limit = S.q_int("limit", 100, 1, 500)
    return jsonify(SV.rows(con(), "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)))


# ============================================================ what-if
@app.post("/api/whatif")
@S.login_required
def whatif():
    d = body()
    h = d.get("house_id")
    if not isinstance(h, int):
        abort(400, "bad house_id")
    S.require_house(h)
    items = d.get("items", [])
    if not isinstance(items, list) or len(items) > 12:
        abort(400, "bad items")
    clean = []
    for it in items:
        if not isinstance(it, dict):
            abort(400, "bad item")
        w, hrs = it.get("watts"), it.get("hours")
        if not isinstance(w, (int, float)) or not 0 < w <= 10000:
            abort(400, "watts must be 1-10000")
        if not isinstance(hrs, list) or not all(isinstance(x, int) and 0 <= x <= 23 for x in hrs) or len(hrs) > 24:
            abort(400, "bad hours")
        duty = it.get("duty", 1.0)
        if not isinstance(duty, (int, float)) or not 0 < duty <= 1:
            abort(400, "bad duty")
        clean.append({"watts": float(w), "hours": sorted(set(hrs)), "duty": float(duty)})
    shift = d.get("shift")
    if shift is not None:
        if not (isinstance(shift, dict) and all(isinstance(shift.get(k), int) and 0 <= shift[k] <= 23
                                                for k in ("from_hour", "to_hour"))
                and isinstance(shift.get("kw"), (int, float)) and 0 <= shift["kw"] <= 10):
            abort(400, "bad shift")
    end = META["default_ts"]
    return jsonify(SV.whatif(con(), h, end, clean, shift))


# ============================================================ frontend
@app.get("/")
def index():
    return send_from_directory(config.FRONTEND, "index.html")


@app.get("/<path:p>")
def static_files(p):
    if not re.fullmatch(r"(css|js|img)/[\w.-]+", p):
        abort(404)
    return send_from_directory(config.FRONTEND, p)


def init():
    with db.session() as c:
        db.init_schema(c)
        S.seed_users(c)
        META.update(SV.meta(c))
