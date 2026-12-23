from __future__ import annotations

from collections import defaultdict
from typing import Callable


class InMemoryBroker:
    """Deterministic MQTT-like broker for CI: topic matching supports energy/+/kind."""
    def __init__(self):
        self.subscribers: dict[str, list[Callable[[str, bytes], None]]] = defaultdict(list)
        self.published: list[tuple[str, bytes]] = []

    def subscribe(self, pattern: str, callback: Callable[[str, bytes], None]) -> None:
        self.subscribers[pattern].append(callback)

    def publish(self, mqtt_topic: str, payload: bytes | str) -> None:
        raw = payload.encode() if isinstance(payload, str) else payload
        self.published.append((mqtt_topic, raw))
        for pattern, callbacks in list(self.subscribers.items()):
            pp, tt = pattern.split('/'), mqtt_topic.split('/')
            if len(pp) == len(tt) and all(a == '+' or a == b for a, b in zip(pp, tt)):
                for callback in callbacks:
                    callback(mqtt_topic, raw)

