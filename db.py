"""SQLite schema, connection helper and first-run seeding."""
from __future__ import annotations

import os
import random
import sqlite3
from datetime import timedelta

import numpy as np
from werkzeug.security import generate_password_hash

from config import Config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, phone TEXT,
  password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user', created_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS lots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, kind TEXT NOT NULL, address TEXT, rows INTEGER NOT NULL, cols INTEGER NOT NULL,
  base_rate REAL NOT NULL, covered INTEGER NOT NULL DEFAULT 0,
  open_hour INTEGER NOT NULL DEFAULT 0, close_hour INTEGER NOT NULL DEFAULT 24,
  active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS slots(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lot_id INTEGER NOT NULL REFERENCES lots(id), label TEXT NOT NULL, r INTEGER NOT NULL, c INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'standard', blocked INTEGER NOT NULL DEFAULT 0, sensor INTEGER NOT NULL DEFAULT 0,
  UNIQUE(lot_id, label)
);
CREATE TABLE IF NOT EXISTS bookings(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE, user_id INTEGER NOT NULL REFERENCES users(id),
  lot_id INTEGER NOT NULL REFERENCES lots(id), slot_id INTEGER NOT NULL REFERENCES slots(id),
  vehicle_no TEXT NOT NULL, vehicle_type TEXT NOT NULL,
  start_at TEXT NOT NULL, end_at TEXT NOT NULL, status TEXT NOT NULL,
  rate REAL NOT NULL, multiplier REAL NOT NULL, booking_fee REAL NOT NULL DEFAULT 0,
  est_fee REAL NOT NULL DEFAULT 0, final_fee REAL,
  checkin_at TEXT, checkout_at TEXT, closed_at TEXT, payment_method TEXT, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_bookings_slot ON bookings(slot_id, start_at, end_at);
CREATE INDEX IF NOT EXISTS ix_bookings_user ON bookings(user_id, start_at);
CREATE INDEX IF NOT EXISTS ix_bookings_lot ON bookings(lot_id, status, start_at);
CREATE INDEX IF NOT EXISTS ix_bookings_vehicle ON bookings(vehicle_no);
CREATE TABLE IF NOT EXISTS occupancy_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, lot_id INTEGER NOT NULL, ts TEXT NOT NULL,
  occupied INTEGER NOT NULL, capacity INTEGER NOT NULL, predicted REAL
);
CREATE INDEX IF NOT EXISTS ix_occ_lot_ts ON occupancy_log(lot_id, ts);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

LOTS = [
    dict(name="Orchid Mall", kind="mall", address="Level P1, East entrance", rows=6, cols=10, base_rate=40, covered=1, open_hour=8, close_hour=23, ev=6, acc=3, compact=6),
    dict(name="Techpark Block C", kind="office", address="Basement 2, Gate 4", rows=5, cols=10, base_rate=30, covered=1, open_hour=6, close_hour=22, ev=5, acc=2, compact=5),
    dict(name="Central Station", kind="station", address="Forecourt, platform side", rows=6, cols=12, base_rate=25, covered=0, open_hour=0, close_hour=24, ev=4, acc=4, compact=8),
    dict(name="Skyline Airport P2", kind="airport", address="Terminal 2, short stay", rows=8, cols=12, base_rate=70, covered=1, open_hour=0, close_hour=24, ev=8, acc=4, compact=8),
    dict(name="Greenfield Campus", kind="campus", address="Main block, north gate", rows=5, cols=8, base_rate=15, covered=0, open_hour=6, close_hour=22, ev=3, acc=2, compact=6),
]

FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Ananya", "Vivaan", "Ishita", "Arjun", "Sara", "Nikhil", "Tara", "Dev", "Riya"]
LAST = ["Sharma", "Verma", "Singh", "Gupta", "Mehta", "Nair", "Rao", "Khan", "Joshi", "Iyer", "Das", "Patel", "Bose", "Kapoor"]
STATES = ["RJ", "DL", "MH", "KA", "UP", "GJ", "HR", "TN", "MP", "PB"]


