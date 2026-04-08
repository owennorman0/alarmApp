"""
Classifier — loads exported Colab models, supports all ensemble methods.

INPUT:  sys.argv[1] = CSV path (columns: timestamp, sensor_id, heart_rate, spo2)
OUTPUT: One JSON line to stdout.

Ensemble methods: catboost_soft, rf_soft, catboost_hard
"""

import sys, json, os
import numpy as np
import pandas as pd
import joblib
from collections import Counter

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(SCRIPT_DIR, "exported_models")

# ── CONFIG — change these ─────────────────────────────────────
METHOD = "catboost_soft"        # catboost_soft | rf_soft | catboost_hard
CATBOOST_SOFT_THRESHOLD = 0.5   # ← tune this
RF_SOFT_THRESHOLD = 0.5         # ← tune this
# ──────────────────────────────────────────────────────────────

# Load models once
_catboost_models = None
_rf_models = None

def get_catboost_models():
    global _catboost_models
    if _catboost_models is None:
        _catboost_models = joblib.load(os.path.join(MODEL_DIR, "catboost_models.pkl"))
    return _catboost_models

def get_rf_models():
    global _rf_models
    if _rf_models is None:
        _rf_models = joblib.load(os.path.join(MODEL_DIR, "rf_models.pkl"))
    return _rf_models


def compute_features(df):
    """Recreate the same features used in training."""
    df = df.copy()
    df['hr'] = pd.to_numeric(df['heart_rate'], errors='coerce')
    df['osat'] = pd.to_numeric(df['spo2'], errors='coerce')
    df = df.dropna(subset=['hr', 'osat'])

    if len(df) < 2:
        return None

    df['hrExpandAvg'] = df['hr'].expanding().mean()
    df['hrExpandStd'] = df['hr'].expanding().std()
    df['hrExpandResid'] = df['hr'] - df['hrExpandAvg']
    df['hrExpandZ'] = df['hrExpandResid'] / df['hrExpandStd']
    df['hrRollVar_500'] = df['hr'].rolling(window=min(500, len(df))).var()

    df = df.dropna()
    if len(df) == 0:
        return None

    return df[['osat', 'hrExpandZ', 'hrExpandResid', 'hrRollVar_500']]


def predict_catboost_soft(X, threshold=None):
    if threshold is None:
        threshold = CATBOOST_SOFT_THRESHOLD
    clfs = list(get_catboost_models().values())
    prob_sum = np.zeros((len(X), 2))
    for clf in clfs:
        prob_sum += clf.predict_proba(X)
    avg_prob = prob_sum[:, 1] / len(clfs)
    preds = (avg_prob > threshold).astype(int)
    return preds, avg_prob


def predict_rf_soft(X, threshold=None):
    if threshold is None:
        threshold = RF_SOFT_THRESHOLD
    clfs = list(get_rf_models().values())
    prob_sum = np.zeros((len(X), 2))
    for clf in clfs:
        prob_sum += clf.predict_proba(X)
    avg_prob = prob_sum[:, 1] / len(clfs)
    preds = (avg_prob > threshold).astype(int)
    return preds, avg_prob


def predict_catboost_hard(X):
    clfs = list(get_catboost_models().values())
    all_preds = np.array([clf.predict(X).flatten().astype(int) for clf in clfs])
    preds = np.array([
        Counter(all_preds[:, i]).most_common(1)[0][0]
        for i in range(len(X))
    ])
    vote_fracs = np.array([
        Counter(all_preds[:, i]).most_common(1)[0][1] / len(clfs)
        for i in range(len(X))
    ])
    return preds, vote_fracs


def classify_features(osat, hrExpandZ, hrExpandResid, hrRollVar_500,
                      method=None, threshold=None):
    """Classify from raw feature values. Used by the test endpoint."""
    if method is None:
        method = METHOD

    X = pd.DataFrame([{
        'osat': osat,
        'hrExpandZ': hrExpandZ,
        'hrExpandResid': hrExpandResid,
        'hrRollVar_500': hrRollVar_500,
    }])

    if method == "catboost_soft":
        preds, probs = predict_catboost_soft(X, threshold)
    elif method == "rf_soft":
        preds, probs = predict_rf_soft(X, threshold)
    elif method == "catboost_hard":
        preds, probs = predict_catboost_hard(X)
    else:
        return {"label": "error", "confidence": 0.0, "error": f"unknown method: {method}"}

    label = "wake" if preds[0] == 1 else "normal"
    return {"label": label, "confidence": round(float(probs[0]), 4), "method": method}


def classify(csv_path):
    """Classify from CSV file. Called by app.py subprocess."""
    df = pd.read_csv(csv_path)
    features = compute_features(df)
    if features is None:
        return {"label": "normal", "confidence": 0.0}

    X = features.iloc[[-1]]

    if METHOD == "catboost_soft":
        preds, probs = predict_catboost_soft(X)
    elif METHOD == "rf_soft":
        preds, probs = predict_rf_soft(X)
    elif METHOD == "catboost_hard":
        preds, probs = predict_catboost_hard(X)
    else:
        return {"label": "error", "confidence": 0.0}

    label = "wake" if preds[0] == 1 else "normal"
    return {"label": label, "confidence": round(float(probs[0]), 4), "method": METHOD}


if __name__ == "__main__":
    csv_path = sys.argv[1] if len(sys.argv) > 1 else "data/sensor_data.csv"
    print(json.dumps(classify(csv_path)))
