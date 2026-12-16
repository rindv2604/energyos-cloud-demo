from __future__ import annotations

"""Device-to-appliance profiles used by the dashboard and AI pipeline.

The MQTT device_id remains the source of truth.  The appliance type is a
backend-owned label, so a device cannot claim a different model by sending a
field in telemetry.
"""

import copy
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
PROFILE_PATH = ROOT / "ai" / "device_profiles.json"


class DeviceProfileRegistry:
    def __init__(self, path: Path = PROFILE_PATH):
        self.path = Path(path)
        self.data: dict[str, Any] = {}
        self.reload()

    def reload(self) -> None:
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {"version": 1, "defaults": {}, "profiles": {}, "devices": {}}

    def _profile(self, profile_id: str) -> dict[str, Any]:
        profiles = self.data.get("profiles", {})
        profile = profiles.get(profile_id) or profiles.get("unassigned") or {}
        return copy.deepcopy(profile)

    def for_device(self, device_id: str | None) -> dict[str, Any]:
        device_id = str(device_id or "")
        mapping = self.data.get("devices", {}).get(device_id, {})
        profile_id = mapping.get("profile_id") or self.data.get("defaults", {}).get("profile_id", "unassigned")
        profile = self._profile(profile_id)
        profile["profile_id"] = profile_id
        profile["device_id"] = device_id
        profile.update({key: value for key, value in mapping.items() if key != "profile_id"})
        if not profile.get("display_name"):
            profile["display_name"] = device_id or "Chưa chọn thiết bị"
        if profile.get("model_path"):
            model_path = Path(profile["model_path"])
            profile["model_path"] = str(model_path if model_path.is_absolute() else ROOT / model_path)
        return profile

    def enrich_devices(self, devices: list[dict[str, Any]]) -> list[dict[str, Any]]:
        enriched = []
        for device in devices:
            row = dict(device)
            row["profile"] = self.for_device(row.get("device_id"))
            enriched.append(row)
        return enriched

    def public_datasets(self) -> dict[str, Any]:
        return copy.deepcopy(self.data.get("public_datasets", {}))

