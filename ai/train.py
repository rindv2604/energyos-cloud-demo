from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from .preprocess import (
    MODEL_FEATURES,
    UCI_ARCHIVE_URL,
    UCI_DOI,
    UCI_SOURCE_URL,
    feature_matrix,
    preprocess_uci,
    read_processed,
    split_by_time,
    stats_dict,
    write_json,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RAW = ROOT / "ai" / "datasets" / "public" / "uci_235" / "household_power_consumption.txt"
DEFAULT_PROCESSED = ROOT / "ai" / "datasets" / "processed" / "uci_235_features.csv.gz"
DEFAULT_MODEL = ROOT / "ai" / "models" / "isolation_forest_uci235.joblib"
DEFAULT_METADATA = ROOT / "ai" / "models" / "isolation_forest_uci235.metadata.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def train(
    raw_path: Path = DEFAULT_RAW,
    processed_path: Path = DEFAULT_PROCESSED,
    model_path: Path = DEFAULT_MODEL,
    metadata_path: Path = DEFAULT_METADATA,
    test_fraction: float = 0.2,
    contamination: float = 0.01,
    estimators: int = 200,
) -> dict:
    if not raw_path.exists():
        raise FileNotFoundError(f"Không tìm thấy dataset UCI: {raw_path}")
    if not processed_path.exists():
        preprocessing = preprocess_uci(raw_path, processed_path)
    else:
        from .preprocess import PreprocessStats

        preprocessing = PreprocessStats(source=str(raw_path), output=str(processed_path), processed_rows=len(read_processed(processed_path)))
    frame = read_processed(processed_path)
    train_frame, test_frame, test_start = split_by_time(frame, test_fraction)
    pipeline = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            (
                "isolation_forest",
                IsolationForest(
                    n_estimators=estimators,
                    contamination=contamination,
                    random_state=42,
                    n_jobs=-1,
                ),
            ),
        ]
    )
    pipeline.fit(feature_matrix(train_frame))
    bundle = {
        "format": "energyos.isolation_forest.v1",
        "pipeline": pipeline,
        "features": MODEL_FEATURES,
        "model_name": "Isolation Forest UCI-235 experiment",
        "model_version": "uci235-v1",
        "dataset": "UCI Individual Household Electric Power Consumption",
        "dataset_source": UCI_SOURCE_URL,
        "dataset_license": "CC BY 4.0",
        "doi": UCI_DOI,
        "deployed_to_pzem": False,
        "pf_note": "PF được suy ra từ active/reactive power của UCI; UCI không đo PF trực tiếp.",
        "train_cutoff": test_start,
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, model_path)
    metadata = {
        "format": bundle["format"],
        "model_name": bundle["model_name"],
        "model_version": bundle["model_version"],
        "model_path": str(model_path),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "dataset": bundle["dataset"],
        "dataset_source": UCI_SOURCE_URL,
        "download_url": UCI_ARCHIVE_URL,
        "license": "CC BY 4.0",
        "doi": UCI_DOI,
        "raw_sha256": sha256(raw_path),
        "features": MODEL_FEATURES,
        "feature_units": {"power_w": "W", "current_a": "A", "pf": "unitless", "power_delta_w": "W"},
        "pf_note": bundle["pf_note"],
        "preprocessing": stats_dict(preprocessing),
        "split": {
            "method": "chronological",
            "test_fraction": test_fraction,
            "train_rows": len(train_frame),
            "test_rows": len(test_frame),
            "test_start": test_start,
        },
        "hyperparameters": {"n_estimators": estimators, "contamination": contamination, "random_state": 42},
        "deployed_to_pzem": False,
        "warning": "Model nghiên cứu trên tổng điện hộ gia đình UCI; không dùng mặc định để cảnh báo tải quạt PZEM.",
    }
    write_json(metadata_path, metadata)
    return metadata


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Preprocess và train Isolation Forest trên UCI-235 theo thời gian")
    parser.add_argument("--raw", default=str(DEFAULT_RAW))
    parser.add_argument("--processed", default=str(DEFAULT_PROCESSED))
    parser.add_argument("--out", default=str(DEFAULT_MODEL))
    parser.add_argument("--metadata", default=str(DEFAULT_METADATA))
    parser.add_argument("--test-fraction", type=float, default=0.2)
    parser.add_argument("--contamination", type=float, default=0.01)
    parser.add_argument("--estimators", type=int, default=200)
    args = parser.parse_args()
    metadata = train(Path(args.raw), Path(args.processed), Path(args.out), Path(args.metadata), args.test_fraction, args.contamination, args.estimators)
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

