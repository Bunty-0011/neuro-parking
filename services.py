"""
Business logic: availability, dynamic pricing, AI bay recommendation, booking
lifecycle and billing. Pure functions + small DB helpers, no Flask imports.
"""
from __future__ import annotations

import math
import random
import re
import string
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from config import Config
from ml.predict import hub

FMT = "%Y-%m-%d %H:%M:%S"
LANE_EVERY = 2            # a driving lane after every 2 rows of bays
CHECKIN_EARLY_MIN = 30    # check-in opens this long before start
NO_SHOW_GRACE_MIN = 30    # reservation released this long after start
MAX_HOURS = 24
MIN_HOURS = 0.5


class BookingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


# --------------------------------------------------------------------- time
def now() -> datetime:
    return datetime.now(ZoneInfo(Config.APP_TZ)).replace(tzinfo=None, microsecond=0)


def s(d: datetime | None) -> str | None:
    return d.strftime(FMT) if d else None


def parse(v) -> datetime:
    if isinstance(v, datetime):
        return v
    for f in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", FMT, "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(str(v), f)
        except ValueError:
            continue
    raise BookingError("Invalid date/time format")


def iso(v):
    return v.replace(" ", "T") if v else None


# ----------------------------------------------------------------- settings
def get_setting(db, key, default="0"):
    r = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def set_setting(db, key, value):
    db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def weather(db):
    return int(get_setting(db, "rain", "0")), int(get_setting(db, "event", "0"))


def booking_fee(db) -> float:
    return float(get_setting(db, "booking_fee", str(Config.BOOKING_FEE)))


def pricing_limits(db):
    """(floor, cap) for the dynamic price multiplier. Operators can change these."""
    return float(get_setting(db, "min_mult", "0.85")), float(get_setting(db, "max_mult", "2.0"))


# ------------------------------------------------------------------ pricing
def multiplier(occ: float, lo: float = 0.85, hi: float = 2.0) -> float:
    """Dynamic price multiplier from expected occupancy (0..1), kept inside [lo, hi]."""
    m = lo + 1.25 * (max(0.0, min(1.0, occ)) ** 2.2)
    return round(min(hi, max(lo, m)) * 20) / 20


def bill(hourly: float, booking_fee: float, checkin: datetime, checkout: datetime, end_at: datetime):
    """Final bill. Billed in 15-min blocks (min 30 min). Overstay costs +50%."""
    used_min = max(0.0, (checkout - checkin).total_seconds() / 60)
    billed_min = max(30, math.ceil(used_min / 15) * 15)
    over_min = max(0.0, (checkout - end_at).total_seconds() / 60)
    over_min = math.ceil(over_min / 15) * 15 if over_min > 0 else 0
    base = hourly * billed_min / 60
    penalty = hourly * 0.5 * over_min / 60
    return {
        "billed_min": billed_min, "overstay_min": over_min,
        "base": round(base, 2), "penalty": round(penalty, 2),
        "booking_fee": booking_fee, "total": round(base + penalty + booking_fee, 2),
    }


