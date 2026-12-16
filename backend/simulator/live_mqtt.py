from __future__ import annotations

import argparse
import json
import math
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import numpy as np
import paho.mqtt.client as mqtt

from backend.app.topics import ALERT, COMMAND, COMMAND_ACK, MEASUREMENT, STATE, topic


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


class LiveMqttMeter:
    """A hardware-free ESP32 #2: realistic samples are published to a real MQTT broker."""

    def __init__(self, host: str, port: int, device_id: str, interval: float, profile: str, cycle_seconds: float, max_power: float, max_current: float, sustain_seconds: float):
        self.host, self.port, self.device_id = host, port, device_id
        self.interval, self.profile, self.cycle_seconds = interval, profile, cycle_seconds
        self.max_power, self.max_current, self.sustain_seconds = max_power, max_current, sustain_seconds
        self.boot_session = f"sim-{uuid.uuid4().hex[:10]}"; self.sequence = 0; self.energy_kwh = 0.0
        self.relay_on = True; self.auto_trip_latched = False; self.over_since: datetime | None = None
        self.start_monotonic = 0.0; self.cycle_no = 0; self.last_phase = 0.0; self.acks: dict[str, dict] = {}
        self.rng = np.random.default_rng(42)
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{device_id}-{self.boot_session}")
        self.client.on_connect = self.on_connect; self.client.on_message = self.on_message

    def mqtt_topic(self, kind: str) -> str:
        return topic(self.device_id, kind)

    def publish(self, kind: str, payload: dict) -> None:
        self.client.publish(self.mqtt_topic(kind), json.dumps(payload, ensure_ascii=False), qos=1, retain=False)

    def publish_state(self) -> None:
        self.publish(STATE, {"device_id": self.device_id, "relay_on": self.relay_on, "auto_trip_latched": self.auto_trip_latched, "connection": "mqtt", "simulation": True})

    def on_connect(self, client, _userdata, _flags, _reason_code, _properties=None):
        client.subscribe(self.mqtt_topic(COMMAND), qos=1)
        self.publish_state()
        print(f"MQTT connected: {self.host}:{self.port} · {self.device_id}")

    def on_message(self, _client, _userdata, message):
        try:
            command = json.loads(message.payload.decode("utf-8"))
            self.handle_command(command)
        except (ValueError, TypeError) as exc:
            print(f"Ignore invalid command: {exc}")

    def handle_command(self, command: dict) -> None:
        command_id = command.get("command_id") or "missing"
        if command_id in self.acks:
            self.publish(COMMAND_ACK, self.acks[command_id]); return
        action = str(command.get("action", "")).upper(); requested = command.get("relay_on")
        accepted, reason = True, "executed"
        expires_at = command.get("expires_at")
        try:
            expired = not expires_at or datetime.fromisoformat(str(expires_at).replace("Z", "+00:00")) < datetime.now(timezone.utc)
        except ValueError:
            expired = True
        if expired:
            accepted, reason = False, "expired_or_missing_id"
        elif self.auto_trip_latched and (action == "ON" or (action == "SET_RELAY" and requested is True)):
            accepted, reason = False, "blocked_by_auto_trip_reset_required"
        elif action not in {"SET_RELAY", "ON", "OFF"}:
            accepted, reason = False, "unsupported_action"
        else:
            self.relay_on = bool(requested if action == "SET_RELAY" else action == "ON")
        ack = {"command_id": command_id, "device_id": self.device_id, "action": action, "accepted": accepted, "reason": reason, "executed_at": iso(datetime.now(timezone.utc)), "relay_on": self.relay_on}
        self.acks[command_id] = ack; self.publish(COMMAND_ACK, ack); self.publish(STATE, {"device_id": self.device_id, "relay_on": self.relay_on, "auto_trip_latched": self.auto_trip_latched, "connection": "mqtt", "simulation": True})

    def profile_values(self, elapsed: float) -> tuple[float, float, float, bool]:
        # A normal appliance load with small voltage/current noise.
        phase = elapsed % self.cycle_seconds if self.profile == "demo" else elapsed
        if self.profile == "demo":
            if phase < 2 and elapsed > 1:
                self.cycle_no += 1; self.relay_on = True; self.auto_trip_latched = False; self.over_since = None
            if phase < 32:
                power, pf = 245 + 16 * math.sin(elapsed / 7) + self.rng.normal(0, 5), .97
            elif phase < 44:
                power, pf = 720 + self.rng.normal(0, 22), .82
            elif phase < 58:
                power, pf = 3200 + self.rng.normal(0, 60), .91
            else:
                power, pf = 240 + self.rng.normal(0, 7), .97
        else:
            # Realistic mode: a stable load plus a short, sub-threshold appliance event every 90 s.
            event = elapsed % 90
            power, pf = 245 + 14 * math.sin(elapsed / 8) + self.rng.normal(0, 5), .97
            if 48 <= event < 56:
                power, pf = 690 + self.rng.normal(0, 18), .83
        voltage = 230 + self.rng.normal(0, .7); current = max(0, power / max(voltage * pf, 1))
        return float(voltage), float(current), max(0.0, float(power)), elapsed < self.interval * 1.5

    def sample_once(self) -> dict:
        now = datetime.now(timezone.utc); elapsed = time.monotonic() - self.start_monotonic
        voltage, current, raw_power, startup = self.profile_values(elapsed)
        over = raw_power > self.max_power or current > self.max_current
        if over and self.over_since is None: self.over_since = now
        if not over: self.over_since = None
        if over and self.over_since and (now - self.over_since).total_seconds() >= self.sustain_seconds and not self.auto_trip_latched:
            self.auto_trip_latched = True; self.relay_on = False
            self.publish(ALERT, {"alert_id": f"auto-trip-{self.boot_session}-{self.sequence}", "device_id": self.device_id, "alert_type": "auto_trip", "severity": "critical", "message": "Relay mô phỏng đã tự ngắt do vượt ngưỡng duy trì", "created_at": iso(now), "measured_at": iso(now), "historical": False})
            self.publish_state()
        if not self.relay_on: raw_power, current = 0.0, 0.0
        self.sequence += 1; self.energy_kwh += raw_power * self.interval / 3600000.0
        sample = {"sample_id": f"{self.device_id}:{self.boot_session}:{self.sequence}", "device_id": self.device_id, "boot_session": self.boot_session, "sequence_no": self.sequence, "measured_at": iso(now), "timestamp_known": True, "received_at": iso(datetime.now(timezone.utc)), "voltage_v": round(voltage, 2), "current_a": round(current, 3), "power_w": round(raw_power, 2), "energy_kwh": round(self.energy_kwh, 6), "pf": round(.97 if raw_power < 500 else .83, 3), "relay_on": self.relay_on, "startup": startup, "simulation": True}
        self.publish(MEASUREMENT, sample); return sample

    def run(self, seconds: float = 0) -> None:
        if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8")
        self.client.connect(self.host, self.port, 60); self.client.loop_start(); self.start_monotonic = time.monotonic(); deadline = time.monotonic() + seconds if seconds > 0 else None
        print(f"Live simulation started · profile={self.profile} · interval={self.interval}s · Ctrl+C để dừng")
        try:
            while deadline is None or time.monotonic() < deadline:
                sample = self.sample_once(); print(f"[{sample['measured_at']}] #{sample['sequence_no']:04d} {sample['power_w']:7.1f} W · {sample['energy_kwh']:.5f} kWh · relay={'ON' if self.relay_on else 'OFF'}")
                time.sleep(self.interval)
        finally:
            self.client.loop_stop(); self.client.disconnect(); print("Live simulation stopped")


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Mô phỏng ESP32 meter liên tục qua MQTT")
    parser.add_argument("--host", default="localhost"); parser.add_argument("--port", type=int, default=1883); parser.add_argument("--device-id", default="esp32-meter-sim-02")
    parser.add_argument("--interval", type=float, default=5); parser.add_argument("--seconds", type=float, default=0, help="0 = chạy vô hạn")
    parser.add_argument("--profile", choices=("realistic", "demo"), default="realistic"); parser.add_argument("--cycle-seconds", type=float, default=75)
    parser.add_argument("--max-power", type=float, default=2500); parser.add_argument("--max-current", type=float, default=12); parser.add_argument("--sustain-seconds", type=float, default=10)
    args = parser.parse_args(); LiveMqttMeter(args.host, args.port, args.device_id, args.interval, args.profile, args.cycle_seconds, args.max_power, args.max_current, args.sustain_seconds).run(args.seconds)


if __name__ == "__main__": main()