def connect(path: str | None = None) -> sqlite3.Connection:
    path = path or Config.DATABASE_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def _seed_lots(db):
    import services as sv
    for lot in LOTS:
        cur = db.execute(
            "INSERT INTO lots(name,kind,address,rows,cols,base_rate,covered,open_hour,close_hour) VALUES(?,?,?,?,?,?,?,?,?)",
            (lot["name"], lot["kind"], lot["address"], lot["rows"], lot["cols"], lot["base_rate"], lot["covered"], lot["open_hour"], lot["close_hour"]))
        lid = cur.lastrowid
        cells, kinds = sv.grid_kinds(lot["rows"], lot["cols"], lot["acc"], lot["ev"], lot["compact"])
        db.executemany(
            "INSERT INTO slots(lot_id,label,r,c,kind) VALUES(?,?,?,?,?)",
            [(lid, sv.slot_label(r, c), r, c, kinds.get((r, c), "standard")) for r, c in cells])


def _plate(rng):
    return f"{rng.choice(STATES)}{rng.randint(1, 60):02d}{''.join(rng.choices('ABCDEFGHJKLMNPRSTUVWXYZ', k=2))}{rng.randint(1000, 9999)}"


def _seed_demo(db):
    """Users, three weeks of history, live reservations, sensor state and an occupancy log."""
    from ml.data import true_duration_minutes
    from ml.predict import hub
    import services as sv

    rng = random.Random(2026)
    nrng = np.random.default_rng(2026)
    n = sv.now()
    fee = Config.BOOKING_FEE

    demo_hash = generate_password_hash(Config.DEMO_PASSWORD)
    db.execute("INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
               ("Demo Driver", Config.DEMO_EMAIL, "9800000001", demo_hash, "user", sv.s(n - timedelta(days=40))))
    uids = []
    for i in range(14):
        nm = f"{FIRST[i]} {LAST[(i * 3) % len(LAST)]}"
        cur = db.execute("INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                         (nm, f"{nm.lower().replace(' ', '.')}@example.com", f"98{rng.randint(10000000, 99999999)}", demo_hash, "user",
                          sv.s(n - timedelta(days=rng.randint(5, 90)))))
        uids.append(cur.lastrowid)
    demo_id = db.execute("SELECT id FROM users WHERE email=?", (Config.DEMO_EMAIL,)).fetchone()["id"]
    all_uids = uids

    lots = db.execute("SELECT * FROM lots ORDER BY id").fetchall()
    slots_by_lot = {l["id"]: db.execute("SELECT * FROM slots WHERE lot_id=?", (l["id"],)).fetchall() for l in lots}
    veh_types, veh_p = ["car", "suv", "bike", "ev"], [0.5, 0.2, 0.2, 0.1]

    def pick_slot(lot_id, veh):
        pool = [x for x in slots_by_lot[lot_id] if x["kind"] != "accessible" and sv.slot_allowed(x["kind"], veh, False)[0]]
        return rng.choice(pool)

    # ---- three weeks of completed / cancelled / no-show history
    base = {}
    for l in lots:
        # a reference week (Mon..Sun) used only to read the demand curve
        monday = n.replace(hour=0, minute=0, second=0) - timedelta(days=n.weekday())
        times = [monday + timedelta(days=d, hours=h) for d in range(7) for h in range(24)]
        vals = hub.forecast_many(l["kind"], times)
        base[l["id"]] = {(t.weekday(), t.hour): v for t, v in zip(times, vals)}

    rows = []
    for l in lots:
        cap = l["rows"] * l["cols"]
        for d in range(21, -1, -1):
            day = n.replace(hour=0, minute=0, second=0) - timedelta(days=d)
            rainy = nrng.random() < 0.2
            for h in range(24):
                t = day + timedelta(hours=h)
                if t > n - timedelta(hours=1):
                    break
                if not sv.lot_open(l, t, t + timedelta(minutes=59)):
                    continue
                f = base[l["id"]][(t.weekday(), h)]
                k = int(nrng.poisson(cap * f * 0.05))
                for _ in range(k):
                    veh = rng.choices(veh_types, veh_p)[0]
                    sl = pick_slot(l["id"], veh)
                    start = t + timedelta(minutes=rng.randint(0, 59))
                    dur = true_duration_minutes(l["kind"], h, int(t.weekday() >= 5), veh, nrng)
                    planned = min(24, max(0.5, math_ceil_half(dur * rng.uniform(0.85, 1.15) / 60)))
                    end = start + timedelta(hours=planned)
                    ci = start + timedelta(minutes=rng.randint(-10, 12))
                    co = ci + timedelta(minutes=dur)
                    if co > n - timedelta(minutes=3):
                        continue
                    mult = sv.multiplier(f)
                    uid = rng.choice(all_uids)
                    created = start - timedelta(hours=rng.randint(1, 48))
                    roll = rng.random()
                    if roll < 0.06:
                        rows.append((None, uid, l["id"], sl["id"], _plate(rng), veh, sv.s(start), sv.s(end), "cancelled", l["base_rate"], mult,
                                     fee, 0, 0.0, None, None, sv.s(created + timedelta(hours=1)), None, sv.s(created)))
                        continue
                    if roll < 0.09:
                        rows.append((None, uid, l["id"], sl["id"], _plate(rng), veh, sv.s(start), sv.s(end), "no_show", l["base_rate"], mult,
                                     fee, 0, fee, None, None, sv.s(start + timedelta(minutes=31)), None, sv.s(created)))
                        continue
                    hourly = l["base_rate"] * mult
                    est = round(hourly * planned + fee, 2)
                    bl = sv.bill(hourly, fee, ci, co, end)
                    final = bl["total"]
                    a = rng.random()
                    if a < 0.008:      # long overstay
                        co = co + timedelta(hours=rng.uniform(10, 24))
                        final = sv.bill(hourly, fee, ci, co, end)["total"]
                    elif a < 0.015:    # long stay, nothing paid
                        co = ci + timedelta(hours=rng.uniform(9, 20))
                        final = fee
                    elif a < 0.022:    # minutes in/out but charged like a long stay
                        co = ci + timedelta(minutes=rng.randint(2, 9))
                        final = round(hourly * rng.uniform(4, 9) + fee, 2)
                    if co > n - timedelta(minutes=3):
                        continue
                    rows.append((None, uid, l["id"], sl["id"], _plate(rng), veh, sv.s(start), sv.s(end), "completed", l["base_rate"], mult,
                                 fee, est, final, sv.s(ci), sv.s(co), sv.s(co), rng.choices(["upi", "card", "cash"], [0.6, 0.25, 0.15])[0], sv.s(created)))
    # same vehicle in two lots at the same time (cloned plate demo)
    for i in range(2):
        plate = _plate(rng)
        t0 = n - timedelta(days=3 + i, hours=5)
        for j, l in enumerate(lots[2 + i: 4 + i]):
            sl = pick_slot(l["id"], "car")
            rows.append((None, demo_id if j == 0 else rng.choice(uids), l["id"], sl["id"], plate, "car", sv.s(t0), sv.s(t0 + timedelta(hours=2)), "completed",
                         l["base_rate"], 1.0, fee, 100, l["base_rate"] * 2 + fee, sv.s(t0), sv.s(t0 + timedelta(hours=2)), sv.s(t0 + timedelta(hours=2)), "upi", sv.s(t0 - timedelta(hours=3))))

    codes = set()
    final_rows = []
    for r in rows:
        while True:
            code = "NP" + "".join(rng.choices("ABCDEFGHJKMNPQRSTUVWXYZ23456789", k=6))
            if code not in codes:
                codes.add(code)
                break
        row = (code,) + r[1:]
        if row[1] in uids and rng.random() < 0.012:      # give the demo driver a modest history
            row = (row[0], demo_id) + row[2:]
        final_rows.append(row)
    db.execute("BEGIN")
    db.executemany(
        """INSERT INTO bookings(code,user_id,lot_id,slot_id,vehicle_no,vehicle_type,start_at,end_at,status,rate,multiplier,
                                booking_fee,est_fee,final_fee,checkin_at,checkout_at,closed_at,payment_method,created_at)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", final_rows)
    db.execute("COMMIT")

    # ---- live state: sensors follow the forecast, plus a few live bookings
    used = set()

    def add_live(uid, lot, status, start, end, veh="car", slot=None):
        sl = slot or rng.choice([x for x in slots_by_lot[lot["id"]] if x["kind"] == "standard" and x["id"] not in used])
        used.add(sl["id"])
        mult = sv.multiplier(base[lot["id"]][(start.weekday(), start.hour)])
        hourly = lot["base_rate"] * mult
        code = "NP" + "".join(rng.choices("ABCDEFGHJKMNPQRSTUVWXYZ23456789", k=6))
        est = round(hourly * (end - start).total_seconds() / 3600 + fee, 2)
        db.execute(
            """INSERT INTO bookings(code,user_id,lot_id,slot_id,vehicle_no,vehicle_type,start_at,end_at,status,rate,multiplier,
                                    booking_fee,est_fee,checkin_at,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (code, uid, lot["id"], sl["id"], _plate(rng), veh, sv.s(start), sv.s(end), status, lot["base_rate"], mult, fee, est,
             sv.s(start) if status == "active" else None, sv.s(start - timedelta(hours=3))))
        if status == "active":
            db.execute("UPDATE slots SET sensor=1 WHERE id=?", (sl["id"],))
        return code

    station = next(x for x in lots if x["kind"] == "station")
    airport = next(x for x in lots if x["kind"] == "airport")
    add_live(demo_id, station, "active", n - timedelta(minutes=40), n + timedelta(hours=3))
    add_live(demo_id, airport, "reserved", n + timedelta(hours=3), n + timedelta(hours=8), "suv")
    for l in lots:
        cap = l["rows"] * l["cols"]
        if not sv.lot_open(l, n, n + timedelta(minutes=30)):
            continue
        for _ in range(max(1, round(cap * 0.05))):
            add_live(rng.choice(uids), l, "active", n - timedelta(minutes=rng.randint(10, 120)), n + timedelta(hours=rng.randint(1, 4)))
        for _ in range(max(1, round(cap * 0.05))):
            st = n + timedelta(minutes=rng.randint(5, 25))
            add_live(rng.choice(uids), l, "reserved", st, st + timedelta(hours=rng.randint(1, 4)))
        usable = len(slots_by_lot[l["id"]])
        target = int(round(base[l["id"]][(n.weekday(), n.hour)] * usable))
        have = db.execute("SELECT COUNT(*) FROM slots WHERE lot_id=? AND sensor=1", (l["id"],)).fetchone()[0]
        reserved_ids = {r["slot_id"] for r in db.execute("SELECT slot_id FROM bookings WHERE lot_id=? AND status IN ('reserved','active')", (l["id"],))}
        free = [x["id"] for x in slots_by_lot[l["id"]] if x["id"] not in reserved_ids]
        rng.shuffle(free)
        for sid in free[: max(0, target - have)]:
            db.execute("UPDATE slots SET sensor=1 WHERE id=?", (sid,))

    # ---- 72 h occupancy log (actual includes weather the model was not told about)
    log = []
    for l in lots:
        cap = l["rows"] * l["cols"]
        t0 = n.replace(minute=0, second=0) - timedelta(hours=72)
        times = [t0 + timedelta(hours=i) for i in range(72)]
        pred = hub.forecast_many(l["kind"], times)
        rain_day = {(t0 + timedelta(days=i)).date(): nrng.random() < 0.3 for i in range(5)}
        act_rain = hub.forecast_many(l["kind"], times, 1, 0)
        for t, p, pr in zip(times, pred, act_rain):
            a = (pr if rain_day.get(t.date()) else p) + nrng.normal(0, 0.03)
            log.append((l["id"], sv.s(t), int(round(min(1, max(0, a)) * cap)), cap, round(p, 3)))
    db.executemany("INSERT INTO occupancy_log(lot_id,ts,occupied,capacity,predicted) VALUES(?,?,?,?,?)", log)


def math_ceil_half(x: float) -> float:
    import math
    return math.ceil(x * 2) / 2


def _migrate(db):
    """Add columns introduced after the first release to databases created earlier."""
    for table, col in (("users", "active"), ("lots", "active")):
        cols = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        if col not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {col} INTEGER NOT NULL DEFAULT 1")


def init_db(path: str | None = None):
    db = connect(path)
    db.executescript(SCHEMA)
    _migrate(db)
    if db.execute("SELECT COUNT(*) FROM lots").fetchone()[0] == 0:
        _seed_lots(db)
    import services as sv
    if not db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
        db.execute("INSERT INTO users(name,email,phone,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
                   ("Operations Admin", Config.ADMIN_EMAIL, None, generate_password_hash(Config.ADMIN_PASSWORD), "admin", sv.s(sv.now())))
    if Config.SEED_DEMO_DATA and not db.execute("SELECT 1 FROM settings WHERE key='seeded'").fetchone():
        _seed_demo(db)
        sv.set_setting(db, "seeded", "1")
        sv.set_setting(db, "rain", "0")
        sv.set_setting(db, "event", "0")
    db.close()
