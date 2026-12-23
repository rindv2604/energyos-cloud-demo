"""Rebuild lamp profile from the EnergyOS AI v2 measurement splits."""
from pathlib import Path
from datetime import datetime, timezone
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import OneClassSVM

ROOT = Path(__file__).resolve().parent
FEATURES = ["power_w", "current_a", "pf", "power_delta_w"]
THRESHOLD = -0.5


def load(name):
    df = pd.read_csv(ROOT / name)
    df["power_delta_w"] = df.groupby("boot_session").power_w.diff().fillna(0)
    return df


def train():
    nov = load("den18w_2026-11-27.csv")
    dec = load("thang12_den18w_va_tai2w4.csv")
    five = load("thang12_den5w.csv")
    # November includes inverted relay reporting, so select by measured load.
    x = nov.loc[(nov.power_w > 16.5) & (nov.power_delta_w.abs() < 3), FEATURES].to_numpy(float)
    scaler = StandardScaler().fit(x)
    scaler.scale_ = np.maximum(scaler.scale_, [1., .01, .04, 5.])
    model = make_pipeline(scaler, OneClassSVM(gamma=.12, nu=.03).fit(scaler.transform(x)))
    lamp = dec[(dec.relay_on == 1) & (dec.sequence_no >= 235)]
    stable = lamp[(lamp.power_w > 17) & (lamp.power_delta_w.abs() < 3) & (lamp.pf > .6)]
    groups = dict(stable=stable, all_lamp=lamp, other_low=dec[(dec.relay_on == 1) & (dec.sequence_no < 235)],
                  other_five=five[five.relay_on == 1])
    results = {}
    for label, group in groups.items():
        scores = model.decision_function(group[FEATURES].to_numpy(float))
        results[label] = dict(samples=len(group), below_threshold=int((scores < THRESHOLD).sum()))
    print(results)
    meta = dict(model_name="One-Class SVM", model_version="lamp18-ocsvm-v2",
                created_at=datetime.now(timezone.utc).isoformat(), features=FEATURES,
                train_samples=len(x), holdout_samples=len(stable), score_threshold=THRESHOLD,
                dataset_source="PZEM 18 W / EnergyOS AI v2", results=results)
    joblib.dump(dict(pipeline=model, features=FEATURES), ROOT / "model.joblib")
    (ROOT / "model.metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf8")


if __name__ == "__main__":
    train()
