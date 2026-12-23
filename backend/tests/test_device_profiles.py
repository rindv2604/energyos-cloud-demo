from backend.app.ai import ProfiledAnomalyDetector
from backend.app.device_profiles import DeviceProfileRegistry


def test_meter_is_mapped_to_light_profile_without_legacy_fallback():
    registry = DeviceProfileRegistry()
    profile = registry.for_device("esp32-meter-02")
    assert profile["profile_id"] == "light"
    assert profile["device_type"] == "light"
    assert profile["calibration_required"] is True

    detector = ProfiledAnomalyDetector("ai/legacy_models/isolation_forest.joblib", 0.0, registry)
    score, anomaly = detector.predict({
        "device_id": "esp32-meter-02",
        "relay_on": True,
        "power_w": 18.0,
        "current_a": 0.118,
        "pf": 0.66,
        "power_delta_w": 0.0,
    })
    assert score is None
    assert anomaly is False


def test_profile_registry_has_future_appliance_types():
    registry = DeviceProfileRegistry()
    profiles = registry.data["profiles"]
    assert {"light", "fan", "fridge", "tv", "washing_machine"}.issubset(profiles)


def test_simulation_profile_uses_legacy_demo_model_only():
    registry = DeviceProfileRegistry()
    detector = ProfiledAnomalyDetector("ai/legacy_models/isolation_forest.joblib", 0.0, registry)
    assert detector.info("esp32-meter-sim-02")["ready"] is True
    normal_score, normal_anomaly = detector.predict({
        "device_id": "esp32-meter-sim-02", "relay_on": True,
        "power_w": 245.0, "current_a": 1.1, "pf": 0.97, "power_delta_w": 0.0,
    })
    high_score, high_anomaly = detector.predict({
        "device_id": "esp32-meter-sim-02", "relay_on": True,
        "power_w": 720.0, "current_a": 3.8, "pf": 0.83, "power_delta_w": 475.0,
    })
    assert normal_score is not None and normal_anomaly is False
    assert high_score is not None and high_anomaly is True

