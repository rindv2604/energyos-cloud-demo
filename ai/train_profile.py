from __future__ import annotations

"""Train one Isolation Forest for one appliance profile.

The input must contain normal PZEM samples for one physical device.  Public
REFIT/UK-DALE data can be converted to the same columns first, then a short
calibration export from the real device should be appended before deployment.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from backend.app.ai import FEATURES


def prepare(frame: pd.DataFrame, relay_on_only: bool = True) -> pd.DataFrame:
    frame = frame.copy()
    if relay_on_only and "relay_on" in frame.columns:
        frame = frame[frame["relay_on"].astype(bool)]
    for column in FEATURES:
        if column not in frame.columns:
            if column == "power_delta_w" and "power_w" in frame.columns:
                frame[column] = frame["power_w"].diff().fillna(0.0)
            else:
                raise ValueError(f"CSV thiếu cột {column}")
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURES)
    return frame


def train_profile(input_path: Path, output_path: Path, profile_id: str, dataset: str, min_rows: int = 60, contamination: float = 0.01) -> dict:
    frame = prepare(pd.read_csv(input_path))
    if len(frame) < min_rows:
        raise ValueError(f"Chỉ có {len(frame)} mẫu hợp lệ; cần ít nhất {min_rows} mẫu bình thường")
    split = max(1, int(len(frame) * 0.8))
    train = frame.iloc[:split]
    pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("model", IsolationForest(n_estimators=200, contamination=contamination, random_state=42)),
    ])
    pipeline.fit(train[FEATURES].to_numpy())
    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"format": "energyos.device_profile.v1", "features": FEATURES, "pipeline": pipeline}, output_path)
    scores = pipeline.decision_function(frame[FEATURES].to_numpy())
    metadata = {
        "format": "energyos.device_profile.v1",
        "profile_id": profile_id,
        "model_name": f"Isolation Forest · {profile_id}",
        "model_version": f"{profile_id}-profile-v1",
        "model_path": str(output_path.resolve()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": dataset,
        "dataset_source": str(input_path.resolve()),
        "features": FEATURES,
        "normal_rows": int(len(frame)),
        "train_rows": int(len(train)),
        "test_rows": int(len(frame) - len(train)),
        "score_min": float(scores.min()),
        "score_max": float(scores.max()),
        "score_mean": float(scores.mean()),
        "hyperparameters": {"n_estimators": 200, "contamination": contamination, "random_state": 42},
        "warning": "Model chỉ phù hợp với profile này; cần kiểm thử thêm bằng dữ liệu PZEM của thiết bị thật.",
    }
    output_path.with_suffix(output_path.suffix + ".metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return metadata


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Huấn luyện Isolation Forest theo loại thiết bị")
    parser.add_argument("--csv", required=True, type=Path, help="CSV mẫu bình thường của một thiết bị")
    parser.add_argument("--profile", required=True, help="light, fan, fridge, tv hoặc washing_machine")
    parser.add_argument("--dataset", default="REFIT + hiệu chỉnh PZEM thực tế")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--min-rows", type=int, default=60)
    parser.add_argument("--contamination", type=float, default=0.01)
    args = parser.parse_args()
    output = args.out or Path("ai/legacy_models/device_profiles") / f"{args.profile}.joblib"
    metadata = train_profile(args.csv, output, args.profile, args.dataset, args.min_rows, args.contamination)
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

