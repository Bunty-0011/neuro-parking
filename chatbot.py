"""
Neuro, the parking assistant.

Pipeline: text -> intent classifier (TF-IDF + LogisticRegression, trained on
English + Hinglish phrases) -> entity lookup (lot name) -> answer built from
LIVE data (availability, prices, forecasts, the user's bookings).
"""
from __future__ import annotations

import re
from difflib import get_close_matches

import services as sv
from config import Config
from ml.predict import hub

ALIASES = {
    "mall": ["mall", "orchid", "shopping"],
    "office": ["office", "techpark", "tech park", "block c", "work"],
    "station": ["station", "central", "railway", "train", "metro"],
    "airport": ["airport", "skyline", "flight", "terminal"],
    "campus": ["campus", "greenfield", "college", "university", "school"],
}
HINGLISH = set("kahan kya hai hain hoga milegi milega karo karna karni kare chahiye mujhe mera meri mere kitna kitne kitni "
               "nahi nhi kab kaise kyu kyun tum aap bhai yaar jagah gaadi paise abhi kal shaam subah raat batao dikhao "
               "kaun hota hota ho hu hun mai main liye ke ka ki ko se pe par".split())
MIN_CONFIDENCE = 0.26


def money(x) -> str:
    x = float(x)
    return f"{Config.CURRENCY}{x:.0f}" if abs(x - round(x)) < 0.005 else f"{Config.CURRENCY}{x:.2f}"


def is_hinglish(text: str) -> bool:
    toks = re.findall(r"[a-z]+", text.lower())
    return sum(t in HINGLISH for t in toks) >= 2 or (len(toks) <= 3 and any(t in HINGLISH for t in toks))


def find_lot(lots, text: str):
    t = text.lower()
    for l in lots:
        if l["name"].lower() in t:
            return l
    for l in lots:
        if any(a in t for a in ALIASES.get(l["kind"], [])):
            return l
    words = re.findall(r"[a-z]{4,}", t)
    pool = {w: l for l in lots for w in re.findall(r"[a-z]{4,}", l["name"].lower())}
    for w in words:
        m = get_close_matches(w, list(pool), n=1, cutoff=0.82)
        if m:
            return pool[m[0]]
    return None


def _lot_line(l):
    if not l["is_open"]:
        return f"**{l['name']}**: closed right now (opens {l['open_hour']:02d}:00)"
    return f"**{l['name']}**: {l['free']} of {l['capacity']} bays free, {money(l['price_now'])}/h"


