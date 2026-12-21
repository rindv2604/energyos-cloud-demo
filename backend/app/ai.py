from __future__ import annotations

from pathlib import Path
from typing import Any
import json

import joblib
import numpy as np

from .device_profiles import DeviceProfileRegistry


FEATURES = ["power_w", "current_a", "pf", "power_delta_w"]


class AnomalyDetector:
    def __init__(self, model_path: str, score_threshold: float = 0.0):
        self.model_path = Path(model_path)
        self.score_threshold = score_threshold
        self.model: Any = None
        self.metadata: dict[str, Any] = {}
        self.load()
        self.score_threshold = float(self.metadata.get("score_threshold", self.score_threshold))

    def load(self) -> None:
        if self.model_path.exists():
            self.model = joblib.load(self.model_path)
        for candidate in (
            self.model_path.with_suffix(self.model_path.suffix + ".metadata.json"),
            self.model_path.with_suffix(".metadata.json"),
        ):
            if candidate.exists():
                try:
                    self.metadata = json.loads(candidate.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    self.metadata = {}
                break

    @property
    def ready(self) -> bool:
        return self.model is not None

    def info(self) -> dict[str, Any]:
        bundle_features = self.model.get("features") if isinstance(self.model, dict) else None
        return {
            "ready": self.ready,
            "role": "production",
            "model_path": str(self.model_path),
            "model_format": "bundle" if isinstance(self.model, dict) else type(self.model).__name__ if self.model is not None else None,
            "features": bundle_features or self.metadata.get("features", FEATURES),
            "score_threshold": self.score_threshold,
            "model_name": self.metadata.get("model_name", "Isolation Forest production model"),
            "model_version": self.metadata.get("model_version", "legacy-project-v1"),
            "dataset": self.metadata.get("dataset", "Dữ liệu mô phỏng tải bình thường của project"),
            "dataset_source": self.metadata.get("dataset_source", "local project history / synthetic baseline"),
            "trained_at": self.metadata.get("created_at"),
            "deployed_to_pzem": True,
            "warning": self.metadata.get("warning", "Chưa xác nhận model này được huấn luyện từ dữ liệu PZEM vật lý."),
        }

    def predict(self, sample: dict[str, Any]) -> tuple[float | None, bool]:
        if not self.ready or not sample.get("relay_on", False) or sample.get("startup", False):
            return None, False
        # Missing features are not a normal zero-valued measurement. Skip AI
        # scoring until the meter supplies the complete feature vector.
        if any(sample.get(k) is None for k in FEATURES):
            return None, False
        try:
            values = [float(sample[k]) for k in FEATURES]
        except (KeyError, TypeError, ValueError):
            return None, False
        x = np.array([values])
        # decision_function > 0 means inlier in sklearn IsolationForest.
        scorer = self.model.get("pipeline") if isinstance(self.model, dict) else self.model
        score = float(scorer.decision_function(x)[0])
        return score, score < self.score_threshold


class ProfiledAnomalyDetector:
    """Select an anomaly model by the backend-owned appliance profile.

    A missing profile model deliberately produces no AI score.  Falling back
    to the old 245 W simulator model would create false alarms for a real
    light, refrigerator or television.
    """

    def __init__(self, legacy_model_path: str, score_threshold: float, registry: DeviceProfileRegistry):
        self.legacy_model_path = Path(legacy_model_path)
        self.score_threshold = score_threshold
        self.registry = registry
        self._detectors: dict[str, AnomalyDetector] = {}

    @property
    def ready(self) -> bool:
        return any(detector.ready for detector in self._detectors.values())

    def _detector_for(self, device_id: str) -> AnomalyDetector | None:
        profile = self.registry.for_device(device_id)
        if not profile.get("ai_enabled") or not profile.get("model_path"):
            return None
        profile_id = str(profile.get("profile_id", "unassigned"))
        if profile_id not in self._detectors:
            self._detectors[profile_id] = AnomalyDetector(profile["model_path"], self.score_threshold)
        detector = self._detectors[profile_id]
        return detector if detector.ready else None

    def predict(self, sample: dict[str, Any]) -> tuple[float | None, bool]:
        detector = self._detector_for(str(sample.get("device_id", "")))
        return detector.predict(sample) if detector else (None, False)

    def info(self, device_id: str | None = None) -> dict[str, Any]:
        if not device_id:
            return {
                "ready": False,
                "role": "device_profile",
                "model_name": "Isolation Forest theo thiết bị",
                "model_version": "select-device",
                "dataset": "Chọn một thiết bị để xem dataset/model tương ứng",
                "warning": "AI được đánh giá riêng theo device_id; không dùng một model chung cho mọi tải.",
                "profiles": self.registry.public_datasets(),
            }
        profile = self.registry.for_device(device_id)
        detector = self._detector_for(device_id)
        info = {
            "ready": bool(detector and detector.ready),
            "role": "device_profile",
            "device_id": device_id,
            "profile_id": profile.get("profile_id"),
            "device_type": profile.get("device_type"),
            "display_name": profile.get("display_name"),
            "rated_power_w": profile.get("rated_power_w"),
            "model_path": profile.get("model_path"),
            "model_name": f"Isolation Forest · {profile.get('display_name', 'thiết bị')}",
            "model_version": profile.get("model_version", "not-configured"),
            "dataset": profile.get("dataset", "Chưa có dataset"),
            "dataset_source": self.registry.public_datasets().get(profile.get("dataset_key"), {}).get("url"),
            "calibration_required": bool(profile.get("calibration_required", True)),
            "calibration_status": profile.get("calibration_status", "required"),
            "score_threshold": self.score_threshold,
            "warning": profile.get("warning", "Chưa có model theo thiết bị."),
        }
        if detector:
            info.update({key: value for key, value in detector.info().items() if key not in {"role", "model_path", "model_version", "dataset", "warning"}})
            info["calibration_required"] = False
            info["calibration_status"] = "ready"
        return info