# ------------------------------------------------------------------- layout
def walk_dist(r: int, c: int) -> float:
    """Walking distance (in bay-widths) from the entrance at the top-left."""
    return c + r + (r // LANE_EVERY)


def slot_allowed(kind: str, vehicle: str, accessible: bool) -> tuple[bool, str]:
    if kind == "ev" and vehicle != "ev":
        return False, "EV bays are reserved for electric vehicles"
    if kind == "accessible" and not accessible:
        return False, "Accessible bays need an accessibility permit"
    if kind == "compact" and vehicle in ("suv", "ev"):
        return False, "Compact bays only fit small cars and bikes"
    return True, ""


def lot_open(lot, start: datetime, end: datetime) -> bool:
    o, c = lot["open_hour"], lot["close_hour"]
    if (o, c) == (0, 24):
        return True
    day_open = start.replace(hour=o, minute=0, second=0)
    day_close = start.replace(hour=0, minute=0, second=0) + timedelta(hours=c)
    return start >= day_open and end <= day_close


# ------------------------------------------------------------- availability
def slot_states(db, lot_id: int, start: datetime, end: datetime, only_slot: int | None = None):
    """Return list of slot dicts with 'state' for the window [start, end)."""
    n = now()
    q = "SELECT * FROM slots WHERE lot_id=?" + (" AND id=?" if only_slot else "") + " ORDER BY r,c"
    slots = db.execute(q, (lot_id, only_slot) if only_slot else (lot_id,)).fetchall()
    rows = db.execute(
        """SELECT slot_id, status FROM bookings
           WHERE lot_id=? AND status IN ('reserved','active') AND start_at < ?
             AND (CASE WHEN status='active' AND end_at < ? THEN ? ELSE end_at END) > ?""",
        (lot_id, s(end), s(n), s(n + timedelta(hours=1)), s(start)),
    ).fetchall()
    active, reserved = set(), set()
    for r in rows:
        (active if r["status"] == "active" else reserved).add(r["slot_id"])
    imminent = start < n + timedelta(minutes=CHECKIN_EARLY_MIN)
    out = []
    for sl in slots:
        if sl["blocked"]:
            st = "blocked"
        elif sl["id"] in active or (imminent and sl["sensor"]):
            st = "occupied"
        elif sl["id"] in reserved:
            st = "reserved"
        else:
            st = "free"
        out.append({
            "id": sl["id"], "label": sl["label"], "r": sl["r"], "c": sl["c"], "kind": sl["kind"],
            "state": st, "dist": walk_dist(sl["r"], sl["c"]),
        })
    return out


def lot_live(db, lot, rain=0, event=0):
    n = now()
    states = slot_states(db, lot["id"], n, n + timedelta(minutes=30))
    cap = len(states)
    cnt = {"free": 0, "occupied": 0, "reserved": 0, "blocked": 0}
    free_by_kind = {"standard": 0, "ev": 0, "accessible": 0, "compact": 0}
    for st in states:
        cnt[st["state"]] += 1
        if st["state"] == "free":
            free_by_kind[st["kind"]] += 1
    usable = max(1, cap - cnt["blocked"])
    occ = (cnt["occupied"] + cnt["reserved"]) / usable
    series = hub.forecast_many(lot["kind"], [n + timedelta(hours=i) for i in range(0, 7)], rain, event)
    mult = multiplier(0.6 * occ + 0.4 * series[1], *pricing_limits(db))
    delta = series[2] - series[0]
    trend = "rising" if delta > 0.08 else "falling" if delta < -0.08 else "steady"
    is_open = lot_open(lot, n, n + timedelta(minutes=1))
    return {
        "id": lot["id"], "name": lot["name"], "kind": lot["kind"], "address": lot["address"], "active": bool(lot["active"]),
        "capacity": cap, "free": cnt["free"], "occupied": cnt["occupied"], "reserved": cnt["reserved"],
        "blocked": cnt["blocked"], "occupancy": round(occ, 3), "free_by_kind": free_by_kind,
        "base_rate": lot["base_rate"], "multiplier": mult, "price_now": round(lot["base_rate"] * mult, 2),
        "covered": bool(lot["covered"]), "open_hour": lot["open_hour"], "close_hour": lot["close_hour"],
        "is_open": is_open, "forecast": [round(v, 3) for v in series], "trend": trend,
        "rows": lot["rows"], "cols": lot["cols"],
    }


def lots_live(db, include_inactive=False):
    rain, event = weather(db)
    q = "SELECT * FROM lots" + ("" if include_inactive else " WHERE active=1") + " ORDER BY id"
    return [lot_live(db, l, rain, event) for l in db.execute(q).fetchall()]


# ----------------------------------------------------------------- quoting
def quote(db, lot, start: datetime, end: datetime, rain=0, event=0, live_occ: float | None = None):
    n = now()
    hours = (end - start).total_seconds() / 3600
    if live_occ is None:
        live_occ = lot_live(db, lot, rain, event)["occupancy"]
    f = hub.forecast_window_avg(lot["kind"], start, end, rain, event)
    w = max(0.0, min(1.0, 1 - (start - n).total_seconds() / 7200))
    demand = w * live_occ + (1 - w) * f
    fee = booking_fee(db)
    m = multiplier(demand, *pricing_limits(db))
    hourly = round(lot["base_rate"] * m, 2)
    est = round(hourly * hours + fee, 2)
    return {
        "hours": round(hours, 2), "base_rate": lot["base_rate"], "multiplier": m, "hourly": hourly,
        "booking_fee": fee, "estimate": est, "expected_occupancy": round(demand, 3),
        "flat_estimate": round(lot["base_rate"] * hours + fee, 2),
    }


def forecast_curve(db, lot, hours=18, rain=0, event=0):
    n = now().replace(minute=0, second=0)
    times = [n + timedelta(hours=i) for i in range(hours + 1)]
    occ = hub.forecast_many(lot["kind"], times, rain, event)
    live = lot_live(db, lot, rain, event)["occupancy"]
    pts = []
    lo, hi = pricing_limits(db)
    for t, o in zip(times, occ):
        m = multiplier(o, lo, hi)
        pts.append({
            "ts": iso(s(t)), "hour": t.hour, "label": t.strftime("%a %I %p").lstrip("0"),
            "occ": round(o, 3), "mult": m, "price": round(lot["base_rate"] * m, 2),
            "open": lot_open(lot, t, t + timedelta(minutes=59)),
        })
    future = [p for p in pts[1:] if p["open"]] or pts[1:]
    best = min(future, key=lambda p: (p["occ"], p["ts"]))
    peak = max(future, key=lambda p: p["occ"])
    now_p = pts[0]
    saving = round((1 - best["price"] / max(now_p["price"], 0.01)) * 100) if now_p["price"] > best["price"] else 0
    return {"points": pts, "live": live, "best": best, "peak": peak, "saving_pct": saving}


# ---------------------------------------------------------- recommendation
def recommend(slots, vehicle="car", accessible=False, limit=3):
    """Score free, permitted bays. Combines walking distance, fit for the vehicle,
    neighbour space (door-ding risk) and how scarce the bay type is."""
    grid = {(x["r"], x["c"]): x for x in slots}
    scored = []
    for x in slots:
        if x["state"] != "free":
            continue
        ok, _ = slot_allowed(x["kind"], vehicle, accessible)
        if not ok:
            continue
        score = 100 - x["dist"] * 3.0
        why = []
        walk = round(6 * x["dist"] + 10)
        why.append(f"about {walk} sec walk from the gate" if walk < 90 else f"{walk // 60} min walk from the gate")
        if x["kind"] == "ev" and vehicle == "ev":
            score += 32
            why.append("has a charger")
        elif x["kind"] == "accessible" and accessible:
            score += 38
            why.append("accessible bay next to the entrance")
        elif x["kind"] == "compact" and vehicle == "bike":
            score += 14
            why.append("compact bay suits a bike")
        elif x["kind"] == "standard" and vehicle == "ev":
            score -= 6
        elif x["kind"] in ("ev", "accessible", "compact") and vehicle not in ("ev", "bike"):
            score -= 5
        free_nb = sum(1 for dc in (-1, 1) if grid.get((x["r"], x["c"] + dc)) and grid[(x["r"], x["c"] + dc)]["state"] == "free")
        score += 4 * free_nb
        if free_nb == 2:
            why.append("empty bays on both sides")
        elif free_nb == 1:
            why.append("room on one side")
        scored.append((score, x, why))
    scored.sort(key=lambda t: (-t[0], t[1]["id"]))
    if not scored:
        return []
    top = scored[0][0]
    return [{"slot_id": x["id"], "label": x["label"], "score": max(40, min(99, round(60 + 39 * (sc / max(top, 1))))) if i else 99,
             "reasons": why[:3]} for i, (sc, x, why) in enumerate(scored[:limit])]


# ------------------------------------------------------------------ booking
PLATE_RE = re.compile(r"^([A-Z]{2}\d{1,2}[A-Z]{0,3}\d{4}|\d{2}BH\d{4}[A-Z]{2})$")


def normalize_plate(v: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (v or "").upper())


def make_code(db) -> str:
    alphabet = "".join(c for c in string.ascii_uppercase + string.digits if c not in "O0I1L")
    for _ in range(20):
        code = "NP" + "".join(random.choices(alphabet, k=6))
        if not db.execute("SELECT 1 FROM bookings WHERE code=?", (code,)).fetchone():
            return code
    raise BookingError("Could not generate a ticket code, try again", 500)


def booking_view(db, b):
    n = now()
    start, end = parse(b["start_at"]), parse(b["end_at"])
    hourly = round(b["rate"] * b["multiplier"], 2)
    d = {
        "id": b["id"], "code": b["code"], "lot_id": b["lot_id"], "lot_name": b["lot_name"], "slot": b["slot_label"],
        "slot_kind": b["slot_kind"], "vehicle_no": b["vehicle_no"], "vehicle_type": b["vehicle_type"],
        "start": iso(b["start_at"]), "end": iso(b["end_at"]), "status": b["status"],
        "hourly": hourly, "multiplier": b["multiplier"], "base_rate": b["rate"], "booking_fee": b["booking_fee"],
        "est_fee": b["est_fee"], "final_fee": b["final_fee"], "checkin_at": iso(b["checkin_at"]),
        "checkout_at": iso(b["checkout_at"]), "payment_method": b["payment_method"],
        "hours": round((end - start).total_seconds() / 3600, 2),
        "url": f"/ticket/{b['code']}", "now": iso(s(n)),
    }
    st = b["status"]
    d["can_checkin"] = st == "reserved" and start - timedelta(minutes=CHECKIN_EARLY_MIN) <= n <= end
    d["checkin_opens"] = iso(s(start - timedelta(minutes=CHECKIN_EARLY_MIN)))
    d["can_cancel"] = st == "reserved"
    d["free_cancel"] = st == "reserved" and n <= start - timedelta(minutes=CHECKIN_EARLY_MIN)
    d["can_extend"] = st in ("reserved", "active")
    d["can_checkout"] = st == "active"
    d["running"] = None
    if st == "active" and b["checkin_at"]:
        d["running"] = bill(hourly, b["booking_fee"], parse(b["checkin_at"]), n, end)
        d["overdue"] = n > end
    return d


BOOKING_SELECT = """SELECT b.*, l.name AS lot_name, l.kind AS lot_kind, s.label AS slot_label, s.kind AS slot_kind
                    FROM bookings b JOIN lots l ON l.id=b.lot_id JOIN slots s ON s.id=b.slot_id """


def get_booking(db, code=None, bid=None):
    if code:
        return db.execute(BOOKING_SELECT + "WHERE b.code=?", (code,)).fetchone()
    return db.execute(BOOKING_SELECT + "WHERE b.id=?", (bid,)).fetchone()


def expire_no_shows(db) -> int:
    n = now()
    cutoff = s(n - timedelta(minutes=NO_SHOW_GRACE_MIN))
    cur = db.execute(
        """UPDATE bookings SET status='no_show', final_fee=booking_fee, closed_at=?
           WHERE status='reserved' AND start_at < ?""", (s(n), cutoff))
    return cur.rowcount


def validate_window(lot, start: datetime, hours: float):
    n = now()
    if hours < MIN_HOURS or hours > MAX_HOURS:
        raise BookingError(f"Duration must be between {MIN_HOURS} and {MAX_HOURS} hours")
    if start < n - timedelta(minutes=5):
        raise BookingError("Start time is in the past")
    if start > n + timedelta(days=7):
        raise BookingError("You can book up to 7 days ahead")
    end = start + timedelta(hours=hours)
    if not lot_open(lot, start, end):
        raise BookingError(f"{lot['name']} is open {lot['open_hour']:02d}:00 to {lot['close_hour'] % 24:02d}:00; pick a time inside those hours")
    return end


def create_booking(db, user, lot_id, slot_id, start, hours, vehicle_no, vehicle_type, accessible=False):
    lot = db.execute("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone()
    if not lot:
        raise BookingError("Parking lot not found", 404)
    if not lot["active"]:
        raise BookingError("This lot is not taking bookings right now")
    slot = db.execute("SELECT * FROM slots WHERE id=? AND lot_id=?", (slot_id, lot_id)).fetchone()
    if not slot:
        raise BookingError("Bay not found in this lot", 404)
    if vehicle_type not in ("car", "suv", "bike", "ev"):
        raise BookingError("Choose a vehicle type")
    plate = normalize_plate(vehicle_no)
    if not PLATE_RE.match(plate):
        raise BookingError("Enter a valid vehicle number, for example RJ14CV0001")
    ok, why = slot_allowed(slot["kind"], vehicle_type, accessible)
    if not ok:
        raise BookingError(why)
    start = parse(start)
    start = start.replace(second=0, microsecond=0)
    try:
        hours = round(float(hours) * 2) / 2
    except (TypeError, ValueError):
        raise BookingError("Invalid duration")
    end = validate_window(lot, start, hours)
    rain, event = weather(db)
    db.execute("BEGIN IMMEDIATE")
    try:
        st = slot_states(db, lot_id, start, end, only_slot=slot_id)[0]
        if st["state"] != "free":
            raise BookingError("That bay was just taken. Pick another one.", 409)
        dup = db.execute(
            """SELECT 1 FROM bookings WHERE vehicle_no=? AND status IN ('reserved','active')
               AND start_at < ? AND end_at > ?""", (plate, s(end), s(start))).fetchone()
        if dup:
            raise BookingError("This vehicle already has a booking in that time window", 409)
        q = quote(db, lot, start, end, rain, event)
        code = make_code(db)
        cur = db.execute(
            """INSERT INTO bookings(code,user_id,lot_id,slot_id,vehicle_no,vehicle_type,start_at,end_at,status,
                                    rate,multiplier,booking_fee,est_fee,created_at)
               VALUES(?,?,?,?,?,?,?,?,'reserved',?,?,?,?,?)""",
            (code, user["id"], lot_id, slot_id, plate, vehicle_type, s(start), s(end),
             lot["base_rate"], q["multiplier"], q["booking_fee"], q["estimate"], s(now())))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return get_booking(db, bid=cur.lastrowid)


def _own(b, user):
    if not b:
        raise BookingError("Booking not found", 404)
    if b["user_id"] != user["id"] and user["role"] != "admin":
        raise BookingError("Booking not found", 404)


def check_in(db, b, user):
    _own(b, user)
    n = now()
    if b["status"] != "reserved":
        raise BookingError("This booking can't be checked in")
    start, end = parse(b["start_at"]), parse(b["end_at"])
    if n < start - timedelta(minutes=CHECKIN_EARLY_MIN):
        raise BookingError(f"Gate check-in opens at {(start - timedelta(minutes=CHECKIN_EARLY_MIN)).strftime('%I:%M %p').lstrip('0')}")
    if n > end:
        raise BookingError("This booking has expired")
    db.execute("UPDATE bookings SET status='active', checkin_at=? WHERE id=?", (s(n), b["id"]))
    db.execute("UPDATE slots SET sensor=1 WHERE id=?", (b["slot_id"],))


def check_out(db, b, user, method="upi"):
    _own(b, user)
    if b["status"] != "active":
        raise BookingError("Only vehicles that are parked can check out")
    if method not in ("upi", "card", "cash"):
        raise BookingError("Choose a payment method")
    n = now()
    hourly = b["rate"] * b["multiplier"]
    result = bill(hourly, b["booking_fee"], parse(b["checkin_at"]), n, parse(b["end_at"]))
    db.execute(
        """UPDATE bookings SET status='completed', checkout_at=?, closed_at=?, final_fee=?, payment_method=? WHERE id=?""",
        (s(n), s(n), result["total"], method, b["id"]))
    db.execute("UPDATE slots SET sensor=0 WHERE id=?", (b["slot_id"],))
    return result


def cancel(db, b, user):
    _own(b, user)
    if b["status"] != "reserved":
        raise BookingError("Only upcoming bookings can be cancelled")
    n = now()
    free = n <= parse(b["start_at"]) - timedelta(minutes=CHECKIN_EARLY_MIN) or user["role"] == "admin"
    fee = 0.0 if free else b["booking_fee"]
    db.execute("UPDATE bookings SET status='cancelled', final_fee=?, closed_at=? WHERE id=?", (fee, s(n), b["id"]))
    return fee


def extend(db, b, user, add_hours):
    _own(b, user)
    if b["status"] not in ("reserved", "active"):
        raise BookingError("This booking can't be extended")
    try:
        add = round(float(add_hours) * 2) / 2
    except (TypeError, ValueError):
        raise BookingError("Invalid duration")
    if add < 0.5 or add > 6:
        raise BookingError("You can extend by 0.5 to 6 hours at a time")
    start, end = parse(b["start_at"]), parse(b["end_at"])
    new_end = end + timedelta(hours=add)
    if (new_end - start).total_seconds() / 3600 > MAX_HOURS:
        raise BookingError("A booking can't be longer than 24 hours")
    lot = db.execute("SELECT * FROM lots WHERE id=?", (b["lot_id"],)).fetchone()
    if not lot_open(lot, start, new_end):
        raise BookingError("The lot closes before the extended end time")
    db.execute("BEGIN IMMEDIATE")
    try:
        clash = db.execute(
            """SELECT 1 FROM bookings WHERE slot_id=? AND id<>? AND status IN ('reserved','active')
               AND start_at < ? AND end_at > ?""", (b["slot_id"], b["id"], s(new_end), s(end))).fetchone()
        if clash:
            raise BookingError("Someone has this bay right after your booking, so it can't be extended", 409)
        hourly = b["rate"] * b["multiplier"]
        est = round(hourly * (new_end - start).total_seconds() / 3600 + b["booking_fee"], 2)
        db.execute("UPDATE bookings SET end_at=?, est_fee=? WHERE id=?", (s(new_end), est, b["id"]))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


# --------------------------------------------------------------- admin data
def admin_overview(db):
    n = now()
    today = n.strftime("%Y-%m-%d")
    day = lambda i: (n - timedelta(days=i)).strftime("%Y-%m-%d")
    rev = {r["d"]: r["v"] for r in db.execute(
        """SELECT substr(closed_at,1,10) d, ROUND(SUM(final_fee),2) v FROM bookings
           WHERE closed_at IS NOT NULL AND closed_at >= ? GROUP BY d""", (day(13),))}
    cnt = {r["d"]: r["v"] for r in db.execute(
        """SELECT substr(start_at,1,10) d, COUNT(*) v FROM bookings
           WHERE status<>'cancelled' AND start_at >= ? GROUP BY d""", (day(13),))}
    days = [day(i) for i in range(13, -1, -1)]
    lots = lots_live(db)
    heat = [[0] * 24 for _ in range(7)]
    for r in db.execute("""SELECT CAST(strftime('%w',start_at) AS INT) w, CAST(strftime('%H',start_at) AS INT) h, COUNT(*) c
                           FROM bookings WHERE status='completed' AND start_at >= ? GROUP BY w,h""", (day(30),)):
        heat[(r["w"] + 6) % 7][r["h"]] = r["c"]
    by_lot = [dict(r) for r in db.execute(
        """SELECT l.name, ROUND(COALESCE(SUM(b.final_fee),0),0) revenue, COUNT(b.id) bookings
           FROM lots l LEFT JOIN bookings b ON b.lot_id=l.id AND b.status='completed' AND b.closed_at >= ?
           GROUP BY l.id ORDER BY l.id""", (day(30),))]
    kpi = {
        "revenue_today": rev.get(today, 0) or 0,
        "bookings_today": cnt.get(today, 0),
        "active_now": db.execute("SELECT COUNT(*) FROM bookings WHERE status='active'").fetchone()[0],
        "avg_occupancy": round(sum(l["occupancy"] for l in lots) / max(1, len(lots)), 3),
        "no_shows_7d": db.execute("SELECT COUNT(*) FROM bookings WHERE status='no_show' AND closed_at >= ?", (day(7),)).fetchone()[0],
        "users": db.execute("SELECT COUNT(*) FROM users WHERE role='user'").fetchone()[0],
    }
    return {
        "kpi": kpi, "days": days, "revenue": [rev.get(d, 0) or 0 for d in days],
        "bookings": [cnt.get(d, 0) for d in days], "heatmap": heat, "by_lot": by_lot,
        "lots": [{k: l[k] for k in ("id", "name", "capacity", "free", "occupied", "reserved", "blocked", "occupancy", "multiplier", "trend")} for l in lots],
        "rain": weather(db)[0], "event": weather(db)[1],
    }


def anomaly_report(db, days=30, limit=25):
    since = s(now() - timedelta(days=days))
    rows = db.execute(
        BOOKING_SELECT.replace("SELECT b.*,", "SELECT b.*, u.email AS user_email,") .replace(
            "JOIN slots s ON s.id=b.slot_id", "JOIN slots s ON s.id=b.slot_id JOIN users u ON u.id=b.user_id")
        + "WHERE b.status='completed' AND b.checkin_at IS NOT NULL AND b.checkout_at >= ?", (since,)).fetchall()
    feats = []
    for r in rows:
        ci, co, end = parse(r["checkin_at"]), parse(r["checkout_at"]), parse(r["end_at"])
        over = max(0.0, (co - end).total_seconds() / 60)
        feats.append({
            "kind": r["lot_kind"], "vehicle": r["vehicle_type"], "start": ci,
            "duration_min": (co - ci).total_seconds() / 60, "fee": r["final_fee"] or 0, "overstay_min": over,
        })
    scores = hub.score_sessions(feats)
    flagged = []
    for r, sc, f in zip(rows, scores, feats):
        if sc["flagged"]:
            flagged.append({
                "code": r["code"], "lot": r["lot_name"], "slot": r["slot_label"], "vehicle_no": r["vehicle_no"],
                "user": r["user_email"], "start": iso(r["checkin_at"]), "duration_h": round(f["duration_min"] / 60, 1),
                "fee": r["final_fee"], "score": sc["score"], "reason": sc["reason"], "expected_min": sc["expected_min"],
                "type": "model",
            })
    flagged.sort(key=lambda x: -x["score"])
    dupes = db.execute(
        """SELECT a.vehicle_no, a.code ca, b.code cb, la.name na, lb.name nb, a.start_at
           FROM bookings a JOIN bookings b ON a.vehicle_no=b.vehicle_no AND a.id<b.id AND a.lot_id<>b.lot_id
             AND a.start_at < b.end_at AND b.start_at < a.end_at AND a.status<>'cancelled' AND b.status<>'cancelled'
           JOIN lots la ON la.id=a.lot_id JOIN lots lb ON lb.id=b.lot_id
           WHERE a.start_at >= ? LIMIT 10""", (since,)).fetchall()
    rules = [{
        "code": d["ca"], "lot": f"{d['na']} and {d['nb']}", "slot": "-", "vehicle_no": d["vehicle_no"], "user": "-",
        "start": iso(d["start_at"]), "duration_h": None, "fee": None, "score": 1.0,
        "reason": f"Same vehicle booked in two lots at once ({d['ca']} / {d['cb']}); possible cloned plate",
        "expected_min": None, "type": "rule",
    } for d in dupes]
    return {"model": flagged[:limit], "rules": rules, "scanned": len(rows), "flagged_total": len(flagged) + len(rules)}


# ------------------------------------------------------------ misc helpers
def suggest_start(lot) -> datetime:
    """Next quarter hour, pushed to opening time if the lot is closed."""
    n = now()
    t = n.replace(second=0) + timedelta(minutes=(15 - n.minute % 15) % 15 or 0)
    if t < n:
        t += timedelta(minutes=15)
    if lot_open(lot, t, t + timedelta(hours=1)):
        return t
    o = lot["open_hour"]
    cand = t.replace(hour=o, minute=0)
    if cand <= t:
        cand += timedelta(days=1)
    return cand


def stay_suggestion(lot, start: datetime, vehicle: str):
    minutes = hub.predict_duration(lot["kind"], start, vehicle)
    hours = max(0.5, min(12.0, round(minutes / 60 * 2) / 2))
    return hours, round(minutes)


def user_stats(db, uid):
    r = db.execute(
        """SELECT COUNT(*) n, COALESCE(SUM(final_fee),0) spent,
                  COALESCE(SUM((julianday(checkout_at)-julianday(checkin_at))*24),0) hrs
           FROM bookings WHERE user_id=? AND status='completed'""", (uid,)).fetchone()
    return {"completed": r["n"], "spent": round(r["spent"], 2), "hours": round(r["hrs"], 1),
            "avg_hours": round(r["hrs"] / r["n"], 1) if r["n"] else 0}



# =================================================================== admin tools
LOT_KINDS = ("mall", "office", "station", "airport", "campus")
SLOT_KINDS = ("standard", "ev", "accessible", "compact")
MAX_GRID = 20


def slot_label(r: int, c: int) -> str:
    return f"{chr(65 + r)}{c + 1}"


def grid_kinds(rows, cols, acc, ev, compact):
    """Cells of a rows x cols lot and which of them are accessible / EV / compact bays."""
    cells = [(r, c) for r in range(rows) for c in range(cols)]
    near = sorted(cells, key=lambda x: (x[0] + x[1], x[0]))
    far = sorted(cells, key=lambda x: (-(x[0] + x[1]), -x[0]))
    kinds = {}
    for cell in near[:acc]:
        kinds[cell] = "accessible"
    for want, label in ((ev, "ev"), (compact, "compact")):
        n = 0
        for cell in far:
            if n >= want:
                break
            if cell not in kinds:
                kinds[cell] = label
                n += 1
    return cells, kinds


def _int(v, name, lo, hi):
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise BookingError(f"{name} must be a whole number")
    if not lo <= n <= hi:
        raise BookingError(f"{name} must be between {lo} and {hi}")
    return n


def _num(v, name, lo, hi):
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise BookingError(f"{name} must be a number")
    if not lo <= n <= hi:
        raise BookingError(f"{name} must be between {lo:g} and {hi:g}")
    return round(n, 2)


def _clean_lot(d, creating):
    out = {}
    if creating or "name" in d:
        name = str(d.get("name", "")).strip()
        if not 2 <= len(name) <= 60:
            raise BookingError("Lot name needs 2 to 60 characters")
        out["name"] = name
    if creating or "kind" in d:
        if d.get("kind") not in LOT_KINDS:
            raise BookingError("Choose a lot type")
        out["kind"] = d["kind"]
    if creating or "address" in d:
        out["address"] = str(d.get("address", "")).strip()[:80]
    if creating or "base_rate" in d:
        out["base_rate"] = _num(d.get("base_rate"), "Base rate", 1, 1000)
    if creating or "covered" in d:
        out["covered"] = 1 if d.get("covered") else 0
    if creating or "open_hour" in d or "close_hour" in d:
        o = _int(d.get("open_hour", 0), "Opening hour", 0, 23)
        c = _int(d.get("close_hour", 24), "Closing hour", 1, 24)
        if (o, c) != (0, 24) and c <= o:
            raise BookingError("Closing time must be after opening time")
        out["open_hour"], out["close_hour"] = o, c
    return out


def _lot(db, lot_id):
    lot = db.execute("SELECT * FROM lots WHERE id=?", (lot_id,)).fetchone()
    if not lot:
        raise BookingError("Parking lot not found", 404)
    return lot


def _live_bookings(db, where, arg):
    return db.execute(f"SELECT COUNT(*) FROM bookings WHERE {where}=? AND status IN ('reserved','active')", (arg,)).fetchone()[0]


def _name_taken(db, name, except_id=0):
    return db.execute("SELECT 1 FROM lots WHERE lower(name)=lower(?) AND id<>?", (name, except_id)).fetchone()


def recalc_grid(db, lot_id):
    r = db.execute("SELECT MAX(r)+1 rows, MAX(c)+1 cols FROM slots WHERE lot_id=?", (lot_id,)).fetchone()
    if r["rows"]:
        db.execute("UPDATE lots SET rows=?, cols=? WHERE id=?", (r["rows"], r["cols"], lot_id))


def admin_create_lot(db, d):
    f = _clean_lot(d, True)
    rows = _int(d.get("rows"), "Rows", 1, MAX_GRID)
    cols = _int(d.get("cols"), "Columns", 1, MAX_GRID)
    total = rows * cols
    acc = _int(d.get("acc", 0), "Accessible bays", 0, total)
    ev = _int(d.get("ev", 0), "EV bays", 0, total)
    compact = _int(d.get("compact", 0), "Compact bays", 0, total)
    if acc + ev + compact > total:
        raise BookingError("EV, accessible and compact bays can't add up to more than the total bays")
    if _name_taken(db, f["name"]):
        raise BookingError("A lot with this name already exists", 409)
    db.execute("BEGIN IMMEDIATE")
    try:
        cur = db.execute(
            "INSERT INTO lots(name,kind,address,rows,cols,base_rate,covered,open_hour,close_hour,active) VALUES(?,?,?,?,?,?,?,?,?,1)",
            (f["name"], f["kind"], f["address"], rows, cols, f["base_rate"], f["covered"], f["open_hour"], f["close_hour"]))
        lid = cur.lastrowid
        cells, kinds = grid_kinds(rows, cols, acc, ev, compact)
        db.executemany("INSERT INTO slots(lot_id,label,r,c,kind) VALUES(?,?,?,?,?)",
                       [(lid, slot_label(r, c), r, c, kinds.get((r, c), "standard")) for r, c in cells])
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return lid


def admin_update_lot(db, lot_id, d):
    lot = _lot(db, lot_id)
    d = dict(d)
    if "open_hour" in d or "close_hour" in d:
        d.setdefault("open_hour", lot["open_hour"])
        d.setdefault("close_hour", lot["close_hour"])
    f = _clean_lot(d, False)
    if "name" in f and _name_taken(db, f["name"], lot_id):
        raise BookingError("A lot with this name already exists", 409)
    if "active" in d:
        active = 1 if d["active"] else 0
        if not active and _live_bookings(db, "lot_id", lot_id):
            raise BookingError("This lot still has active or upcoming bookings. Cancel or finish them before archiving.", 409)
        f["active"] = active
    if not f:
        return
    sets = ", ".join(f"{k}=?" for k in f)
    db.execute(f"UPDATE lots SET {sets} WHERE id=?", (*f.values(), lot_id))


def admin_delete_lot(db, lot_id):
    _lot(db, lot_id)
    if db.execute("SELECT 1 FROM bookings WHERE lot_id=? LIMIT 1", (lot_id,)).fetchone():
        raise BookingError("This lot has booking history, so it can't be deleted. Archive it instead to hide it from drivers.", 409)
    db.execute("BEGIN IMMEDIATE")
    try:
        db.execute("DELETE FROM slots WHERE lot_id=?", (lot_id,))
        db.execute("DELETE FROM occupancy_log WHERE lot_id=?", (lot_id,))
        db.execute("DELETE FROM lots WHERE id=?", (lot_id,))
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise


def admin_add_slots(db, lot_id, d):
    lot = _lot(db, lot_id)
    kind = d.get("kind", "standard")
    if kind not in SLOT_KINDS:
        raise BookingError("Choose a bay type")
    occupied = {(r["r"], r["c"]) for r in db.execute("SELECT r,c FROM slots WHERE lot_id=?", (lot_id,))}
    if d.get("r") is not None and d.get("c") is not None:
        r, c = _int(d["r"], "Row", 0, MAX_GRID - 1), _int(d["c"], "Column", 0, MAX_GRID - 1)
        if (r, c) in occupied:
            raise BookingError("There is already a bay in that position", 409)
        places = [(r, c)]
    else:
        count = _int(d.get("count", 1), "Number of bays", 1, 60)
        places = [(r, c) for r in range(lot["rows"]) for c in range(lot["cols"]) if (r, c) not in occupied][:count]
        r = lot["rows"]
        while len(places) < count:
            if r >= MAX_GRID:
                raise BookingError(f"A lot can have at most {MAX_GRID} rows. Add fewer bays.")
            places += [(r, c) for c in range(lot["cols"])][: count - len(places)]
            r += 1
    db.execute("BEGIN IMMEDIATE")
    try:
        db.executemany("INSERT INTO slots(lot_id,label,r,c,kind) VALUES(?,?,?,?,?)", [(lot_id, slot_label(r, c), r, c, kind) for r, c in places])
        recalc_grid(db, lot_id)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return len(places)


def admin_add_row(db, lot_id, kind="standard"):
    lot = _lot(db, lot_id)
    if kind not in SLOT_KINDS:
        raise BookingError("Choose a bay type")
    if lot["rows"] >= MAX_GRID:
        raise BookingError(f"A lot can have at most {MAX_GRID} rows")
    r = lot["rows"]
    db.execute("BEGIN IMMEDIATE")
    try:
        db.executemany("INSERT INTO slots(lot_id,label,r,c,kind) VALUES(?,?,?,?,?)", [(lot_id, slot_label(r, c), r, c, kind) for c in range(lot["cols"])])
        recalc_grid(db, lot_id)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return lot["cols"]


def _slot(db, slot_id):
    sl = db.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()
    if not sl:
        raise BookingError("Bay not found", 404)
    return sl


def admin_update_slot(db, slot_id, d):
    sl = _slot(db, slot_id)
    sets = {}
    if "kind" in d and d["kind"] != sl["kind"]:
        if d["kind"] not in SLOT_KINDS:
            raise BookingError("Choose a bay type")
        if _live_bookings(db, "slot_id", slot_id):
            raise BookingError("This bay has an active or upcoming booking, so its type can't change yet", 409)
        sets["kind"] = d["kind"]
    if "blocked" in d:
        blocked = 1 if d["blocked"] else 0
        if blocked and _live_bookings(db, "slot_id", slot_id):
            raise BookingError("This bay has a live booking. Wait for it to finish first.", 409)
        sets["blocked"] = blocked
        if blocked:
            sets["sensor"] = 0
    if sets:
        db.execute(f"UPDATE slots SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), slot_id))
    return db.execute("SELECT * FROM slots WHERE id=?", (slot_id,)).fetchone()


def admin_delete_slot(db, slot_id):
    sl = _slot(db, slot_id)
    if db.execute("SELECT 1 FROM bookings WHERE slot_id=? LIMIT 1", (slot_id,)).fetchone():
        raise BookingError("This bay has booking history, so it can't be deleted. Close it for maintenance instead.", 409)
    if db.execute("SELECT COUNT(*) FROM slots WHERE lot_id=?", (sl["lot_id"],)).fetchone()[0] <= 1:
        raise BookingError("A lot needs at least one bay. Archive the lot instead.", 409)
    db.execute("DELETE FROM slots WHERE id=?", (slot_id,))
    recalc_grid(db, sl["lot_id"])


def admin_bays(db, lot_id):
    lot = _lot(db, lot_id)
    n = now()
    slots = slot_states(db, lot_id, n, n + timedelta(minutes=30))
    info = {}
    for b in db.execute(
        """SELECT slot_id, code, vehicle_no, status, start_at, end_at FROM bookings
           WHERE lot_id=? AND status IN ('active','reserved') AND end_at > ? ORDER BY status='active' DESC, start_at""",
            (lot_id, s(n))):
        info.setdefault(b["slot_id"], {"code": b["code"], "vehicle_no": b["vehicle_no"], "status": b["status"],
                                       "start": iso(b["start_at"]), "end": iso(b["end_at"])})
    for sl in slots:
        sl["booking"] = info.get(sl["id"])
    return {"slots": slots, "recs": [], "layout": {"rows": lot["rows"], "cols": lot["cols"], "lane_every": LANE_EVERY}, "now": iso(s(n)),
            "lot": {"id": lot["id"], "name": lot["name"]}}


def admin_lots(db):
    rain, event = weather(db)
    since = s(now() - timedelta(days=30))
    out = []
    for l in db.execute("SELECT * FROM lots ORDER BY id").fetchall():
        live = lot_live(db, l, rain, event)
        kinds = {r["kind"]: r["n"] for r in db.execute("SELECT kind, COUNT(*) n FROM slots WHERE lot_id=? GROUP BY kind", (l["id"],))}
        agg = db.execute(
            """SELECT COUNT(*) total, SUM(status IN ('reserved','active')) live,
                      COALESCE(SUM(CASE WHEN status='completed' AND closed_at>=? THEN final_fee END),0) rev
               FROM bookings WHERE lot_id=?""", (since, l["id"])).fetchone()
        out.append({
            "id": l["id"], "name": l["name"], "kind": l["kind"], "address": l["address"], "base_rate": l["base_rate"],
            "covered": bool(l["covered"]), "open_hour": l["open_hour"], "close_hour": l["close_hour"], "active": bool(l["active"]),
            "rows": l["rows"], "cols": l["cols"], "capacity": live["capacity"], "kinds": kinds, "occupancy": live["occupancy"],
            "multiplier": live["multiplier"], "price_now": live["price_now"], "live_bookings": agg["live"] or 0,
            "total_bookings": agg["total"], "revenue_30d": round(agg["rev"], 0),
        })
    return out


def admin_users(db, q=None):
    like = f"%{(q or '').strip()}%"
    rows = db.execute(
        """SELECT u.id, u.name, u.email, u.phone, u.role, u.active, u.created_at, COUNT(b.id) bookings,
                  COALESCE(SUM(CASE WHEN b.status='completed' THEN b.final_fee END),0) spent
           FROM users u LEFT JOIN bookings b ON b.user_id=u.id
           WHERE u.name LIKE ? OR u.email LIKE ? GROUP BY u.id ORDER BY u.role='admin' DESC, u.created_at DESC LIMIT 200""", (like, like)).fetchall()
    return [{**dict(r), "active": bool(r["active"]), "spent": round(r["spent"], 2), "created_at": iso(r["created_at"])} for r in rows]


def admin_update_user(db, uid, d, actor):
    u = db.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise BookingError("User not found", 404)
    sets = {}
    if "role" in d:
        if d["role"] not in ("admin", "user"):
            raise BookingError("Invalid role")
        if u["id"] == actor["id"] and d["role"] != u["role"]:
            raise BookingError("You can't change your own role")
        if u["role"] == "admin" and d["role"] == "user" and db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0] <= 1:
            raise BookingError("There must be at least one active admin")
        sets["role"] = d["role"]
    if "active" in d:
        active = 1 if d["active"] else 0
        if not active and u["id"] == actor["id"]:
            raise BookingError("You can't disable your own account")
        if not active and u["role"] == "admin" and db.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1 AND id<>?", (uid,)).fetchone()[0] < 1:
            raise BookingError("There must be at least one active admin")
        sets["active"] = active
    if sets:
        db.execute(f"UPDATE users SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), uid))


def admin_bookings(db, q=None, status=None, limit=25, offset=0):
    where, args = [], []
    if q and q.strip():
        like = f"%{q.strip()}%"
        where.append("(b.code LIKE ? OR b.vehicle_no LIKE ? OR u.email LIKE ? OR u.name LIKE ? OR l.name LIKE ?)")
        args += [like, like.upper().replace(" ", ""), like, like, like]
    if status in ("reserved", "active", "completed", "cancelled", "no_show"):
        where.append("b.status=?")
        args.append(status)
    w = ("WHERE " + " AND ".join(where)) if where else ""
    base = "FROM bookings b JOIN lots l ON l.id=b.lot_id JOIN slots s ON s.id=b.slot_id JOIN users u ON u.id=b.user_id " + w
    total = db.execute("SELECT COUNT(*) " + base, args).fetchone()[0]
    rows = db.execute(
        "SELECT b.code, b.vehicle_no, b.vehicle_type, b.status, b.start_at, b.end_at, b.final_fee, b.est_fee, b.payment_method, "
        "l.name lot, s.label slot, u.email, u.name driver " + base + " ORDER BY b.created_at DESC, b.id DESC LIMIT ? OFFSET ?",
        (*args, limit, offset)).fetchall()
    return total, [{**dict(r), "start_at": iso(r["start_at"]), "end_at": iso(r["end_at"])} for r in rows]


def admin_settings(db):
    lo, hi = pricing_limits(db)
    rain, event = weather(db)
    return {"rain": rain, "event": event, "booking_fee": booking_fee(db), "min_mult": lo, "max_mult": hi}


def admin_save_settings(db, d):
    for k in ("rain", "event"):
        if k in d:
            set_setting(db, k, 1 if d[k] else 0)
    if "booking_fee" in d:
        set_setting(db, "booking_fee", _num(d["booking_fee"], "Booking fee", 0, 500))
    if "min_mult" in d or "max_mult" in d:
        cur_lo, cur_hi = pricing_limits(db)
        lo = _num(d.get("min_mult", cur_lo), "Price floor", 0.5, 1.0)
        hi = _num(d.get("max_mult", cur_hi), "Price cap", 1.0, 3.0)
        if lo > hi:
            raise BookingError("Price floor can't be above the cap")
        set_setting(db, "min_mult", lo)
        set_setting(db, "max_mult", hi)
    return admin_settings(db)
