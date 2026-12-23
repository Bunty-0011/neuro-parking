"""
Neuro Parking - AI/ML smart parking system.
Run:  python app.py           (development)
      gunicorn app:app        (production, see Procfile)
"""
from __future__ import annotations

import os
import re
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta
from functools import wraps

import segno
from flask import Flask, g, jsonify, redirect, render_template, request, session
from werkzeug.security import check_password_hash, generate_password_hash

import chatbot
import db as dbm
import services as sv
import simulator
from config import Config
from ml.predict import hub
from services import BookingError

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_hits: dict[str, deque] = defaultdict(deque)
ASSET_V = int(time.time())


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    if Config.TRUST_PROXY:
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if Config.SECRET_KEY == "dev-only-secret-change-me" and os.environ.get("RENDER"):
        app.logger.warning("SECRET_KEY is not set; sessions will use the insecure development key.")

    _init_once()
    register_hooks(app)
    register_pages(app)
    register_api(app)
    register_admin_api(app)
    simulator.start()
    return app


def _init_once():
    """Create tables / seed data / warm models. File lock keeps multi-worker boots safe."""
    lock = None
    try:
        import fcntl
        os.makedirs(os.path.dirname(Config.DATABASE_PATH), exist_ok=True)
        lock = open(os.path.join(os.path.dirname(Config.DATABASE_PATH), "init.lock"), "w")
        fcntl.flock(lock, fcntl.LOCK_EX)
    except ImportError:
        pass
    try:
        hub.models          # loads (or trains) the ML models
        dbm.init_db()
    finally:
        if lock:
            lock.close()


# ------------------------------------------------------------------ helpers
def get_db():
    if "db" not in g:
        g.db = dbm.connect()
    return g.db


def current_user():
    if "user" not in g:
        g.user = None
        uid = session.get("uid")
        if uid:
            row = get_db().execute("SELECT id,name,email,phone,role,active FROM users WHERE id=?", (uid,)).fetchone()
            if row and row["active"]:
                g.user = dict(row)
            elif row:
                session.pop("uid", None)       # account was disabled by an operator
    return g.user


def is_api():
    return request.path.startswith("/api/")


def login_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        if not current_user():
            if is_api():
                return jsonify(error="Please log in first"), 401
            return redirect("/login?next=" + request.path)
        return f(*a, **k)
    return wrapper


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        u = current_user()
        if not u:
            if is_api():
                return jsonify(error="Please log in first"), 401
            return redirect("/login?next=" + request.path)
        if u["role"] != "admin":
            if is_api():
                return jsonify(error="Admins only"), 403
            return render_template("error.html", code=403, title="Admins only", message="This area is for parking operators."), 403
        return f(*a, **k)
    return wrapper


def rate_limit(key, limit, window):
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
    q = _hits[f"{key}:{ip}"]
    t = time.time()
    while q and q[0] < t - window:
        q.popleft()
    if len(q) >= limit:
        return False
    q.append(t)
    return True


def body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def safe_next(v, default="/dashboard"):
    return v if v and v.startswith("/") and not v.startswith("//") else default


def qr_svg(code):
    url = f"{request.host_url}ticket/{code}"
    return segno.make(url, error="m").svg_inline(scale=5, border=1, dark="#1F242A", light="#FFFFFF", omitsize=True)


