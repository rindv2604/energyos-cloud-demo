from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

from .preprocess import MODEL_FEATURES, feature_matrix


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = ROOT / "ai" / "models" / "isolation_forest_uci235.joblib"


def load_model(path: str | Path) -> dict[str, Any]:
    bundle = joblib.load(path)
    if not isinstance(bundle, dict) or "pipeline" not in bundle:
        raise ValueError("Model không đúng định dạng EnergyOS AI bundle")
    return bundle


def normalize_record(record: dict[str, Any]) -> dict[str, Any]:
    result = dict(record)
    if result.get("power_w") is None and result.get("power_kw") is not None:
        result["power_w"] = float(result["power_kw"]) * 1000.0
    aliases = {"voltage": "voltage_v", "current": "current_a", "power": "power_w"}
    for source, target in aliases.items():
        if result.get(target) is None and result.get(source) is not None:
            result[target] = result[source]
    missing = [feature for feature in MODEL_FEATURES if result.get(feature) is None]
    if missing:
        raise ValueError(f"Mẫu thiếu hoặc chưa chuẩn hóa: {missing}")
    for feature in MODEL_FEATURES:
        result[feature] = float(result[feature])
    return result


def predict_record(record: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_record(record)
    frame = pd.DataFrame([normalized])
    values = feature_matrix(frame)
    pipeline = bundle["pipeline"]
    prediction = int(pipeline.predict(values)[0])
    score = float(pipeline.decision_function(values)[0])
    return {
        "prediction": prediction,
        "status": "Anomaly" if prediction == -1 else "Normal",
        "anomaly_score": score,
        "model_name": bundle.get("model_name"),
        "model_version": bundle.get("model_version"),
        "features": bundle.get("features", MODEL_FEATURES),
        "deployed_to_pzem": bool(bundle.get("deployed_to_pzem", False)),
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Predict Normal/Anomaly từ model UCI experiment")
    parser.add_argument("--model", default=str(DEFAULT_MODEL))
    parser.add_argument("--json", help="Một object JSON có power_w/current_a/pf/power_delta_w")
    parser.add_argument("--csv", help="CSV đã preprocess, dự đoán toàn bộ dòng")
    args = parser.parse_args()
    bundle = load_model(args.model)
    try:
        if args.json:
            print(json.dumps(predict_record(json.loads(args.json), bundle), ensure_ascii=False, indent=2))
            return
        if args.csv:
            frame = pd.read_csv(args.csv, compression="infer")
            values = feature_matrix(frame)
            pred = bundle["pipeline"].predict(values)
            scores = bundle["pipeline"].decision_function(values)
            print(json.dumps({"rows": len(frame), "normal": int((pred == 1).sum()), "anomaly": int((pred == -1).sum()), "score_min": float(scores.min()), "score_max": float(scores.max())}, ensure_ascii=False, indent=2))
            return
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc), "status": "invalid_input"}, ensure_ascii=False, indent=2))
        raise SystemExit(2) from exc
    parser.error("Cần --json hoặc --csv")


if __name__ == "__main__":
    main()

