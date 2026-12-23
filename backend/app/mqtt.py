from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable

from .ai import AnomalyDetector
from .db import Database
from .topics import ALERT, COMMAND_ACK, MEASUREMENT, MEASUREMENT_ACK, STATE, topic

log = logging.getLogger(__name__)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class BackendIngestor:
    def __init__(self, db: Database, detector: AnomalyDetector | None = None, ack_publisher: Callable[[str, str], None] | None = None):
        self.db = db
        self.ack_publisher = ack_publisher
        self.fan_capture = None

    def handle(self, mqtt_topic: str, payload: bytes | str) -> None:
        try:
            data = json.loads(payload.decode() if isinstance(payload, bytes) else payload)
            parts = mqtt_topic.split("/")
            if len(parts) != 3 or parts[0] != "energy":
                return
            kind, device_id = parts[2], parts[1]
            data.setdefault("device_id", device_id)
            if kind == MEASUREMENT:
                self.measurement(data)
            elif kind == STATE:
                self.db.update_device_state(device_id, data, now_iso())
            elif kind == ALERT and data.get("alert_type") != "ai_anomaly":
                self.db.add_alert(data)
            elif kind == COMMAND_ACK:
                self.db.add_command_ack(data)
        except (ValueError, KeyError, TypeError) as exc:
            log.warning("Ignore invalid MQTT message on %s: %s", mqtt_topic, exc)

    def measurement(self, data: dict[str, Any]) -> None:
        # Physical MicroPython devices may publish an empty timestamp before
        # NTP succeeds. Always stamp the broker receipt in the backend so a
        # live sample cannot be hidden behind older simulator data.
        data = dict(data)
        measured_at = str(data.get("measured_at") or "").strip()
        data["measured_at"] = measured_at or None
        data["received_at"] = str(data.get("received_at") or "").strip() or now_iso()
        if not measured_at:
            data["timestamp_known"] = False
        data.pop("fan_session", None)
        data.pop("fan_speed", None)
        capture = self.fan_capture
        if capture and data["device_id"] == "esp32-meter-02":
            # Snapshot a single server-side session. Never label delayed packets.
            try:
                ts = datetime.fromisoformat(measured_at.replace("Z", "+00:00")).timestamp()
                age = datetime.now(timezone.utc).timestamp() - ts
                valid = (capture["start"] <= ts and -2 <= age <= 25
                         and not data.get("is_backfill") and not data.get("simulation")
                         and not data.get("startup") and data.get("relay_on") in (True, 1)
                         and 0 < float(data["power_w"]) < float("inf")
                         and 0 < float(data["current_a"]) < float("inf")
                         and 0 < float(data["voltage_v"]) < float("inf")
                         and 0 <= float(data["pf"]) <= 1)
            except (ValueError, KeyError, TypeError, OverflowError, OSError):
                valid = False
            if valid:
                data.update(fan_session=capture["id"], fan_speed=capture["speed"])
        inserted = self.db.insert_measurement(data)
        if self.ack_publisher:
            self.ack_publisher(topic(data["device_id"], MEASUREMENT_ACK), json.dumps({"sample_id": data["sample_id"], "saved": True, "duplicate": not inserted}))


class PahoBackendBridge:
    """Real MQTT adapter. The rest of the backend remains testable without a broker."""

    def __init__(self, host: str, port: int, ingestor: BackendIngestor, username: str = "", password: str = "", tls: bool = False, client_id: str = "energy-backend"):
        import paho.mqtt.client as mqtt
        self.ingestor = ingestor
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
        self.ingestor.ack_publisher = lambda t, p: self.client.publish(t, p, qos=1)
        if username:
            self.client.username_pw_set(username, password)
        if tls:
            self.client.tls_set()
        self.client.on_connect = self._on_connect
        self.client.on_message = lambda _client, _userdata, msg: self.ingestor.handle(msg.topic, msg.payload)
        self.host, self.port = host, port

    def _on_connect(self, client, _userdata, _flags, _reason_code, _properties=None):
        client.subscribe("energy/+/measurement", qos=1)
        client.subscribe("energy/+/measurement_ack", qos=1)
        client.subscribe("energy/+/state", qos=1)
        client.subscribe("energy/+/alert", qos=1)
        client.subscribe("energy/+/command_ack", qos=1)
        log.info("MQTT connected to %s:%s", self.host, self.port)

    def start(self) -> None:
        self.client.connect(self.host, self.port, 60)
        self.client.loop_start()

    def stop(self) -> None:
        self.client.loop_stop()
        self.client.disconnect()

