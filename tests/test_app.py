"""End-to-end tests.  Run:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from datetime import timedelta

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_PATH"] = os.path.join(_tmp, "test.db")
os.environ["ENABLE_SIMULATOR"] = "0"
os.environ["SECRET_KEY"] = "test-secret"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app as app_module          # noqa: E402
import services as sv             # noqa: E402
from config import Config         # noqa: E402
from ml.predict import hub        # noqa: E402


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.testing = True

    def setUp(self):
        app_module._hits.clear()          # reset the login/chat rate limiter between tests
        self.c = self.app.test_client()
        self.c.get("/")

    def token(self):
        with self.c.session_transaction() as s:
            return s["csrf"]

    def post(self, url, json=None, **kw):
        return self.c.post(url, json=json or {}, headers={"X-CSRF-Token": self.token()}, **kw)

    def login(self, email=Config.DEMO_EMAIL, pw=Config.DEMO_PASSWORD):
        r = self.c.post("/login", data={"email": email, "password": pw, "csrf_token": self.token()})
        self.assertEqual(r.status_code, 302, r.data[:200])

    def free_slot(self, lot_id, hours=1, vehicle="car", start=None):
        start = start or sv.s(sv.suggest_start(self.app_lot(lot_id)))
        d = self.c.get(f"/api/lots/{lot_id}/slots?start={start.replace(' ', 'T')}&hours={hours}&vehicle_type={vehicle}").get_json()
        return d, start

    def app_lot(self, lot_id):
        import db as dbm
        c = dbm.connect()
        try:
            return c.execute("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone()
        finally:
            c.close()


class PagesAndSecurity(Base):
    def test_pages_render(self):
        for url in ["/", "/lots", "/lot/1", "/login", "/register", "/health", "/manifest.webmanifest"]:
            self.assertEqual(self.c.get(url).status_code, 200, url)
        self.assertEqual(self.c.get("/nope").status_code, 404)
        self.assertEqual(self.c.get("/api/nope").get_json()["error"], "Not found")

    def test_protected_pages_redirect(self):
        self.assertEqual(self.c.get("/dashboard").status_code, 302)
        self.assertEqual(self.c.get("/admin").status_code, 302)
        self.assertEqual(self.c.get("/api/bookings").status_code, 401)

    def test_csrf_enforced(self):
        r = self.c.post("/api/chat", json={"message": "hi"})
        self.assertEqual(r.status_code, 400)
        r = self.post("/api/chat", {"message": "hi"})
        self.assertEqual(r.status_code, 200)

    def test_security_headers(self):
        h = self.c.get("/").headers
        self.assertIn("script-src 'self'", h["Content-Security-Policy"])
        self.assertEqual(h["X-Frame-Options"], "DENY")

    def test_register_login_logout(self):
        r = self.c.post("/register", data={"name": "Test User", "email": "t1@example.com", "password": "abc12345", "csrf_token": self.token()})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.c.get("/dashboard").status_code, 200)
        self.c.post("/logout", data={"csrf_token": self.token()})
        self.assertEqual(self.c.get("/dashboard").status_code, 302)
        r = self.c.post("/login", data={"email": "t1@example.com", "password": "wrong", "csrf_token": self.token()})
        self.assertEqual(r.status_code, 401)
        r = self.c.post("/register", data={"name": "X", "email": "bad", "password": "short", "csrf_token": self.token()})
        self.assertEqual(r.status_code, 400)

    def test_open_redirect_blocked(self):
        r = self.c.post("/login", data={"email": Config.DEMO_EMAIL, "password": Config.DEMO_PASSWORD, "next": "//evil.com", "csrf_token": self.token()})
        self.assertEqual(r.headers["Location"], "/dashboard")


class PublicAPI(Base):
    def test_lots(self):
        lots = self.c.get("/api/lots").get_json()["lots"]
        self.assertEqual(len(lots), 5)
        for l in lots:
            self.assertEqual(l["free"] + l["occupied"] + l["reserved"] + l["blocked"], l["capacity"])
            self.assertTrue(0.85 <= l["multiplier"] <= 2.0)
            self.assertEqual(len(l["forecast"]), 7)

    def test_forecast_and_whatif(self):
        a = self.c.get("/api/lots/1/forecast?hours=12&rain=0&event=0").get_json()
        b = self.c.get("/api/lots/1/forecast?hours=12&rain=1&event=1").get_json()
        self.assertEqual(len(a["points"]), 13)
        self.assertGreater(sum(p["occ"] for p in b["points"]), sum(p["occ"] for p in a["points"]))

    def test_slots_and_recs(self):
        d, _ = self.free_slot(3)
        self.assertEqual(len(d["slots"]), 72)
        self.assertTrue(d["recs"])
        self.assertTrue(all(r["reasons"] for r in d["recs"]))
        self.assertGreater(d["suggested_hours"], 0)

    def test_chat(self):
        r = self.post("/api/chat", {"message": "parking kahan milegi"}).get_json()
        self.assertEqual(r["intent"], "find_parking")
        r = self.post("/api/chat", {"message": "qwertyzxcv"}).get_json()
        self.assertEqual(r["intent"], "unknown")

    def test_admin_forbidden_for_users(self):
        self.assertEqual(self.c.get("/api/admin/overview").status_code, 401)
        self.login()
        self.assertEqual(self.c.get("/api/admin/overview").status_code, 403)
        self.assertEqual(self.c.get("/admin").status_code, 403)


class BookingFlow(Base):
    def test_full_lifecycle(self):
        self.login()
        d, start = self.free_slot(3)
        slot = d["recs"][0]["slot_id"]
        body = {"lot_id": 3, "slot_id": slot, "start": start.replace(" ", "T"), "hours": 2, "vehicle_no": "rj 14 cv 0001", "vehicle_type": "car"}
        r = self.post("/api/bookings", body)
        self.assertEqual(r.status_code, 201, r.get_json())
        b = r.get_json()
        self.assertEqual(b["status"], "reserved")
        self.assertEqual(b["vehicle_no"], "RJ14CV0001")
        code = b["code"]
        # same bay again is refused, same vehicle again is refused
        self.assertEqual(self.post("/api/bookings", body).status_code, 409)
        other = next(r_["slot_id"] for r_ in d["recs"] if r_["slot_id"] != slot)
        self.assertEqual(self.post("/api/bookings", {**body, "slot_id": other}).status_code, 409)
        # ticket page + QR
        t = self.c.get(f"/ticket/{code}")
        self.assertEqual(t.status_code, 200)
        self.assertIn(b"<svg", t.data)
        # check in, extend, check out
        r = self.post(f"/api/bookings/{code}/checkin")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(r.get_json()["status"], "active")
        r = self.post(f"/api/bookings/{code}/extend", {"hours": 1})
        self.assertEqual(r.status_code, 200)
        self.assertAlmostEqual(r.get_json()["hours"], 3.0)
        r = self.post(f"/api/bookings/{code}/checkout", {"method": "upi"})
        self.assertEqual(r.status_code, 200, r.get_json())
        out = r.get_json()
        self.assertEqual(out["booking"]["status"], "completed")
        self.assertGreaterEqual(out["bill"]["total"], Config.BOOKING_FEE + 1)
        self.assertEqual(out["bill"]["overstay_min"], 0)
        # dashboard API sees it
        mine = self.c.get("/api/bookings").get_json()
        self.assertTrue(any(x["code"] == code for x in mine["bookings"]))

    def test_cancel_is_free_early(self):
        self.login()
        d, start = self.free_slot(4)
        later = (sv.parse(start) + timedelta(hours=5))
        d, _ = self.free_slot(4, start=sv.s(later))
        r = self.post("/api/bookings", {"lot_id": 4, "slot_id": d["recs"][0]["slot_id"], "start": sv.s(later).replace(" ", "T"), "hours": 1,
                                        "vehicle_no": "DL1CAB1234", "vehicle_type": "car"})
        self.assertEqual(r.status_code, 201, r.get_json())
        code = r.get_json()["code"]
        self.assertEqual(self.post(f"/api/bookings/{code}/checkin").status_code, 400)   # too early
        r = self.post(f"/api/bookings/{code}/cancel").get_json()
        self.assertEqual(r["fee"], 0.0)
        self.assertEqual(r["booking"]["status"], "cancelled")

    def test_validation_rules(self):
        self.login()
        d, start = self.free_slot(3)
        slots = d["slots"]
        ev = next(s for s in slots if s["kind"] == "ev")
        acc = next(s for s in slots if s["kind"] == "accessible")
        base = {"lot_id": 3, "start": start.replace(" ", "T"), "hours": 1, "vehicle_no": "MH12AB1234", "vehicle_type": "car"}
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": ev["id"]}).status_code, 400)
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": acc["id"]}).status_code, 400)
        std = d["recs"][0]["slot_id"]
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": std, "vehicle_no": "123"}).status_code, 400)
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": std, "hours": 99}).status_code, 400)
        past = sv.s(sv.now() - timedelta(hours=3)).replace(" ", "T")
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": std, "start": past}).status_code, 400)
        self.assertEqual(self.post("/api/bookings", {**base, "slot_id": 999999}).status_code, 404)

    def test_other_users_ticket_hidden(self):
        self.login()
        d, start = self.free_slot(3)
        r = self.post("/api/bookings", {"lot_id": 3, "slot_id": d["recs"][1]["slot_id"], "start": start.replace(" ", "T"), "hours": 1,
                                        "vehicle_no": "GJ01AB4321", "vehicle_type": "car"}).get_json()
        code = r["code"]
        other = app_module.app.test_client()
        other.get("/")
        with other.session_transaction() as s:
            tok = s["csrf"]
        other.post("/register", data={"name": "Other Person", "email": "other@example.com", "password": "pass12345", "csrf_token": tok})
        self.assertEqual(other.get(f"/ticket/{code}").status_code, 404)
        self.assertEqual(other.get(f"/api/bookings/{code}").status_code, 404)


class AdminAndML(Base):
    def test_admin_endpoints(self):
        self.login(Config.ADMIN_EMAIL, Config.ADMIN_PASSWORD)
        o = self.c.get("/api/admin/overview").get_json()
        self.assertEqual(len(o["revenue"]), 14)
        self.assertEqual(len(o["heatmap"]), 7)
        a = self.c.get("/api/admin/anomalies").get_json()
        self.assertGreater(a["scanned"], 500)
        self.assertGreater(len(a["model"]), 0)
        self.assertGreater(len(a["rules"]), 0)
        h = self.c.get("/api/admin/lots/1/history").get_json()
        self.assertTrue(h["past"] and h["future"])
        self.assertEqual(self.post("/api/admin/settings", {"rain": True}).get_json()["rain"], 1)
        self.post("/api/admin/settings", {"rain": False})
        self.assertEqual(self.c.get("/admin").status_code, 200)

    def test_maintenance_block(self):
        self.login(Config.ADMIN_EMAIL, Config.ADMIN_PASSWORD)
        d, _ = self.free_slot(5, hours=0.5)
        sid = next(s["id"] for s in d["slots"] if s["state"] == "free")
        self.assertTrue(self.post(f"/api/admin/slots/{sid}/blocked", {"blocked": True}).get_json()["blocked"])
        d2, _ = self.free_slot(5, hours=0.5)
        self.assertEqual(next(s for s in d2["slots"] if s["id"] == sid)["state"], "blocked")
        self.post(f"/api/admin/slots/{sid}/blocked", {"blocked": False})

    def test_models(self):
        from datetime import datetime
        t = datetime(2026, 12, 16, 12)
        self.assertGreater(hub.forecast_at("office", t), 0.7)
        self.assertLess(hub.forecast_at("office", t.replace(hour=3)), 0.25)
        self.assertGreater(hub.forecast_at("mall", t.replace(hour=19), 1, 1), hub.forecast_at("mall", t.replace(hour=19), 0, 0))
        self.assertGreater(sv.multiplier(0.95), sv.multiplier(0.3))
        self.assertEqual(sv.multiplier(0.0), 0.85)
        self.assertLessEqual(sv.multiplier(1.0), 2.0)
        b = sv.bill(100, 10, datetime(2026, 1, 1, 10), datetime(2026, 1, 1, 12, 5), datetime(2026, 1, 1, 12))
        self.assertEqual(b["billed_min"], 135)
        self.assertEqual(b["overstay_min"], 15)
        self.assertEqual(b["total"], round(100 * 135 / 60 + 100 * 0.5 * 15 / 60 + 10, 2))


class AdminManagement(Base):
    def setUp(self):
        super().setUp()
        self.login(Config.ADMIN_EMAIL, Config.ADMIN_PASSWORD)

    def new_lot(self, name="Test Plaza", **kw):
        body = {"name": name, "kind": "mall", "address": "Level 1", "rows": 3, "cols": 4, "base_rate": 35, "covered": True,
                "open_hour": 0, "close_hour": 24, "ev": 2, "acc": 1, "compact": 1, **kw}
        return self.post("/api/admin/lots", body)

    def test_admin_lands_on_operations_and_no_my_bookings(self):
        c = self.app.test_client()
        c.get("/")
        with c.session_transaction() as s:
            tok = s["csrf"]
        r = c.post("/login", data={"email": Config.ADMIN_EMAIL, "password": Config.ADMIN_PASSWORD, "csrf_token": tok})
        self.assertEqual(r.headers["Location"], "/admin")
        self.assertEqual(c.get("/dashboard").headers["Location"], "/admin")
        html = c.get("/admin").data.decode()
        self.assertNotIn("My bookings", html)
        self.assertIn("Operations", html)

    def test_lot_create_edit_archive_delete(self):
        r = self.new_lot("Create Me")
        self.assertEqual(r.status_code, 201, r.get_json())
        lid = r.get_json()["id"]
        lots = {l["id"]: l for l in self.c.get("/api/admin/lots").get_json()["lots"]}
        self.assertEqual(lots[lid]["capacity"], 12)
        self.assertEqual(lots[lid]["kinds"]["ev"], 2)
        self.assertEqual(lots[lid]["kinds"]["accessible"], 1)
        self.assertEqual(self.new_lot("create me").status_code, 409)                  # duplicate name
        self.assertEqual(self.new_lot("Bad", rows=0).status_code, 400)
        self.assertEqual(self.new_lot("Bad2", ev=20).status_code, 400)
        self.assertEqual(self.new_lot("Bad3", open_hour=10, close_hour=8).status_code, 400)
        # visible to drivers, then archived
        self.assertTrue(any(l["id"] == lid for l in self.c.get("/api/lots").get_json()["lots"]))
        r = self.post  # noqa
        resp = self.c.patch(f"/api/admin/lots/{lid}", json={"base_rate": 55, "name": "Renamed Plaza"}, headers={"X-CSRF-Token": self.token()})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        resp = self.c.patch(f"/api/admin/lots/{lid}", json={"active": False}, headers={"X-CSRF-Token": self.token()})
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(any(l["id"] == lid for l in self.c.get("/api/lots").get_json()["lots"]))
        anon = self.app.test_client()
        self.assertEqual(anon.get(f"/lot/{lid}").status_code, 404)
        self.assertEqual(self.c.get(f"/lot/{lid}").status_code, 200)                  # admin can still open it
        resp = self.c.delete(f"/api/admin/lots/{lid}", headers={"X-CSRF-Token": self.token()})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.c.get(f"/api/admin/lots/{lid}/bays").status_code, 404)

    def test_cannot_delete_lot_with_history_or_archive_with_live_bookings(self):
        h = {"X-CSRF-Token": self.token()}
        self.assertEqual(self.c.delete("/api/admin/lots/3", headers=h).status_code, 409)         # seeded history
        self.assertEqual(self.c.patch("/api/admin/lots/3", json={"active": False}, headers=h).status_code, 409)  # live bookings

    def test_bays_add_edit_delete(self):
        lid = self.new_lot("Bay Lab", rows=2, cols=3, ev=0, acc=0, compact=0).get_json()["id"]
        h = {"X-CSRF-Token": self.token()}
        bays = self.c.get(f"/api/admin/lots/{lid}/bays").get_json()
        self.assertEqual(len(bays["slots"]), 6)
        # add a bay in a free cell after deleting one, then auto-place, then add a row
        sid = bays["slots"][4]["id"]
        self.assertEqual(self.c.delete(f"/api/admin/slots/{sid}", headers=h).status_code, 200)
        self.assertEqual(self.post(f"/api/admin/lots/{lid}/slots", {"r": 1, "c": 1, "kind": "ev"}).status_code, 201)
        self.assertEqual(self.post(f"/api/admin/lots/{lid}/slots", {"r": 1, "c": 1}).status_code, 409)       # occupied
        self.assertEqual(self.post(f"/api/admin/lots/{lid}/slots", {"count": 3}).get_json()["added"], 3)
        bays = self.c.get(f"/api/admin/lots/{lid}/bays").get_json()
        self.assertEqual(len(bays["slots"]), 9)
        self.assertEqual(bays["layout"]["rows"], 3)
        self.assertEqual(self.post(f"/api/admin/lots/{lid}/rows", {}).get_json()["added"], 3)
        self.assertEqual(self.c.get(f"/api/admin/lots/{lid}/bays").get_json()["layout"]["rows"], 4)
        # edit kind + maintenance
        sid = bays["slots"][0]["id"]
        r = self.c.patch(f"/api/admin/slots/{sid}", json={"kind": "compact", "blocked": True}, headers=h).get_json()
        self.assertEqual((r["kind"], r["blocked"]), ("compact", True))
        self.assertEqual(self.c.patch(f"/api/admin/slots/{sid}", json={"kind": "nope"}, headers=h).status_code, 400)
        self.c.delete(f"/api/admin/lots/{lid}", headers=h)

    def test_slot_with_history_cannot_be_deleted(self):
        h = {"X-CSRF-Token": self.token()}
        sid = self.c.get("/api/admin/lots/3/bays").get_json()["slots"][0]["id"]
        import db as dbm
        conn = dbm.connect()
        used = conn.execute("SELECT slot_id FROM bookings WHERE lot_id=3 LIMIT 1").fetchone()["slot_id"]
        conn.close()
        self.assertEqual(self.c.delete(f"/api/admin/slots/{used}", headers=h).status_code, 409)

    def test_users_management(self):
        h = {"X-CSRF-Token": self.token()}
        users = self.c.get("/api/admin/users").get_json()
        me = users["me"]
        target = next(u for u in users["users"] if u["role"] == "user")
        self.assertEqual(self.c.patch(f"/api/admin/users/{me}", json={"role": "user"}, headers=h).status_code, 400)
        self.assertEqual(self.c.patch(f"/api/admin/users/{me}", json={"active": False}, headers=h).status_code, 400)
        self.assertEqual(self.c.patch(f"/api/admin/users/{target['id']}", json={"active": False}, headers=h).status_code, 200)
        other = self.app.test_client()
        other.get("/")
        with other.session_transaction() as s:
            tok = s["csrf"]
        r = other.post("/login", data={"email": target["email"], "password": Config.DEMO_PASSWORD, "csrf_token": tok})
        self.assertEqual(r.status_code, 403)                                           # disabled account
        self.c.patch(f"/api/admin/users/{target['id']}", json={"active": True}, headers=h)
        self.assertEqual(len(self.c.get("/api/admin/users?q=" + target["email"][:6]).get_json()["users"]) >= 1, True)

    def test_booking_search_and_admin_cancel(self):
        r = self.c.get("/api/admin/bookings?status=reserved&limit=5").get_json()
        self.assertGreater(r["total"], 0)
        self.assertLessEqual(len(r["bookings"]), 5)
        code = r["bookings"][0]["code"]
        self.assertEqual(self.c.get(f"/api/admin/bookings?q={code}").get_json()["total"], 1)
        out = self.post(f"/api/bookings/{code}/cancel").get_json()                     # admin cancels any booking, free
        self.assertEqual(out["fee"], 0.0)
        self.assertEqual(out["booking"]["status"], "cancelled")

    def test_pricing_settings(self):
        s0 = self.c.get("/api/admin/settings").get_json()
        self.assertEqual((s0["min_mult"], s0["max_mult"]), (0.85, 2.0))
        r = self.post("/api/admin/settings", {"booking_fee": 25, "max_mult": 1.2, "min_mult": 1.0})
        self.assertEqual(r.status_code, 200, r.get_json())
        lots = self.c.get("/api/lots").get_json()["lots"]
        self.assertTrue(all(1.0 <= l["multiplier"] <= 1.2 for l in lots))
        d, start = self.free_slot(3)
        self.assertEqual(d["quote"]["booking_fee"], 25.0)
        self.assertEqual(self.post("/api/admin/settings", {"min_mult": 0.2}).status_code, 400)
        self.assertEqual(self.post("/api/admin/settings", {"min_mult": 1.0, "max_mult": 1.0}).status_code, 200)
        self.post("/api/admin/settings", {"booking_fee": 10, "min_mult": 0.85, "max_mult": 2.0})


if __name__ == "__main__":
    unittest.main()
