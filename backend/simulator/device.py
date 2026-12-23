from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from backend.app.topics import ALERT, COMMAND, COMMAND_ACK, MEASUREMENT, MEASUREMENT_ACK, STATE, topic


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


class SimulatedMeter:
    def __init__(self, broker, device_id="esp32-meter-02", boot_session="demo-boot", max_power_w=2500, max_current_a=12, sustain_seconds=10):
        self.broker, self.device_id, self.boot_session = broker, device_id, boot_session
        self.max_power_w, self.max_current_a, self.sustain_seconds = max_power_w, max_current_a, sustain_seconds
        self.sequence = 0; self.energy_kwh = 0.0; self.last_power_w: float | None = None; self.relay_on = True; self.connected = True
        self.auto_trip_latched = False; self.over_limit_since: datetime | None = None
        self.buffer: list[dict] = []; self.ack_by_id: dict[str, dict] = {}
        self.acked_samples: set[str] = set()
        broker.subscribe(topic(device_id, COMMAND), self._on_command)
        broker.subscribe(topic(device_id, MEASUREMENT_ACK), self._on_measurement_ack)

    def _publish(self, kind, data):
        self.broker.publish(topic(self.device_id, kind), json.dumps(data))

    def _alert(self, alert_type, message, measured_at):
        self._publish(ALERT, {"alert_id": f"{alert_type}-{self.sequence}-{uuid.uuid4().hex[:8]}", "device_id": self.device_id, "alert_type": alert_type, "severity": "critical" if alert_type == "auto_trip" else "warning", "message": message, "created_at": iso(measured_at), "measured_at": iso(measured_at), "historical": False})

    def _enforce(self, power_w, current_a, measured_at):
        over = power_w > self.max_power_w or current_a > self.max_current_a
        if over and self.over_limit_since is None: self.over_limit_since = measured_at
        if not over: self.over_limit_since = None
        if over and self.over_limit_since and (measured_at-self.over_limit_since).total_seconds() >= self.sustain_seconds and not self.auto_trip_latched:
            self.relay_on = False; self.auto_trip_latched = True; self._alert("auto_trip", "Relay đã tự ngắt do vượt ngưỡng duy trì", measured_at)
            self._publish(STATE, {"device_id": self.device_id, "relay_on": False, "auto_trip_latched": True, "connection": "mqtt", "simulation": True})

    def sample(self, measured_at: datetime, voltage_v=230.0, current_a=1.0, power_w=None, pf=0.98, startup=False):
        if power_w is None: power_w = voltage_v * current_a * pf
        self._enforce(power_w, current_a, measured_at)
        if not self.relay_on: power_w, current_a = 0.0, 0.0
        power_delta_w = 0.0 if self.last_power_w is None else power_w - self.last_power_w
        self.last_power_w = power_w
        self.sequence += 1; self.energy_kwh += max(power_w, 0) * 5 / 3600000
        m={"sample_id":f"{self.device_id}:{self.boot_session}:{self.sequence}","device_id":self.device_id,"boot_session":self.boot_session,"sequence_no":self.sequence,"measured_at":iso(measured_at),"timestamp_known":True,"received_at":iso(measured_at+timedelta(milliseconds=100)),"voltage_v":voltage_v,"current_a":current_a,"power_w":power_w,"power_delta_w":power_delta_w,"energy_kwh":self.energy_kwh,"pf":pf,"relay_on":self.relay_on,"startup":startup}
        if self.connected: self._publish(MEASUREMENT, m)
        else: self.buffer.append(m)
        return m

    def disconnect(self): self.connected = False

    def reconnect(self):
        self.connected = True
        pending = self.buffer; self.buffer = []
        for m in pending:
            m["is_backfill"] = True; self._publish(MEASUREMENT, m)
            if m["sample_id"] not in self.acked_samples: self.buffer.append(m)

    def _on_measurement_ack(self, _mqtt_topic, raw):
        ack=json.loads(raw)
        if ack.get("saved"): self.acked_samples.add(ack.get("sample_id"))

    def _on_command(self, _mqtt_topic, raw):
        c=json.loads(raw); cid=c.get("command_id"); now=datetime.now(timezone.utc)
        if cid in self.ack_by_id: self._publish(COMMAND_ACK, self.ack_by_id[cid]); return
        action=c.get("action", ""); requested=c.get("relay_on")
        expires=c.get("expires_at")
        accepted=True; reason="executed"
        if not cid or not expires or datetime.fromisoformat(expires.replace('Z','+00:00')) < now: accepted=False; reason="expired_or_missing_id"
        elif self.auto_trip_latched and (requested is True or action == "ON"): accepted=False; reason="blocked_by_auto_trip_reset_required"
        elif action not in {"SET_RELAY", "ON", "OFF"}: accepted=False; reason="unsupported_action"
        else: self.relay_on = bool(requested if action == "SET_RELAY" else action == "ON")
        ack={"command_id":cid or "missing","device_id":self.device_id,"action":action,"accepted":accepted,"reason":reason,"executed_at":iso(now),"relay_on":self.relay_on}
        self.ack_by_id[cid] = ack; self._publish(COMMAND_ACK, ack); self._publish(STATE,{"device_id":self.device_id,"relay_on":self.relay_on,"auto_trip_latched":self.auto_trip_latched,"connection":"mqtt"})

