"""Run the existing meter simulator directly against the demo backend."""
from __future__ import annotations

import json
import logging
from threading import Event, Thread
from time import monotonic

from backend.app.mqtt import BackendIngestor
from backend.simulator.live_mqtt import LiveMqttMeter

log = logging.getLogger(__name__)


class CloudDemoMeter(LiveMqttMeter):
    def __init__(self, ingestor: BackendIngestor) -> None:
        super().__init__("localhost", 1883, "esp32-meter-sim-02", 5, "realistic", 75, 2500, 12, 10)
        self.ingestor = ingestor
        self.stop_event = Event()
        self.worker = Thread(target=self.run_demo, name="energyos-demo-meter", daemon=True)

    def publish(self, kind: str, payload: dict) -> None:
        self.ingestor.handle(self.mqtt_topic(kind), json.dumps(payload))

    def run_demo(self) -> None:
        self.start_monotonic = monotonic()
        while not self.stop_event.is_set():
            try:
                self.sample_once()
            except Exception:
                log.exception("Could not save cloud demo measurement")
            self.stop_event.wait(self.interval)

    def start(self) -> None:
        self.worker.start()

    def stop(self) -> None:
        self.stop_event.set()
        self.worker.join(timeout=5)
