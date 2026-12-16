from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Callable, Any

from .db import Database


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def next_recurring_run(local_time: str, weekdays: str, after: datetime | None = None) -> str:
    zone = ZoneInfo("Asia/Ho_Chi_Minh")
    now = (after or datetime.now(timezone.utc)).astimezone(zone)
    hour, minute = map(int, local_time.split(":"))
    days = {int(day) for day in weekdays.split(",")}
    for offset in range(8):
        date = now.date() + timedelta(days=offset)
        if date.weekday() not in days:
            continue
        candidate = datetime(date.year, date.month, date.day, hour, minute, tzinfo=zone)
        if candidate > now:
            return candidate.astimezone(timezone.utc).isoformat()
    raise ValueError("Không tìm thấy lịch kế tiếp")


class AutoOffScheduler:
    """Publishes explicit OFF commands after their due time and waits for command_ack."""

    def __init__(self, db: Database, bridge_getter: Callable[[], Any | None]):
        self.db = db
        self.bridge_getter = bridge_getter
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, name="auto-off-scheduler", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=2)

    def _run(self) -> None:
        while not self.stop_event.is_set():
            self.dispatch_due()
            self.stop_event.wait(1)

    def dispatch_due(self) -> int:
        bridge = self.bridge_getter()
        if not bridge or not getattr(bridge.client, "is_connected", lambda: False)():
            return 0
        sent = 0
        for item in self.db.due_schedules(now_iso()):
            command_id = f"schedule-{item['id']}-{uuid.uuid4().hex[:10]}"
            # Claim atomically BEFORE MQTT publish so a concurrent cancel cannot race with dispatch.
            if not self.db.claim_schedule_for_send(item["id"], command_id):
                continue
            payload = {
                "command_id": command_id,
                "action": "OFF",
                "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=15)).isoformat(),
                "source": "auto_off_schedule",
                "schedule_id": item["id"],
            }
            try:
                result = bridge.client.publish(f"energy/{item['device_id']}/command", json.dumps(payload), qos=1)
                if getattr(result, "rc", 0) == 0:
                    sent += 1
                else:
                    self.db.mark_schedule_failed(item["id"], command_id, f"MQTT publish rc={getattr(result, 'rc', 'err')}")
            except Exception as exc:
                self.db.mark_schedule_failed(item["id"], command_id, str(exc))
        now = datetime.now(timezone.utc)
        for rule in self.db.due_recurring_rules(now.isoformat()):
            # Skip missed slots while broker was offline; never switch a load on late.
            due = datetime.fromisoformat(rule["next_run_at"])
            next_at = next_recurring_run(rule["local_time"], rule["weekdays"], now)
            if (now - due).total_seconds() > 60:
                self.db.advance_recurring_rule(rule["id"], rule["next_run_at"], next_at, "missed")
                continue
            command_id = f"rule-{rule['id']}-{uuid.uuid4().hex[:10]}"
            payload = {"command_id": command_id, "action": "SET_RELAY",
                       "relay_on": rule["action"] == "ON",
                       "expires_at": (now + timedelta(seconds=15)).isoformat(),
                       "source": "recurring_rule", "rule_id": rule["id"]}
            result = bridge.client.publish(f"energy/{rule['device_id']}/command", json.dumps(payload), qos=1)
            if getattr(result, "rc", 1) == 0 and self.db.advance_recurring_rule(rule["id"], rule["next_run_at"], next_at, command_id):
                sent += 1
        return sent

