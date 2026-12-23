"""
IoT sensor simulator ("digital twin").

Real garages report occupied/free per bay from ultrasonic or camera sensors.
Here a background thread nudges walk-in occupancy toward what the ML model
expects for the current hour, so the live map always looks alive and
consistent with the forecast. Replace `tick()` with a real MQTT / HTTP sensor
feed in production.
"""
from __future__ import annotations

import os
import random
import threading
import time
import traceback
from datetime import timedelta

import db as dbm
import services as sv
from config import Config
from ml.predict import hub

_started = False
_lock_handle = None


def _lot_slots(conn, lot_id):
    return conn.execute("SELECT id, sensor, blocked, kind FROM slots WHERE lot_id=?", (lot_id,)).fetchall()


def tick(conn, rng: random.Random):
    n = sv.now()
    sv.expire_no_shows(conn)
    rain, event = sv.weather(conn)
    for lot in conn.execute("SELECT * FROM lots WHERE active=1").fetchall():
        slots = _lot_slots(conn, lot["id"])
        active = {r["slot_id"] for r in conn.execute("SELECT slot_id FROM bookings WHERE lot_id=? AND status='active'", (lot["id"],))}
        held = {r["slot_id"] for r in conn.execute(
            "SELECT slot_id FROM bookings WHERE lot_id=? AND status='reserved' AND start_at < ?",
            (lot["id"], sv.s(n + timedelta(hours=3))))}
        soon = {r["slot_id"] for r in conn.execute(
            "SELECT slot_id FROM bookings WHERE lot_id=? AND status='reserved' AND start_at < ?",
            (lot["id"], sv.s(n + timedelta(minutes=30))))}
        usable = [x for x in slots if not x["blocked"]]
        if not sv.lot_open(lot, n, n + timedelta(minutes=1)):
            conn.execute("UPDATE slots SET sensor=0 WHERE lot_id=? AND sensor=1 AND id NOT IN (%s)" % (",".join(map(str, active)) or "0"), (lot["id"],))
            continue
        target = hub.forecast_at(lot["kind"], n, rain, event) * len(usable) + rng.gauss(0, 1.0)
        current = sum(1 for x in usable if x["sensor"]) + len(soon - {x["id"] for x in usable if x["sensor"]})
        delta = target - current
        step = int(max(-3, min(3, round(delta))))
        if step == 0 and rng.random() < 0.35:
            step = rng.choice([-1, 1])
        if step > 0:
            cands = [x["id"] for x in usable if not x["sensor"] and x["id"] not in held and x["kind"] != "accessible"]
            rng.shuffle(cands)
            for sid in cands[:step]:
                conn.execute("UPDATE slots SET sensor=1 WHERE id=?", (sid,))
        elif step < 0:
            walk = [x["id"] for x in usable if x["sensor"] and x["id"] not in active]
            rng.shuffle(walk)
            for sid in walk[:-step]:
                conn.execute("UPDATE slots SET sensor=0 WHERE id=?", (sid,))
        # occupancy log every 15 minutes
        last = conn.execute("SELECT ts FROM occupancy_log WHERE lot_id=? ORDER BY ts DESC LIMIT 1", (lot["id"],)).fetchone()
        if not last or sv.parse(last["ts"]) <= n - timedelta(minutes=15):
            live = sv.lot_live(conn, lot, rain, event)
            conn.execute(
                "INSERT INTO occupancy_log(lot_id,ts,occupied,capacity,predicted) VALUES(?,?,?,?,?)",
                (lot["id"], sv.s(n), live["occupied"] + live["reserved"], live["capacity"],
                 round(hub.forecast_at(lot["kind"], n, 0, 0), 3)))
    conn.execute("DELETE FROM occupancy_log WHERE ts < ?", (sv.s(n - timedelta(days=14)),))


def burst(conn, lot_id: int, count: int = 8):
    """Simulate a rush: `count` extra vehicles arrive at once. Returns how many bays were filled."""
    n = sv.now()
    held = {r["slot_id"] for r in conn.execute(
        "SELECT slot_id FROM bookings WHERE lot_id=? AND status='reserved' AND start_at < ?", (lot_id, sv.s(n + timedelta(hours=3))))}
    cands = [x["id"] for x in conn.execute(
        "SELECT id FROM slots WHERE lot_id=? AND sensor=0 AND blocked=0 AND kind<>'accessible'", (lot_id,)) if x["id"] not in held]
    random.shuffle(cands)
    for sid in cands[:count]:
        conn.execute("UPDATE slots SET sensor=1 WHERE id=?", (sid,))
    return len(cands[:count])


def clear_walkins(conn, lot_id: int):
    conn.execute(
        "UPDATE slots SET sensor=0 WHERE lot_id=? AND sensor=1 AND id NOT IN (SELECT slot_id FROM bookings WHERE status='active')", (lot_id,))


def _loop():
    rng = random.Random()
    conn = dbm.connect()
    while True:
        try:
            tick(conn, rng)
        except Exception:
            traceback.print_exc()
        time.sleep(Config.SIM_INTERVAL)


def start():
    """Start the background thread once per machine (file lock guards multi-worker servers)."""
    global _started, _lock_handle
    if _started or not Config.ENABLE_SIMULATOR:
        return
    try:
        import fcntl
        os.makedirs(os.path.dirname(Config.DATABASE_PATH), exist_ok=True)
        _lock_handle = open(os.path.join(os.path.dirname(Config.DATABASE_PATH), "simulator.lock"), "w")
        fcntl.flock(_lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass                      # Windows: single-process dev server, no lock needed
    except OSError:
        return                    # another worker already runs the simulator
    _started = True
    threading.Thread(target=_loop, name="sensor-simulator", daemon=True).start()
