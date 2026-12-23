"""
Synthetic data generators used to train the Neuro Parking models.

No public dataset ships with this project, so the generators encode realistic
demand patterns (office rush hours, mall evenings, airport all-day load, ...)
plus weather / event effects and noise. To use real sensor data later, replace
`generate_occupancy()` with a loader that returns the same (X, y) arrays.
"""
from __future__ import annotations

import numpy as np

LOT_KINDS = ["mall", "office", "station", "airport", "campus"]
VEHICLE_TYPES = ["car", "suv", "bike", "ev"]

OCC_FEATURES = (
    [f"kind_{k}" for k in LOT_KINDS]
    + ["hour_sin", "hour_cos", "dow_sin", "dow_cos", "is_weekend", "rain", "event"]
)
DUR_FEATURES = (
    [f"kind_{k}" for k in LOT_KINDS]
    + ["hour_sin", "hour_cos", "is_weekend"]
    + [f"veh_{v}" for v in VEHICLE_TYPES]
)


def _g(h, mu, sd):
    """Gaussian bump on a 24h circle."""
    d = np.minimum(np.abs(h - mu), 24 - np.abs(h - mu))
    return np.exp(-0.5 * (d / sd) ** 2)


def base_occupancy(kind: str, hour, dow):
    """Noise-free demand curve in [0, 1] for a lot kind."""
    hour = np.asarray(hour, dtype=float)
    dow = np.asarray(dow, dtype=float)
    wk = (dow < 5).astype(float)
    we = 1.0 - wk
    if kind == "mall":
        v = 0.10 + (0.50 * _g(hour, 15, 3.2) + 0.55 * _g(hour, 19.5, 2.3)) * (0.78 * wk + 1.0 * we) + 0.12 * we * _g(hour, 13, 5)
    elif kind == "office":
        v = 0.06 + 0.88 * _g(hour, 12.5, 3.6) * wk + 0.12 * _g(hour, 12, 3) * we
    elif kind == "station":
        v = 0.22 + (0.42 * _g(hour, 8.5, 1.6) + 0.46 * _g(hour, 18.5, 1.9)) * wk + (0.26 * _g(hour, 11, 3.5) + 0.2 * _g(hour, 17, 3)) * we
    elif kind == "airport":
        v = 0.45 + 0.22 * _g(hour, 5, 2.2) + 0.2 * _g(hour, 14, 4) + 0.18 * _g(hour, 22, 2.5) + 0.06 * we
    elif kind == "campus":
        v = 0.05 + 0.85 * _g(hour, 11.5, 3.2) * wk + 0.10 * _g(hour, 12, 3.5) * we
    else:
        v = 0.4 + 0.0 * hour
    return np.clip(v, 0.03, 0.97)


def encode_occ(kind: str, hour, dow, rain=0, event=0):
    """Feature matrix for occupancy model. hour/dow may be scalars or arrays."""
    hour = np.atleast_1d(np.asarray(hour, dtype=float))
    n = hour.shape[0]
    dow = np.broadcast_to(np.atleast_1d(np.asarray(dow, dtype=float)), (n,))
    rain = np.broadcast_to(np.atleast_1d(np.asarray(rain, dtype=float)), (n,))
    event = np.broadcast_to(np.atleast_1d(np.asarray(event, dtype=float)), (n,))
    kinds = np.zeros((n, len(LOT_KINDS)))
    kinds[:, LOT_KINDS.index(kind)] = 1.0
    cols = [
        np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24),
        np.sin(2 * np.pi * dow / 7), np.cos(2 * np.pi * dow / 7),
        (dow >= 5).astype(float), rain, event,
    ]
    return np.hstack([kinds, np.column_stack(cols)])


def generate_occupancy(seed: int = 42, samples_per_cell: int = 4):
    """Return X, y for the occupancy forecaster (y = occupied fraction)."""
    rng = np.random.default_rng(seed)
    X_parts, y_parts = [], []
    for kind in LOT_KINDS:
        for _ in range(samples_per_cell):
            hours = np.tile(np.arange(24), 7)
            dows = np.repeat(np.arange(7), 24)
            for rain in (0, 1):
                for event in (0, 1):
                    # randomise which cells get rain/event so the model learns the effect
                    r = np.full(hours.shape, rain)
                    e = np.full(hours.shape, event)
                    base = base_occupancy(kind, hours, dows)
                    rain_eff = 0.07 if kind in ("mall", "station") else 0.04
                    ev_eff = {"mall": 0.20, "station": 0.12, "airport": 0.06, "office": 0.05, "campus": 0.15}[kind]
                    y = base + rain * rain_eff * (0.4 + base) + event * ev_eff * (0.5 + base)
                    y = y + rng.normal(0, 0.035, size=y.shape)
                    X_parts.append(encode_occ(kind, hours, dows, r, e))
                    y_parts.append(np.clip(y, 0.02, 0.99))
    return np.vstack(X_parts), np.concatenate(y_parts)


# ---------------------------------------------------------------- durations
_MEAN_MIN = {"mall": 130, "office": 470, "station": 95, "airport": 360, "campus": 380}


