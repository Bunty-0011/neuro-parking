"""
Inference layer. The rest of the app talks only to `hub` (a ModelHub singleton).
If model files are missing, or were pickled with a different scikit-learn
version, the hub silently retrains them on first use.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta
from pathlib import Path

import joblib
import numpy as np
import sklearn

from . import data
from .train import MODEL_DIR, train_all


class ModelHub:
    def __init__(self):
        self._lock = threading.RLock()
        self._m = None
        self.meta = {}

    # ------------------------------------------------------------ loading
    def _load(self):
        meta_path = MODEL_DIR / "metrics.json"
        try:
            meta = json.loads(meta_path.read_text())
            if meta.get("sklearn") != sklearn.__version__:
                raise RuntimeError("scikit-learn version changed")
            self._m = {
                "occupancy": joblib.load(MODEL_DIR / "occupancy.joblib"),
                "duration": joblib.load(MODEL_DIR / "duration.joblib"),
                "anomaly": joblib.load(MODEL_DIR / "anomaly.joblib"),
                "intent": joblib.load(MODEL_DIR / "intent.joblib"),
            }
            self.meta = meta
        except Exception:
            self.meta = train_all(verbose=False)
            self._m = {
                "occupancy": joblib.load(MODEL_DIR / "occupancy.joblib"),
                "duration": joblib.load(MODEL_DIR / "duration.joblib"),
                "anomaly": joblib.load(MODEL_DIR / "anomaly.joblib"),
                "intent": joblib.load(MODEL_DIR / "intent.joblib"),
            }

    @property
    def models(self):
        if self._m is None:
            with self._lock:
                if self._m is None:
                    self._load()
        return self._m

    def retrain(self, seed=None):
        with self._lock:
            seed = int(seed) if seed is not None else int(datetime.now().timestamp()) % 10000
            self.meta = train_all(seed=seed, verbose=False)
            self._m = None
            self._load()
        return self.meta

    def info(self):
        _ = self.models
        return self.meta

    # --------------------------------------------------------- occupancy
    def forecast_many(self, kind: str, times, rain: int = 0, event: int = 0):
        """Predicted occupied fraction (0..1) for each datetime, linearly
        interpolated between whole hours."""
        times = list(times)
        if not times:
            return []
        t0 = [t.replace(minute=0, second=0, microsecond=0) for t in times]
        t1 = [t + timedelta(hours=1) for t in t0]
        frac = np.array([(t - a).total_seconds() / 3600.0 for t, a in zip(times, t0)])
        X0 = data.encode_occ(kind, [t.hour for t in t0], [t.weekday() for t in t0], rain, event)
        X1 = data.encode_occ(kind, [t.hour for t in t1], [t.weekday() for t in t1], rain, event)
        m = self.models["occupancy"]
        p0, p1 = m.predict(X0), m.predict(X1)
        out = np.clip(p0 * (1 - frac) + p1 * frac, 0.02, 0.99)
        return [float(v) for v in out]

    def forecast_at(self, kind: str, when: datetime, rain: int = 0, event: int = 0) -> float:
        return self.forecast_many(kind, [when], rain, event)[0]

    def forecast_window_avg(self, kind, start, end, rain=0, event=0) -> float:
        n = max(2, int((end - start).total_seconds() // 1800) + 1)
        step = (end - start) / (n - 1) if n > 1 else timedelta(0)
        pts = self.forecast_many(kind, [start + step * i for i in range(n)], rain, event)
        return float(np.mean(pts))

    # ---------------------------------------------------------- duration
    def predict_duration(self, kind: str, when: datetime, vehicle: str = "car") -> float:
        vehicle = vehicle if vehicle in data.VEHICLE_TYPES else "car"
        X = data.encode_dur(kind, when.hour, int(when.weekday() >= 5), vehicle)
        return float(self.models["duration"].predict(X)[0])

    # ----------------------------------------------------------- anomaly
    def score_sessions(self, rows):
        """rows: dicts with kind, vehicle, start (datetime), duration_min, fee, overstay_min.
        Returns list of dicts: flagged, score (higher = more unusual), reason, expected_min."""
        if not rows:
            return []
        Xd = np.vstack([
            data.encode_dur(r["kind"], r["start"].hour, int(r["start"].weekday() >= 5),
                            r.get("vehicle") if r.get("vehicle") in data.VEHICLE_TYPES else "car")
            for r in rows
        ])
        expected = self.models["duration"].predict(Xd)          # one batch call
        X = data.anomaly_features(
            [r["duration_min"] for r in rows], [r["fee"] for r in rows],
            [r["overstay_min"] for r in rows], [r["start"].hour for r in rows], expected,
        )
        iso = self.models["anomaly"]
        raw = iso.decision_function(X)       # negative = anomalous
        flag = iso.predict(X) == -1
        out = []
        for r, e, s, f, x in zip(rows, expected, raw, flag, X):
            dur_h, fee_ph, over_h = x[0], x[1], x[2]
            reason = "Unusual combination of duration and fee"
            if over_h >= 3:
                reason = f"Stayed {over_h:.0f} h past the booked end time"
            elif dur_h >= 8 and fee_ph < 3:
                reason = f"Parked {dur_h:.0f} h but paid almost nothing"
            elif dur_h < 0.25 and r["fee"] > 60:
                reason = f"In and out within minutes but charged {r['fee']:.0f}"
            elif x[5] >= 8:
                reason = f"Stay was {x[5]:.0f} h longer than the model expects"
            out.append({
                "flagged": bool(f), "score": round(float(-s), 4),
                "reason": reason, "expected_min": round(e),
            })
        return out

    # ------------------------------------------------------------ intent
    def classify(self, text: str):
        pipe = self.models["intent"]
        proba = pipe.predict_proba([text.lower()])[0]
        i = int(np.argmax(proba))
        return pipe.classes_[i], float(proba[i])


hub = ModelHub()
