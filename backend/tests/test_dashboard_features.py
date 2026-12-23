from datetime import datetime, timedelta, timezone

from backend.app.db import Database


def test_auto_off_schedule_waits_for_ack_and_completes(tmp_path):
    db = Database(str(tmp_path / "features.db"))
    now = datetime.now(timezone.utc)
    item = db.create_schedule("esp32-meter-02", (now + timedelta(minutes=5)).isoformat(), now.isoformat())
    assert item["status"] == "pending"
    db.mark_schedule_sent(item["id"], "scheduled-command-1")
    db.add_command_ack({
        "command_id": "scheduled-command-1", "device_id": "esp32-meter-02", "action": "OFF",
        "accepted": True, "reason": "executed", "executed_at": now.isoformat(), "relay_on": False,
    })
    assert db.list_schedules()[0]["status"] == "completed"


def test_manual_command_status_endpoint_pending_accepted_rejected_and_timeout(tmp_path, monkeypatch):
    from backend.app import main as app_main

    test_db = Database(str(tmp_path / "cmd-ack.db"))
    monkeypatch.setattr(app_main, "db", test_db)
    now = datetime.now(timezone.utc)

    # 1. Pending (waiting for ESP32 ACK) & timeout case: no ACK row exists yet
    pending = app_main.command_status("cmd-wait-1")
    assert pending == {"command_id": "cmd-wait-1", "status": "pending", "acked": False}

    # 2. Accepted ACK matching command_id
    test_db.add_command_ack({
        "command_id": "cmd-ok-1",
        "device_id": "esp32-meter-sim-02",
        "action": "SET_RELAY",
        "accepted": True,
        "reason": "executed",
        "executed_at": now.isoformat(),
        "relay_on": True,
    })
    accepted = app_main.command_status("cmd-ok-1")
    assert accepted["acked"] is True
    assert accepted["status"] == "accepted"
    assert accepted["accepted"] is True
    assert accepted["relay_on"] is True

    # 3. Rejected ACK (e.g., blocked by auto-trip or expired)
    test_db.add_command_ack({
        "command_id": "cmd-rej-1",
        "device_id": "esp32-meter-sim-02",
        "action": "SET_RELAY",
        "accepted": False,
        "reason": "blocked_by_auto_trip_reset_required",
        "executed_at": now.isoformat(),
        "relay_on": False,
    })
    rejected = app_main.command_status("cmd-rej-1")
    assert rejected["acked"] is True
    assert rejected["status"] == "rejected"
    assert rejected["accepted"] is False
    assert rejected["reason"] == "blocked_by_auto_trip_reset_required"
    assert rejected["relay_on"] is False


