"""Security layer (cyber-security foundations, mapped to OWASP Top 10 in docs/DESIGN.md).

A01 Broken access control  -> RBAC decorators + per-house object check (resident can only read own house, IDOR-safe)
A02 Cryptographic failures -> scrypt/PBKDF2 password hashes (werkzeug), HS256 JWT with random 256-bit key, HttpOnly cookie
A03 Injection              -> parameterised SQL everywhere, strict input validation (whitelists, int/date bounds)
A04 Insecure design        -> what-if simulation is in-memory only (cannot write to the dataset)
A05 Misconfiguration       -> security headers + CSP, debug off, generic errors, request size limit
A07 Auth failures          -> lockout after N failed logins, rate limiting, token expiry, logout revocation (jti)
A08 Integrity failures     -> SHA-256 manifest check before loading any model file; CSRF double-submit token
A09 Logging & monitoring   -> audit_log table (logins, denials, changes) visible to admin
"""
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from functools import wraps

import jwt
from flask import abort, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from . import config, db

COOKIE = "se_session"
CSRF_COOKIE = "se_csrf"
_revoked: set = set()
_hits: dict = defaultdict(deque)
PW_POLICY = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[^A-Za-z0-9]).{10,64}$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


# ------------------------------------------------------------------ helpers
def client_ip() -> str:
    return request.remote_addr or "?"


def audit(action: str, target: str = "", ok: bool = True, user=None):
    u = user or getattr(g, "user", None) or {}
    with db.session() as con:
        con.execute("INSERT INTO audit_log(username,role,ip,action,target,ok) VALUES (?,?,?,?,?,?)",
                    (u.get("username", "-"), u.get("role", "-"), client_ip(), action, str(target)[:200], int(ok)))


def hash_password(pw: str) -> str:
    return generate_password_hash(pw)          # scrypt (werkzeug>=3) / pbkdf2 fallback, salted


def seed_users(con):
    if con.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
        return
    users = [("admin", "Admin@2026!", "admin", None, "นิติบุคคลหมู่บ้าน"),
             ("tech", "Tech@2026!", "technician", None, "ช่างประจำโครงการ")]
    houses = con.execute("SELECT house_id, code FROM houses ORDER BY grid_r, grid_c").fetchall()
    for h, code in houses:
        users.append((f"house{h:02d}", f"House{h:02d}@2026!", "resident", h, f"ลูกบ้าน {code}"))
    con.executemany("INSERT INTO users(username,pw_hash,role,house_id,display,must_change) VALUES (?,?,?,?,?,1)",
                    [(u, hash_password(p), r, h, d) for u, p, r, h, d in users])


# ------------------------------------------------------------------ tokens
def issue_token(user) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": user["username"], "role": user["role"], "house_id": user["house_id"],
               "jti": uuid.uuid4().hex, "iat": now, "exp": now + timedelta(minutes=config.JWT_TTL_MIN)}
    return jwt.encode(payload, config.SECRET_KEY, algorithm=config.JWT_ALG)


def decode_token(tok: str):
    try:
        p = jwt.decode(tok, config.SECRET_KEY, algorithms=[config.JWT_ALG],
                       options={"require": ["exp", "iat", "sub", "jti"]})
    except jwt.PyJWTError:
        return None
    if p["jti"] in _revoked:
        return None
    return {"username": p["sub"], "role": p["role"], "house_id": p["house_id"], "jti": p["jti"], "exp": p["exp"]}


def set_session_cookies(resp, token):
    kw = dict(httponly=True, samesite="Strict", secure=config.COOKIE_SECURE, max_age=config.JWT_TTL_MIN * 60, path="/")
    resp.set_cookie(COOKIE, token, **kw)
    resp.set_cookie(CSRF_COOKIE, secrets.token_urlsafe(24), samesite="Strict", secure=config.COOKIE_SECURE,
                    max_age=config.JWT_TTL_MIN * 60, path="/")        # readable by JS (double-submit)
    return resp


def clear_session(resp):
    resp.delete_cookie(COOKIE, path="/")
    resp.delete_cookie(CSRF_COOKIE, path="/")
    return resp


def revoke(jti):
    _revoked.add(jti)


# ------------------------------------------------------------------ login with lockout
def authenticate(username: str, password: str):
    if not USERNAME_RE.match(username or "") or not isinstance(password, str) or len(password) > 128:
        return None, "invalid"
    with db.session() as con:
        u = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if u is None:
            check_password_hash(hash_password("dummy-password"), password or "")   # equalise timing
            return None, "invalid"
        if u["locked_until"] and u["locked_until"] > time.time():
            return None, "locked"
        if not check_password_hash(u["pw_hash"], password):
            fails = u["failed"] + 1
            lock = time.time() + config.LOGIN_LOCK_MIN * 60 if fails >= config.LOGIN_MAX_FAILS else 0
            con.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?",
                        (0 if lock else fails, lock, u["id"]))
            return None, "locked" if lock else "invalid"
        con.execute("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (u["id"],))
        return dict(u), "ok"


# ------------------------------------------------------------------ request guards
def rate_limited() -> bool:
    now = time.time()
    q = _hits[client_ip()]
    while q and q[0] < now - 60:
        q.popleft()
    q.append(now)
    return len(q) > config.RATE_LIMIT_PER_MIN


def load_user():
    g.user = None
    tok = request.cookies.get(COOKIE)
    if tok:
        g.user = decode_token(tok)


def csrf_ok() -> bool:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    c = request.cookies.get(CSRF_COOKIE)
    h = request.headers.get("X-CSRF-Token")
    return bool(c and h and secrets.compare_digest(c, h))


def login_required(fn):
    @wraps(fn)
    def w(*a, **k):
        if not g.get("user"):
            return jsonify(error="กรุณาเข้าสู่ระบบ"), 401
        if not csrf_ok():
            audit("csrf_reject", request.path, False)
            return jsonify(error="CSRF token ไม่ถูกต้อง"), 403
        return fn(*a, **k)
    return w


def roles(*allowed):
    def deco(fn):
        @wraps(fn)
        @login_required
        def w(*a, **k):
            if g.user["role"] not in allowed:
                audit("forbidden_role", request.path, False)
                return jsonify(error="ไม่มีสิทธิ์เข้าถึง"), 403
            return fn(*a, **k)
        return w
    return deco


def can_view_house(house_id: int) -> bool:
    u = g.user
    return u["role"] in ("admin", "technician") or u["house_id"] == house_id


def require_house(house_id: int):
    if house_id not in config.HOUSES:
        abort(404)
    if not can_view_house(house_id):
        audit("forbidden_house", f"house {house_id}", False)       # IDOR attempt is logged
        abort(403)


# ------------------------------------------------------------------ input validation
def q_int(name, default=None, lo=None, hi=None):
    v = request.args.get(name)
    if v is None or v == "":
        return default
    if not re.fullmatch(r"-?\d{1,12}", v):
        abort(400, f"bad {name}")
    v = int(v)
    if (lo is not None and v < lo) or (hi is not None and v > hi):
        abort(400, f"{name} out of range")
    return v


def q_enum(name, allowed, default=None):
    v = request.args.get(name, default)
    if v is not None and v not in allowed:
        abort(400, f"bad {name}")
    return v


def security_headers(resp):
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    if config.COOKIE_SECURE:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    resp.headers.pop("Server", None)
    return resp