def lot_or_404(lot_id, public=True):
    lot = get_db().execute("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone()
    if not lot:
        raise BookingError("Parking lot not found", 404)
    if public and not lot["active"]:
        u = current_user()
        if not (u and u["role"] == "admin"):
            raise BookingError("Parking lot not found", 404)
    return lot


# -------------------------------------------------------------------- hooks
def register_hooks(app):
    @app.before_request
    def csrf_protect():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
            if not sent or not secrets.compare_digest(sent, session["csrf"]):
                if is_api():
                    return jsonify(error="Session expired. Refresh the page and try again."), 400
                return render_template("error.html", code=400, title="Session expired", message="Refresh the page and try again."), 400

    @app.after_request
    def headers(resp):
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "same-origin"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
        if is_api():
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.teardown_appcontext
    def close_db(_):
        d = g.pop("db", None)
        if d is not None:
            d.close()

    @app.context_processor
    def inject():
        return {"user": current_user(), "csrf_token": session.get("csrf", ""), "currency": Config.CURRENCY, "asset_v": ASSET_V,
                "flash": session.pop("flash", None), "show_demo": Config.SEED_DEMO_DATA, "demo_email": Config.DEMO_EMAIL, "demo_password": Config.DEMO_PASSWORD,
                "admin_email": Config.ADMIN_EMAIL, "admin_password": Config.ADMIN_PASSWORD if Config.ADMIN_PASSWORD == "Admin@12345" else None}

    @app.errorhandler(BookingError)
    def booking_error(e):
        return jsonify(error=e.message), e.status

    @app.errorhandler(404)
    def nf(_):
        if is_api():
            return jsonify(error="Not found"), 404
        return render_template("error.html", code=404, title="No bay here", message="That page doesn't exist or has moved."), 404

    @app.errorhandler(405)
    def na(_):
        return (jsonify(error="Method not allowed"), 405) if is_api() else (render_template("error.html", code=405, title="Not allowed", message="That action isn't available here."), 405)

    @app.errorhandler(413)
    def big(_):
        return jsonify(error="Request too large"), 413

    @app.errorhandler(500)
    def boom(e):
        app.logger.exception(e)
        if is_api():
            return jsonify(error="Something went wrong on our side. Try again."), 500
        return render_template("error.html", code=500, title="Something broke", message="We logged it. Try again in a moment."), 500


# -------------------------------------------------------------------- pages
def register_pages(app):
    @app.get("/")
    def index():
        return render_template("index.html", ml=hub.info())

    @app.get("/lots")
    def lots_page():
        return render_template("lots.html")

    @app.get("/lot/<int:lot_id>")
    def lot_page(lot_id):
        try:
            lot = lot_or_404(lot_id)
        except BookingError:
            return render_template("error.html", code=404, title="No such lot", message="This parking lot doesn't exist or isn't open for booking."), 404
        return render_template("lot.html", lot=lot)

    @app.get("/ticket/<code>")
    @login_required
    def ticket(code):
        b = sv.get_booking(get_db(), code=code.upper())
        u = current_user()
        if not b or (b["user_id"] != u["id"] and u["role"] != "admin"):
            return render_template("error.html", code=404, title="Ticket not found", message="Check the code, or log in with the account that made the booking."), 404
        return render_template("ticket.html", b=b, qr=qr_svg(b["code"]))

    @app.get("/dashboard")
    @login_required
    def dashboard():
        if current_user()["role"] == "admin":
            return redirect("/admin")
        return render_template("dashboard.html")

    @app.get("/admin")
    @admin_required
    def admin():
        return render_template("admin.html")

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            if not rate_limit("login", 10, 600):
                return render_template("login.html", error="Too many attempts. Wait a few minutes and try again.", email=""), 429
            email = (request.form.get("email") or "").strip().lower()
            row = get_db().execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if row and check_password_hash(row["password_hash"], request.form.get("password") or ""):
                if not row["active"]:
                    return render_template("login.html", error="This account has been disabled. Please contact the parking operator.", email=email), 403
                session.clear()
                session["uid"] = row["id"]
                session["csrf"] = secrets.token_urlsafe(24)
                session.permanent = True
                session["flash"] = f"Welcome back, {row['name'].split(' ')[0]}. You're logged in."
                default = "/admin" if row["role"] == "admin" else "/dashboard"
                return redirect(safe_next(request.form.get("next") or request.args.get("next"), default))
            return render_template("login.html", error="Email or password is incorrect.", email=email), 401
        u = current_user()
        if u:
            return redirect("/admin" if u["role"] == "admin" else "/dashboard")
        return render_template("login.html", error=None, email="")

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if request.method == "POST":
            if not rate_limit("register", 8, 600):
                return render_template("register.html", error="Too many attempts. Wait a few minutes.", form={}), 429
            f = {k: (request.form.get(k) or "").strip() for k in ("name", "email", "phone")}
            f["email"] = f["email"].lower()
            pw = request.form.get("password") or ""
            err = None
            if not 2 <= len(f["name"]) <= 60:
                err = "Enter your name (2 to 60 characters)."
            elif not EMAIL_RE.match(f["email"]):
                err = "Enter a valid email address."
            elif f["phone"] and not re.fullmatch(r"\+?\d{10,13}", f["phone"]):
                err = "Phone number should be 10 to 13 digits."
            elif len(pw) < 8 or not re.search(r"[A-Za-z]", pw) or not re.search(r"\d", pw):
                err = "Password needs 8+ characters with at least one letter and one number."
            elif get_db().execute("SELECT 1 FROM users WHERE email=?", (f["email"],)).fetchone():
                err = "An account with this email already exists. Log in instead."
            if err:
                return render_template("register.html", error=err, form=f), 400
            cur = get_db().execute(
                "INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES(?,?,?,?,'user',?)",
                (f["name"], f["email"], f["phone"] or None, generate_password_hash(pw), sv.s(sv.now())))
            session.clear()
            session["uid"] = cur.lastrowid
            session["csrf"] = secrets.token_urlsafe(24)
            session.permanent = True
            session["flash"] = f"Account created. Welcome, {f['name'].split(' ')[0]}!"
            return redirect("/lots")
        return render_template("register.html", error=None, form={})

    @app.post("/logout")
    def logout():
        session.clear()
        session["flash"] = "You're logged out. See you at the next car park."
        return redirect("/")

    @app.get("/health")
    def health():
        get_db().execute("SELECT 1")
        return jsonify(status="ok", time=sv.s(sv.now()), models=bool(hub.models))

    @app.get("/manifest.webmanifest")
    def manifest():
        return jsonify(name="Neuro Parking", short_name="Neuro", start_url="/lots", display="standalone",
                       background_color="#E4E7EA", theme_color="#0B4FAE",
                       icons=[{"src": "/static/img/icon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"}])


# ---------------------------------------------------------------------- API
def register_api(app):
    @app.get("/api/lots")
    def api_lots():
        return jsonify(lots=sv.lots_live(get_db()), time=sv.s(sv.now()))

    @app.get("/api/lots/<int:lot_id>")
    def api_lot(lot_id):
        db = get_db()
        lot = lot_or_404(lot_id)
        rain, event = sv.weather(db)
        info = sv.lot_live(db, lot, rain, event)
        info["suggested_start"] = sv.iso(sv.s(sv.suggest_start(lot)))
        info["rain"], info["event"] = rain, event
        info["now"] = sv.iso(sv.s(sv.now()))
        return jsonify(info)

    @app.get("/api/lots/<int:lot_id>/forecast")
    def api_forecast(lot_id):
        db = get_db()
        lot = lot_or_404(lot_id)
        rain, event = sv.weather(db)
        if request.args.get("rain") in ("0", "1"):
            rain = int(request.args["rain"])
        if request.args.get("event") in ("0", "1"):
            event = int(request.args["event"])
        hours = max(6, min(36, int(request.args.get("hours", 18))))
        out = sv.forecast_curve(db, lot, hours, rain, event)
        out.update(rain=rain, event=event)
        return jsonify(out)

    @app.get("/api/lots/<int:lot_id>/slots")
    def api_slots(lot_id):
        db = get_db()
        lot = lot_or_404(lot_id)
        vehicle = request.args.get("vehicle_type", "car")
        accessible = request.args.get("accessible") == "1"
        try:
            start = sv.parse(request.args["start"]) if request.args.get("start") else sv.now()
            hours = max(0.5, min(24.0, float(request.args.get("hours", 2))))
        except (ValueError, BookingError):
            raise BookingError("Invalid start time or duration")
        end = start + timedelta(hours=hours)
        slots = sv.slot_states(db, lot_id, start, end)
        recs = sv.recommend(slots, vehicle if vehicle in ("car", "suv", "bike", "ev") else "car", accessible)
        rain, event = sv.weather(db)
        q = sv.quote(db, lot, start, end, rain, event)
        sh, sm = sv.stay_suggestion(lot, start, vehicle)
        return jsonify(
            slots=slots, recs=recs, quote=q, suggested_hours=sh, expected_minutes=sm,
            layout={"rows": lot["rows"], "cols": lot["cols"], "lane_every": sv.LANE_EVERY},
            open=sv.lot_open(lot, start, end), start=sv.iso(sv.s(start)), end=sv.iso(sv.s(end)), now=sv.iso(sv.s(sv.now())))

    @app.post("/api/bookings")
    @login_required
    def api_book():
        d = body()
        db = get_db()
        b = sv.create_booking(
            db, current_user(), int(d.get("lot_id") or 0), int(d.get("slot_id") or 0), d.get("start"),
            d.get("hours"), d.get("vehicle_no"), d.get("vehicle_type"), bool(d.get("accessible")))
        return jsonify(sv.booking_view(db, b)), 201

    @app.get("/api/bookings")
    @login_required
    def api_my_bookings():
        db = get_db()
        sv.expire_no_shows(db)
        u = current_user()
        rows = db.execute(sv.BOOKING_SELECT + "WHERE b.user_id=? ORDER BY b.start_at DESC LIMIT 60", (u["id"],)).fetchall()
        return jsonify(bookings=[sv.booking_view(db, r) for r in rows], stats=sv.user_stats(db, u["id"]))

    def _booking(code):
        db = get_db()
        sv.expire_no_shows(db)
        b = sv.get_booking(db, code=code.upper())
        sv._own(b, current_user())
        return db, b

    @app.get("/api/bookings/<code>")
    @login_required
    def api_booking(code):
        db, b = _booking(code)
        return jsonify(sv.booking_view(db, b))

    @app.post("/api/bookings/<code>/checkin")
    @login_required
    def api_checkin(code):
        db, b = _booking(code)
        sv.check_in(db, b, current_user())
        return jsonify(sv.booking_view(db, sv.get_booking(db, bid=b["id"])))

    @app.post("/api/bookings/<code>/checkout")
    @login_required
    def api_checkout(code):
        db, b = _booking(code)
        result = sv.check_out(db, b, current_user(), body().get("method", "upi"))
        return jsonify(booking=sv.booking_view(db, sv.get_booking(db, bid=b["id"])), bill=result)

    @app.post("/api/bookings/<code>/cancel")
    @login_required
    def api_cancel(code):
        db, b = _booking(code)
        fee = sv.cancel(db, b, current_user())
        return jsonify(booking=sv.booking_view(db, sv.get_booking(db, bid=b["id"])), fee=fee)

    @app.post("/api/bookings/<code>/extend")
    @login_required
    def api_extend(code):
        db, b = _booking(code)
        sv.extend(db, b, current_user(), body().get("hours"))
        return jsonify(sv.booking_view(db, sv.get_booking(db, bid=b["id"])))

    @app.post("/api/chat")
    def api_chat():
        if not rate_limit("chat", 40, 60):
            return jsonify(error="You're sending messages quickly. Wait a moment."), 429
        text = body().get("message", "")
        ctx = session.get("chat", {})
        out = chatbot.respond(get_db(), current_user(), str(text), ctx)
        session["chat"] = ctx
        return jsonify(out)

    @app.get("/api/ml/info")
    def api_ml():
        return jsonify(hub.info())


# -------------------------------------------------------------- admin API
def register_admin_api(app):
    @app.get("/api/admin/overview")
    @admin_required
    def adm_overview():
        return jsonify(sv.admin_overview(get_db()))

    @app.get("/api/admin/anomalies")
    @admin_required
    def adm_anom():
        return jsonify(sv.anomaly_report(get_db()))

    @app.get("/api/admin/bookings")
    @admin_required
    def adm_bookings():
        db = get_db()
        sv.expire_no_shows(db)
        limit = max(1, min(100, int(request.args.get("limit", 25))))
        offset = max(0, int(request.args.get("offset", 0)))
        total, rows = sv.admin_bookings(db, request.args.get("q"), request.args.get("status"), limit, offset)
        return jsonify(total=total, bookings=rows, limit=limit, offset=offset)

    @app.get("/api/admin/lots/<int:lot_id>/history")
    @admin_required
    def adm_history(lot_id):
        db = get_db()
        lot = lot_or_404(lot_id, public=False)
        n = sv.now()
        rows = db.execute("SELECT ts, occupied, capacity, predicted FROM occupancy_log WHERE lot_id=? AND ts >= ? ORDER BY ts",
                          (lot_id, sv.s(n - timedelta(hours=36)))).fetchall()
        past = [{"ts": sv.iso(r["ts"]), "actual": round(r["occupied"] / r["capacity"], 3), "predicted": r["predicted"]} for r in rows]
        rain, event = sv.weather(db)
        times = [n.replace(minute=0, second=0) + timedelta(hours=i) for i in range(0, 13)]
        fut = hub.forecast_many(lot["kind"], times, rain, event)
        return jsonify(lot=lot["name"], past=past, future=[{"ts": sv.iso(sv.s(t)), "predicted": round(v, 3)} for t, v in zip(times, fut)])

    @app.get("/api/admin/settings")
    @admin_required
    def adm_settings_get():
        return jsonify(sv.admin_settings(get_db()))

    @app.post("/api/admin/settings")
    @admin_required
    def adm_settings():
        return jsonify(sv.admin_save_settings(get_db(), body()))

    # ---- lots
    @app.get("/api/admin/lots")
    @admin_required
    def adm_lots():
        return jsonify(lots=sv.admin_lots(get_db()))

    @app.post("/api/admin/lots")
    @admin_required
    def adm_lot_create():
        db = get_db()
        lid = sv.admin_create_lot(db, body())
        return jsonify(id=lid), 201

    @app.patch("/api/admin/lots/<int:lot_id>")
    @admin_required
    def adm_lot_update(lot_id):
        sv.admin_update_lot(get_db(), lot_id, body())
        return jsonify(ok=True)

    @app.delete("/api/admin/lots/<int:lot_id>")
    @admin_required
    def adm_lot_delete(lot_id):
        sv.admin_delete_lot(get_db(), lot_id)
        return jsonify(ok=True)

    @app.get("/api/admin/lots/<int:lot_id>/bays")
    @admin_required
    def adm_bays(lot_id):
        return jsonify(sv.admin_bays(get_db(), lot_id))

    @app.post("/api/admin/lots/<int:lot_id>/slots")
    @admin_required
    def adm_slots_add(lot_id):
        return jsonify(added=sv.admin_add_slots(get_db(), lot_id, body())), 201

    @app.post("/api/admin/lots/<int:lot_id>/rows")
    @admin_required
    def adm_row_add(lot_id):
        return jsonify(added=sv.admin_add_row(get_db(), lot_id, body().get("kind", "standard"))), 201

    @app.patch("/api/admin/slots/<int:slot_id>")
    @admin_required
    def adm_slot_update(slot_id):
        sl = sv.admin_update_slot(get_db(), slot_id, body())
        return jsonify(id=sl["id"], kind=sl["kind"], blocked=bool(sl["blocked"]))

    @app.delete("/api/admin/slots/<int:slot_id>")
    @admin_required
    def adm_slot_delete(slot_id):
        sv.admin_delete_slot(get_db(), slot_id)
        return jsonify(ok=True)

    # ---- users
    @app.get("/api/admin/users")
    @admin_required
    def adm_users():
        return jsonify(users=sv.admin_users(get_db(), request.args.get("q")), me=current_user()["id"])

    @app.patch("/api/admin/users/<int:uid>")
    @admin_required
    def adm_user_update(uid):
        sv.admin_update_user(get_db(), uid, body(), current_user())
        return jsonify(ok=True)

    @app.post("/api/admin/slots/<int:slot_id>/blocked")
    @admin_required
    def adm_block(slot_id):
        db = get_db()
        sl = db.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()
        if not sl:
            raise BookingError("Bay not found", 404)
        blocked = 1 if body().get("blocked") else 0
        if blocked and db.execute("SELECT 1 FROM bookings WHERE slot_id=? AND status IN ('reserved','active')", (slot_id,)).fetchone():
            raise BookingError("This bay has a live booking. Wait for it to finish first.", 409)
        db.execute("UPDATE slots SET blocked=?, sensor=0 WHERE id=?", (blocked, slot_id))
        return jsonify(id=slot_id, blocked=bool(blocked))

    @app.post("/api/admin/lots/<int:lot_id>/burst")
    @admin_required
    def adm_burst(lot_id):
        lot_or_404(lot_id, public=False)
        d = body()
        if d.get("clear"):
            simulator.clear_walkins(get_db(), lot_id)
            return jsonify(filled=0, cleared=True)
        count = max(1, min(40, int(d.get("count", 8))))
        return jsonify(filled=simulator.burst(get_db(), lot_id, count))

    @app.post("/api/admin/retrain")
    @admin_required
    def adm_retrain():
        return jsonify(hub.retrain(body().get("seed")))


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False, threaded=True)
