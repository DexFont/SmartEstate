"""End-to-end + security tests.  Run:  python -m unittest tests/test_system.py -v   (after `python run.py` built the DB)"""
import json
import time
import unittest

from backend import config, db
from backend.app import app, init

init()


def login(c, u, p):
    r = c.post("/api/auth/login", json={"username": u, "password": p})
    csrf = c.get_cookie("se_csrf")
    return r, (csrf.value if csrf else "")


class SystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with db.session() as con:      # make sure demo accounts are unlocked
            con.execute("UPDATE users SET failed=0, locked_until=0")

    def setUp(self):
        self.c = app.test_client()

    # ---------------- functional
    def test_admin_endpoints(self):
        r, _ = login(self.c, "admin", "Admin@2026!")
        self.assertEqual(r.status_code, 200)
        for u in ["/api/meta", "/api/estate/snapshot", "/api/estate/summary", "/api/estate/series", "/api/houses",
                  "/api/houses/2/series", "/api/houses/2/nilm", "/api/houses/2/insights", "/api/alerts",
                  "/api/models/metrics", "/api/quality", "/api/security/status"]:
            r = self.c.get(u)
            self.assertEqual(r.status_code, 200, u)
            self.assertNotIn(b"NaN", r.data, u)          # browsers reject NaN in JSON

    def test_live_inference(self):
        _, csrf = login(self.c, "tech", "Tech@2026!")
        r = self.c.post("/api/houses/5/rescan", json={}, headers={"X-CSRF-Token": csrf})
        self.assertEqual(r.status_code, 200)
        self.assertGreater(len(r.json["prob"]), 100)

    def test_models_beat_baselines(self):
        m = json.loads(config.METRICS_FILE.read_text(encoding="utf-8"))
        d = m["anomaly"]["detectors"]
        hy = d["Hybrid (IF + residual + meta-classifier)"]["PR_AUC"]
        self.assertTrue(all(hy >= v["PR_AUC"] for v in d.values()))
        f = m["forecast"]["models"]
        self.assertLess(f["HistGB quantile (ours)"]["MAE"], f["Seasonal naive (same hour last week)"]["MAE"])
        n = m["nilm"]["overall_EA"]
        self.assertGreater(n["ExtraTrees window model (ours)"], n["Fixed-share baseline"])

    # ---------------- security
    def test_requires_login(self):
        self.assertEqual(self.c.get("/api/houses").status_code, 401)

    def test_idor_blocked(self):
        login(self.c, "house02", "House02@2026!")
        self.assertEqual(self.c.get("/api/houses/2/series").status_code, 200)
        self.assertEqual(self.c.get("/api/houses/3/series").status_code, 403)
        self.assertEqual(self.c.get("/api/estate/snapshot").status_code, 403)
        items = self.c.get("/api/alerts?house=5").json["items"]
        self.assertTrue(all(a["house_id"] == 2 for a in items))

    def test_csrf_required(self):
        login(self.c, "admin", "Admin@2026!")
        r = self.c.post("/api/whatif", json={"house_id": 2, "items": []})
        self.assertEqual(r.status_code, 403)

    def test_input_validation(self):
        _, csrf = login(self.c, "admin", "Admin@2026!")
        self.assertEqual(self.c.get("/api/houses/2/series?start=1 OR 1=1").status_code, 400)
        self.assertEqual(self.c.get("/api/alerts?status=open' OR '1'='1").status_code, 400)
        r = self.c.post("/api/whatif", json={"house_id": 2, "items": [{"watts": 1e9, "hours": [1]}]},
                        headers={"X-CSRF-Token": csrf})
        self.assertEqual(r.status_code, 400)

    def test_forged_token(self):
        self.c.set_cookie("se_session", "eyJhbGciOiJub25lIn0.eyJzdWIiOiJhZG1pbiJ9.")
        self.assertEqual(self.c.get("/api/houses").status_code, 401)

    def test_resident_cannot_resolve(self):
        _, csrf = login(self.c, "house02", "House02@2026!")
        aid = self.c.get("/api/alerts?limit=1").json["items"][0]["id"]
        r = self.c.patch(f"/api/alerts/{aid}", json={"status": "resolved"}, headers={"X-CSRF-Token": csrf})
        self.assertEqual(r.status_code, 403)

    def test_security_headers(self):
        r = self.c.get("/")
        self.assertIn("default-src 'self'", r.headers["Content-Security-Policy"])
        self.assertEqual(r.headers["X-Frame-Options"], "DENY")

    def test_lockout(self):
        for _ in range(config.LOGIN_MAX_FAILS):
            login(self.c, "house03", "wrong-password")
        r, _ = login(self.c, "house03", "House03@2026!")
        self.assertEqual(r.status_code, 423)
        with db.session() as con:
            con.execute("UPDATE users SET failed=0, locked_until=0 WHERE username='house03'")

    def test_path_traversal(self):
        self.assertEqual(self.c.get("/js/../../backend/config.py").status_code, 404)


if __name__ == "__main__":
    unittest.main()
