"""Run the existing meter simulator directly against the demo backend."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from threading import Event, Lock, Thread
from time import monotonic

from backend.app.mqtt import BackendIngestor
from backend.simulator.live_mqtt import LiveMqttMeter

log = logging.getLogger(__name__)


class CloudDemoMeter(LiveMqttMeter):
    def __init__(self, ingestor: BackendIngestor) -> None:
        super().__init__("localhost", 1883, "esp32-meter-sim-02", 5, "realistic", 75, 2500, 12, 10)
        self.ingestor = ingestor
        self.ceiling_lock = Lock()
        self.ceiling = 300
        self.over_count = 0

    def ceiling_status(self, value=None):
        with self.ceiling_lock:
            if value is not None:
                self.ceiling = value
                self.over_count = 0
                self.relay_on = True
                self.auto_trip_latched = False
                self.over_since = None
            return {"ceiling_w": self.ceiling, "limit_w": min(300, self.ceiling),
                    "over_count": self.over_count, "relay_on": self.relay_on,
                    "tripped": self.auto_trip_latched}

    def profile_values(self, elapsed):
        voltage, current, power, startup = super().profile_values(elapsed)
        if self.relay_on:
            self.over_count = self.over_count + 1 if power > min(300, self.ceiling) else 0
            if self.over_count >= 10:
                self.relay_on = False
                self.auto_trip_latched = True
                self.publish_state()
        return voltage, current, power, startup

        self.stop_event = Event()
        self.worker = Thread(target=self.run_demo, name="energyos-demo-meter", daemon=True)

    def publish(self, kind: str, payload: dict) -> None:
        self.ingestor.handle(self.mqtt_topic(kind), json.dumps(payload))

    def run_demo(self) -> None:
        self.start_monotonic = monotonic()
        while not self.stop_event.is_set():
            try:
                with self.ceiling_lock:
                    self.sample_once()
            except Exception:
                log.exception("Could not save cloud demo measurement")
            self.stop_event.wait(self.interval)

    def seed_forecast_history(self, db) -> None:
        """Add completed days to the simulator only, with no MQTT events."""
        local = timezone(timedelta(hours=7))
        midnight = datetime.now(local).replace(hour=0, minute=0, second=0, microsecond=0)
        voltage = 230
        with db.connect() as conn:
            for offset in range(30, 0, -1):
                day = midnight - timedelta(days=offset)
                start = day.astimezone(timezone.utc).isoformat()
                end = (day + timedelta(days=1)).astimezone(timezone.utc).isoformat()
                if conn.execute(
                    "SELECT 1 FROM measurements WHERE device_id=? AND measured_at>=? AND measured_at<? LIMIT 1",
                    (self.device_id, start, end),
                ).fetchone():
                    continue
                samples = []
                energy = 0.0
                for step in range(288):
                    hour = step // 12
                    watts = 40 + (120 if 18 <= hour < 23 else 0)
                    watts += 20 if day.weekday() >= 5 else 0
                    energy += watts / 12000
                    ts = (day + timedelta(minutes=step * 5)).astimezone(timezone.utc).isoformat()
                    samples.append((f"{self.device_id}:forecast:{ts}", self.device_id,
                                    f"forecast-demo-{day.date()}", step + 1, ts, ts, voltage, watts / voltage, watts, round(energy, 6)))
                conn.executemany("""
                    INSERT OR IGNORE INTO measurements
                      (sample_id,device_id,boot_session,sequence_no,received_at,measured_at,
                       voltage_v,current_a,power_w,energy_kwh,pf,relay_on,is_backfill)
                    VALUES (?,?,?,?,?,?,?,?,?,?,1,1,1)
                """, samples)

    def start(self) -> None:
        self.worker.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.worker.join(timeout=5)