def encode_dur(kind: str, hour, dow_weekend, vehicle: str):
    hour = np.atleast_1d(np.asarray(hour, dtype=float))
    n = hour.shape[0]
    wk = np.broadcast_to(np.atleast_1d(np.asarray(dow_weekend, dtype=float)), (n,))
    kinds = np.zeros((n, len(LOT_KINDS)))
    kinds[:, LOT_KINDS.index(kind)] = 1.0
    veh = np.zeros((n, len(VEHICLE_TYPES)))
    veh[:, VEHICLE_TYPES.index(vehicle)] = 1.0
    cols = np.column_stack([np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24), wk])
    return np.hstack([kinds, cols, veh])


def true_duration_minutes(kind, hour, weekend, vehicle, rng):
    m = _MEAN_MIN[kind]
    if kind == "office":
        # arrive early -> stay long; arrive after noon -> short
        m *= 1.12 - 0.045 * max(0, hour - 8)
        m *= 0.55 if weekend else 1.0
    elif kind == "mall":
        m *= 1.25 if weekend else 1.0
        m *= 0.8 if hour >= 20 else 1.0
    elif kind == "station":
        m *= 1.3 if 5 <= hour <= 9 else 0.9
    elif kind == "airport":
        m *= 1.15 if hour < 6 else 1.0
    elif kind == "campus":
        m *= 0.6 if weekend else 1.0
    if vehicle == "bike":
        m *= 0.85
    elif vehicle == "suv":
        m *= 1.05
    m = max(20.0, m)
    return float(np.clip(rng.lognormal(np.log(m), 0.28), 15, 1000))


def generate_durations(seed: int = 7, n: int = 9000):
    rng = np.random.default_rng(seed)
    X, y = [], []
    for _ in range(n):
        kind = LOT_KINDS[rng.integers(len(LOT_KINDS))]
        hour = int(rng.integers(0, 24))
        weekend = int(rng.integers(0, 7) >= 5)
        veh = VEHICLE_TYPES[rng.choice(len(VEHICLE_TYPES), p=[0.5, 0.2, 0.2, 0.1])]
        X.append(encode_dur(kind, hour, weekend, veh)[0])
        y.append(true_duration_minutes(kind, hour, weekend, veh, rng))
    return np.array(X), np.array(y)


# ---------------------------------------------------------------- anomalies
ANOM_FEATURES = ["duration_h", "fee_per_h", "overstay_h", "hour_sin", "hour_cos", "residual_h"]


def anomaly_features(duration_min, fee, overstay_min, start_hour, predicted_min):
    duration_h = np.asarray(duration_min, dtype=float) / 60.0
    fee = np.asarray(fee, dtype=float)
    fee_per_h = fee / np.maximum(duration_h, 0.25)
    overstay_h = np.asarray(overstay_min, dtype=float) / 60.0
    sh = np.asarray(start_hour, dtype=float)
    residual_h = (np.asarray(duration_min, dtype=float) - np.asarray(predicted_min, dtype=float)) / 60.0
    return np.column_stack([
        duration_h, fee_per_h, overstay_h,
        np.sin(2 * np.pi * sh / 24), np.cos(2 * np.pi * sh / 24), residual_h,
    ])


def generate_sessions(dur_model, seed: int = 11, n: int = 6000, anomaly_rate: float = 0.025):
    """Normal sessions plus injected anomalies (overstays, zero-fee, ultra-short)."""
    rng = np.random.default_rng(seed)
    rows, Xd = [], []
    for _ in range(n):
        kind = LOT_KINDS[rng.integers(len(LOT_KINDS))]
        hour = int(rng.integers(0, 24))
        weekend = int(rng.integers(0, 7) >= 5)
        veh = VEHICLE_TYPES[rng.choice(len(VEHICLE_TYPES), p=[0.5, 0.2, 0.2, 0.1])]
        dur = true_duration_minutes(kind, hour, weekend, veh, rng)
        rate = float(rng.choice([20, 30, 40, 60, 80])) * float(rng.choice([0.95, 1.0, 1.25, 1.6]))
        over = 0.0
        fee = rate * dur / 60 + 10
        is_anom = 0
        if rng.random() < anomaly_rate:
            is_anom = 1
            t = rng.integers(0, 3)
            if t == 0:      # long overstay
                dur = dur + rng.uniform(600, 1500)
                over = rng.uniform(300, 1200)
                fee = rate * dur / 60 + 10 + 0.5 * rate * over / 60
            elif t == 1:    # long stay, nothing paid
                dur = dur + rng.uniform(300, 900)
                fee = 10.0
            else:           # in/out in minutes yet charged like a long stay
                dur = rng.uniform(2, 9)
                fee = rate * rng.uniform(4, 10) + 10
        Xd.append(encode_dur(kind, hour, weekend, veh)[0])
        rows.append((dur, fee, over, hour, is_anom))
    pred = dur_model.predict(np.array(Xd))          # one batch call (fast)
    dur, fee, over, hour, lab = (np.array(c) for c in zip(*rows))
    return anomaly_features(dur, fee, over, hour, pred), lab.astype(int)
