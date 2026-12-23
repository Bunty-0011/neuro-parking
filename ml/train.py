"""
Train every model used by Neuro Parking and save them in ml/models/.

    python -m ml.train

Models
------
1. occupancy  - GradientBoostingRegressor: lot occupancy from time, lot kind, weather, events
2. duration   - RandomForestRegressor: how long a vehicle will stay
3. anomaly    - IsolationForest: flags suspicious parking sessions
4. intent     - TF-IDF (char n-grams) + LogisticRegression: chatbot intent classifier
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import GradientBoostingRegressor, IsolationForest, RandomForestRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import mean_absolute_error, precision_score, r2_score, recall_score
from sklearn.model_selection import StratifiedKFold, cross_val_score, train_test_split
from sklearn.pipeline import FeatureUnion, Pipeline

from . import data
from .intents import INTENTS

MODEL_DIR = Path(__file__).resolve().parent / "models"


def _log(verbose, msg):
    if verbose:
        print(msg, flush=True)


def train_occupancy(seed, verbose):
    X, y = data.generate_occupancy(seed=seed)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=seed)
    model = GradientBoostingRegressor(
        n_estimators=220, max_depth=4, learning_rate=0.08, subsample=0.85, random_state=seed
    )
    model.fit(Xtr, ytr)
    pred = np.clip(model.predict(Xte), 0, 1)
    baseline = np.full_like(yte, ytr.mean())
    metrics = {
        "samples": int(len(y)),
        "mae_pct_points": round(float(mean_absolute_error(yte, pred) * 100), 2),
        "baseline_mae_pct_points": round(float(mean_absolute_error(yte, baseline) * 100), 2),
        "r2": round(float(r2_score(yte, pred)), 4),
    }
    _log(verbose, f"  occupancy  MAE {metrics['mae_pct_points']} pts (baseline {metrics['baseline_mae_pct_points']}), R2 {metrics['r2']}")
    return model, metrics


def train_duration(seed, verbose):
    X, y = data.generate_durations(seed=seed + 1)
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=seed)
    model = RandomForestRegressor(
        n_estimators=140, max_depth=12, min_samples_leaf=5, random_state=seed, n_jobs=1
    )
    model.fit(Xtr, ytr)
    pred = model.predict(Xte)
    metrics = {
        "samples": int(len(y)),
        "mae_minutes": round(float(mean_absolute_error(yte, pred)), 1),
        "baseline_mae_minutes": round(float(mean_absolute_error(yte, np.full_like(yte, ytr.mean()))), 1),
        "r2": round(float(r2_score(yte, pred)), 4),
    }
    _log(verbose, f"  duration   MAE {metrics['mae_minutes']} min (baseline {metrics['baseline_mae_minutes']}), R2 {metrics['r2']}")
    return model, metrics


def train_anomaly(dur_model, seed, verbose):
    Xtr, _ = data.generate_sessions(dur_model, seed=seed + 2, n=6000)
    model = IsolationForest(n_estimators=200, contamination=0.025, random_state=seed, n_jobs=1)
    model.fit(Xtr)  # unsupervised: labels are NOT used for fitting
    Xte, yte = data.generate_sessions(dur_model, seed=seed + 3, n=3000)
    flagged = (model.predict(Xte) == -1).astype(int)
    metrics = {
        "samples": int(len(Xtr)),
        "precision": round(float(precision_score(yte, flagged, zero_division=0)), 3),
        "recall": round(float(recall_score(yte, flagged, zero_division=0)), 3),
        "injected_anomaly_rate": round(float(yte.mean()), 3),
    }
    _log(verbose, f"  anomaly    precision {metrics['precision']}, recall {metrics['recall']} (unsupervised)")
    return model, metrics


def train_intent(seed, verbose):
    texts, labels = [], []
    for intent, phrases in INTENTS.items():
        for p in phrases:
            texts.append(p)
            labels.append(intent)
    features = FeatureUnion([
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), lowercase=True, sublinear_tf=True)),
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), lowercase=True, sublinear_tf=True)),
    ])
    pipe = Pipeline([("features", features), ("clf", LogisticRegression(C=30, max_iter=3000))])
    cv = StratifiedKFold(n_splits=4, shuffle=True, random_state=seed)
    acc = cross_val_score(pipe, texts, labels, cv=cv, scoring="accuracy")
    pipe.fit(texts, labels)
    metrics = {
        "samples": len(texts),
        "intents": len(INTENTS),
        "cv_accuracy": round(float(acc.mean()), 3),
    }
    _log(verbose, f"  intent     {metrics['intents']} intents, {metrics['samples']} phrases, 4-fold CV accuracy {metrics['cv_accuracy']}")
    return pipe, metrics


def train_all(seed: int = 42, verbose: bool = True) -> dict:
    t0 = time.time()
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    _log(verbose, "Training Neuro Parking models ...")
    occ, m_occ = train_occupancy(seed, verbose)
    dur, m_dur = train_duration(seed, verbose)
    ano, m_ano = train_anomaly(dur, seed, verbose)
    intent, m_int = train_intent(seed, verbose)

    joblib.dump(occ, MODEL_DIR / "occupancy.joblib", compress=3)
    joblib.dump(dur, MODEL_DIR / "duration.joblib", compress=3)
    joblib.dump(ano, MODEL_DIR / "anomaly.joblib", compress=3)
    joblib.dump(intent, MODEL_DIR / "intent.joblib", compress=3)

    meta = {
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seconds": round(time.time() - t0, 1),
        "sklearn": sklearn.__version__,
        "numpy": np.__version__,
        "data": "synthetic (simulated demand curves with noise, weather and events)",
        "occupancy": {**m_occ, "algorithm": "GradientBoostingRegressor"},
        "duration": {**m_dur, "algorithm": "RandomForestRegressor"},
        "anomaly": {**m_ano, "algorithm": "IsolationForest"},
        "intent": {**m_int, "algorithm": "TF-IDF + LogisticRegression"},
    }
    (MODEL_DIR / "metrics.json").write_text(json.dumps(meta, indent=2))
    _log(verbose, f"Done in {meta['seconds']}s -> {MODEL_DIR}")
    return meta


if __name__ == "__main__":
    train_all()