def respond(db, user, text: str, ctx: dict):
    text = (text or "").strip()[:300]
    if not text:
        return {"reply": "Type a question and I'll look it up.", "intent": "empty", "confidence": 0, "suggestions": [], "link": None}
    hi = is_hinglish(text)
    lots = sv.lots_live(db)
    lot = find_lot(lots, text)
    intent, conf = hub.classify(text)
    intent = str(intent)
    if conf < MIN_CONFIDENCE and not lot:
        intent = "unknown"
    if lot and intent in ("find_parking", "unknown") and conf < 0.6:
        intent = "lot_status"
    if lot:
        ctx["last_lot"] = lot["id"]
    elif ctx.get("last_lot") and intent in ("lot_status", "price", "best_time", "surge_reason"):
        lot = next((l for l in lots if l["id"] == ctx["last_lot"]), None)

    name = (user["name"].split()[0] if user else "")
    link, sugg = None, ["Find parking", "Best time to arrive", "How does pricing work?"]
    rain, event = sv.weather(db)

    if intent == "greeting":
        r = (f"Namaste{', ' + name if name else ''}! Main Neuro hoon, aapka parking assistant. Main free bay dhundh sakta hoon, price bata sakta hoon aur bheed ka forecast de sakta hoon."
             if hi else f"Hi{' ' + name if name else ''}! I'm Neuro, your parking assistant. I can find a free bay, compare prices, forecast the busy hours or look up your booking.")
    elif intent == "goodbye":
        r = "Theek hai, safe drive!" if hi else "Safe driving! I'm here whenever you need a bay."
        sugg = []
    elif intent == "thanks":
        r = "Koi baat nahi! Aur kuch chahiye to poochiye." if hi else "Anytime! Ask me if you need anything else."
    elif intent == "identity":
        r = "I'm Neuro, a small ML-powered assistant. I classify what you ask with a text model, then answer from live bay sensors, forecasts and your bookings."
        sugg = ["How does the AI work?", "Find parking"]
    elif intent == "find_parking":
        ordered = sorted([l for l in lots if l["is_open"]], key=lambda l: -l["free"])
        lines = [_lot_line(l) for l in ordered[:5]] or ["Every lot is closed right now. You can still book for when they open."]
        r = ("Abhi ye lots khali hain:\n" if hi else "Here's what's free right now:\n") + "\n".join("• " + x for x in lines)
        link = {"label": "Open all lots", "url": "/lots"}
        sugg = ["Cheapest right now", "Best time to arrive", "EV charging"]
    elif intent == "lot_status":
        if lot:
            fk = lot["free_by_kind"]
            tr = {"rising": "filling up over the next hours", "falling": "emptying over the next hours", "steady": "holding steady"}[lot["trend"]]
            if not lot["is_open"]:
                r = f"**{lot['name']}** is closed right now. It's open {lot['open_hour']:02d}:00 to {lot['close_hour'] % 24:02d}:00 and you can already book for then."
            else:
                r = (f"**{lot['name']}** has {lot['free']} of {lot['capacity']} bays free ({round(lot['occupancy'] * 100)}% full), "
                     f"{fk['ev']} EV and {fk['accessible']} accessible. Price now is {money(lot['price_now'])}/h (x{lot['multiplier']:g}). "
                     f"The model says it's {tr}.")
            link = {"label": f"Open {lot['name']}", "url": f"/lot/{lot['id']}"}
            sugg = ["Best time to arrive", "Why this price?"]
        else:
            r = "Which lot do you mean?\n" + "\n".join("• " + _lot_line(l) for l in lots)
            sugg = [l["name"] for l in lots[:3]]
    elif intent == "price":
        if lot:
            r = (f"**{lot['name']}** costs {money(lot['price_now'])}/h right now (base {money(lot['base_rate'])} x {lot['multiplier']:g}, "
                 f"because it's {round(lot['occupancy'] * 100)}% full and the forecast is {round(lot['forecast'][1] * 100)}% in an hour).")
            link = {"label": "Get an exact quote", "url": f"/lot/{lot['id']}"}
        else:
            cheap = sorted([l for l in lots if l["is_open"]], key=lambda l: l["price_now"])[:3]
            r = "Cheapest open lots right now:\n" + "\n".join(f"• **{l['name']}**: {money(l['price_now'])}/h, {l['free']} free" for l in cheap) if cheap else "All lots are closed at the moment."
            link = {"label": "Compare all lots", "url": "/lots"}
        sugg = ["Why this price?", "Best time to arrive"]
    elif intent == "surge_reason":
        r = ("Prices follow demand. The model forecasts how full a lot will be during your stay and the hourly rate moves between x0.85 (quiet) and x2.0 (nearly full). "
             "Quote you get at booking is locked in.\n")
        r += "\n".join(f"• {l['name']}: x{l['multiplier']:g}" for l in lots if l["is_open"])
        sugg = ["Best time to arrive", "Cheapest right now"]
    elif intent == "best_time":
        target = lot or min([l for l in lots if l["is_open"]] or lots, key=lambda l: l["occupancy"])
        curve = sv.forecast_curve(db, db.execute("SELECT * FROM lots WHERE id=?", (target["id"],)).fetchone(), 18, rain, event)
        b, p = curve["best"], curve["peak"]
        r = (f"For **{target['name']}**, the quietest slot in the next 18 hours is **{b['label']}** (about {round(b['occ'] * 100)}% full, {money(b['price'])}/h). "
             f"The busiest is **{p['label']}** at ~{round(p['occ'] * 100)}%.")
        if curve["saving_pct"] > 4:
            r += f" Arriving at the quiet time is about {curve['saving_pct']}% cheaper than now."
        link = {"label": "See the full forecast", "url": f"/lot/{target['id']}"}
        sugg = ["Find parking", "How does the AI work?"]
    elif intent == "ev_charging":
        have = [l for l in lots if l["free_by_kind"]["ev"] > 0 and l["is_open"]]
        r = ("EV bays with chargers are free at:\n" + "\n".join(f"• **{l['name']}**: {l['free_by_kind']['ev']} free" for l in have)
             if have else "No EV bays are free right now. Booking one ahead is the safest option.")
        r += "\nPick vehicle type 'EV' while booking and I'll suggest a charger bay first."
        link = {"label": "Find EV bays", "url": "/lots"}
    elif intent == "accessible":
        have = [l for l in lots if l["free_by_kind"]["accessible"] > 0 and l["is_open"]]
        r = ("Accessible bays sit closest to the entrance. Free now:\n" + "\n".join(f"• **{l['name']}**: {l['free_by_kind']['accessible']}" for l in have)
             if have else "No accessible bays are free right now.")
        r += "\nTick the accessibility permit box while booking to unlock them."
        link = {"label": "Find a lot", "url": "/lots"}
    elif intent == "my_booking":
        if not user:
            r = "Log in and I can show your bookings."
            link = {"label": "Log in", "url": "/login"}
        else:
            rows = db.execute(sv.BOOKING_SELECT + "WHERE b.user_id=? AND b.status IN ('active','reserved') ORDER BY b.start_at LIMIT 4", (user["id"],)).fetchall()
            if rows:
                r = "Your current bookings:\n" + "\n".join(
                    f"• **{b['code']}**: {b['lot_name']}, bay {b['slot_label']}, {b['status']} ({b['start_at'][5:16].replace('-', '/')} to {b['end_at'][11:16]})" for b in rows)
                link = {"label": "Open my ticket", "url": f"/ticket/{rows[0]['code']}"}
            else:
                r = "You have no active or upcoming bookings."
                link = {"label": "Book a bay", "url": "/lots"}
    elif intent == "cancel_policy":
        r = (f"You can cancel any upcoming booking from its ticket page. It's free until 30 minutes before the start time; after that the {money(sv.booking_fee(db))} booking fee is kept. "
             "Reservations are released automatically 30 minutes after the start if you haven't checked in.")
        link = {"label": "My bookings", "url": "/dashboard"}
    elif intent == "how_to_book":
        r = ("Booking takes four steps:\n1. Pick a lot\n2. Choose a start time and duration\n3. Tap a bay (the AI highlights the best one)\n4. Enter your vehicle number and confirm.\n"
             "You'll get a QR ticket to scan at the gate.")
        link = {"label": "Start booking", "url": "/lots"}
    elif intent == "payment":
        r = "You pay when you leave, by UPI, card or cash. The bill covers the time you actually parked (15-minute blocks, 30-minute minimum) plus the small booking fee."
    elif intent == "opening_hours":
        r = "Opening hours:\n" + "\n".join(
            f"• **{l['name']}**: " + ("24 hours" if (l["open_hour"], l["close_hour"]) == (0, 24) else f"{l['open_hour']:02d}:00 to {l['close_hour'] % 24:02d}:00") for l in lots)
    elif intent == "overstay":
        r = ("If you stay past your end time, the extra time is billed at 1.5x your locked hourly rate. "
             "You can extend from the ticket page (0.5 to 6 hours) as long as nobody has the bay right after you.")
        link = {"label": "My bookings", "url": "/dashboard"}
    elif intent == "about_ai":
        m = hub.info()
        r = (f"Four models run under the hood:\n"
             f"• **Occupancy forecast** (gradient boosting): off by about {m['occupancy']['mae_pct_points']} points on held-out data\n"
             f"• **Stay duration** (random forest): suggests how long you'll park\n"
             f"• **Anomaly detector** (isolation forest): flags suspicious sessions for admins\n"
             f"• **This assistant** (TF-IDF + logistic regression): {m['intent']['intents']} intents, English and Hinglish\n"
             f"Prices and the recommended bay are computed from these forecasts. They're trained on simulated data.")
        sugg = ["Find parking", "Why this price?"]
    elif intent == "contact_support":
        r = "For gate or ticket problems, ask the attendant at the entrance. You can also email support@neuroparking.app and quote your ticket code."
    else:
        r = ("Mujhe ye samajh nahi aaya. Aap parking, price, forecast ya booking ke baare mein pooch sakte hain." if hi
             else "I didn't catch that. I can help with finding parking, prices, busy-hour forecasts and your bookings.")
        sugg = ["Find parking", "Best time to arrive", "My bookings"]
        intent = "unknown"
    return {"reply": r, "intent": intent, "confidence": round(conf, 2), "suggestions": sugg[:3], "link": link}
