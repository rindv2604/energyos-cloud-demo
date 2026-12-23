from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np

from .preprocess import feature_matrix, read_processed, split_by_time, write_json


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROCESSED = ROOT / "ai" / "datasets" / "processed" / "uci_235_features.csv.gz"
DEFAULT_MODEL = ROOT / "ai" / "models" / "isolation_forest_uci235.joblib"
DEFAULT_REPORT = ROOT / "ai" / "models" / "isolation_forest_uci235.evaluation.json"


def evaluate(processed_path: Path = DEFAULT_PROCESSED, model_path: Path = DEFAULT_MODEL, report_path: Path = DEFAULT_REPORT, test_fraction: float = 0.2) -> dict:
    bundle = joblib.load(model_path)
    frame = read_processed(processed_path)
    _train, test, test_start = split_by_time(frame, test_fraction)
    pipeline = bundle["pipeline"]
    scores = np.asarray(pipeline.decision_function(feature_matrix(test)), dtype=float)
    predictions = np.asarray(pipeline.predict(feature_matrix(test)), dtype=int)
    quantiles = {str(q): float(np.quantile(scores, q)) for q in (0.01, 0.05, 0.5, 0.95, 0.99)}
    result = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "model_name": bundle.get("model_name"),
        "model_version": bundle.get("model_version"),
        "dataset": bundle.get("dataset"),
        "split": {"method": "chronological", "test_fraction": test_fraction, "test_rows": len(test), "test_start": test_start},
        "predictions": {"normal": int((predictions == 1).sum()), "anomaly": int((predictions == -1).sum()), "anomaly_rate": float((predictions == -1).mean())},
        "score": {"min": float(scores.min()), "max": float(scores.max()), "mean": float(scores.mean()), "quantiles": quantiles},
        "labels_available": False,
        "accuracy": None,
        "note": "UCI không có nhãn bất thường; đây là đánh giá mô tả trên tập test theo thời gian, không phải accuracy/recall.",
    }
    write_json(report_path, result)
    return result


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Evaluate Isolation Forest trên phần test theo thời gian")
    parser.add_argument("--processed", default=str(DEFAULT_PROCESSED))
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--test-fraction", type=float, default=0.2)
    args = parser.parse_args()
    print(json.dumps(evaluate(Path(args.processed), Path(args.model), Path(args.report), args.test_fraction), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
