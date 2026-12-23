from datetime import datetime, timezone

from backend.app.db import Database


def make_alert(index: int) -> dict:
    stamp = datetime(2026, 11, 14, 10, 0, index % 60, tzinfo=timezone.utc).isoformat()
    return {
        "alert_id": f"alert-{index:03d}",
        "device_id": "meter-01",
        "alert_type": "threshold",
        "severity": "warning",
        "message": f"Cảnh báo mô phỏng {index}",
        "created_at": stamp,
        "measured_at": stamp,
        "historical": False,
    }


def test_alert_cursor_pages_and_read_state_are_stable(tmp_path):
    path = tmp_path / "alerts.db"
    db = Database(str(path))
    for index in range(105):
        assert db.add_alert(make_alert(index))

    first = db.alerts_page(20)
    second = db.alerts_page(20, first["next_before_id"])
    assert len(first["items"]) == 20
    assert len(second["items"]) == 20
    assert first["unread_count"] == 105
    assert first["has_more"] is True
    assert not {row["alert_id"] for row in first["items"]} & {row["alert_id"] for row in second["items"]}
    assert max(row["id"] for row in second["items"]) < min(row["id"] for row in first["items"])

    selected = first["items"][0]["alert_id"]
    marked = db.mark_alert_read(selected, datetime.now(timezone.utc).isoformat())
    assert marked == {"found": True, "changed": True, "unread_count": 104}
    assert db.mark_alert_read(selected, datetime.now(timezone.utc).isoformat())["changed"] is False
    assert db.alerts_page(20)["unread_count"] == 104

    reopened = Database(str(path))
    assert reopened.alerts_page(20)["items"][0]["read"] is True

    assert reopened.add_alert(make_alert(105))
    latest = reopened.alerts_page(20)
    assert latest["items"][0]["alert_id"] == "alert-105"
    assert latest["unread_count"] == 105


def test_last_alert_page_hides_more_button(tmp_path):
    db = Database(str(tmp_path / "small.db"))
    for index in range(20):
        db.add_alert(make_alert(index))
    page = db.alerts_page(20)
    assert page["has_more"] is False
    assert page["next_before_id"] == page["items"][-1]["id"]


def test_mark_all_read_keeps_history_and_clear_alerts_removes_only_logs(tmp_path):
    db = Database(str(tmp_path / "actions.db"))
    for index in range(25):
        db.add_alert(make_alert(index))

    marked = db.mark_all_alerts_read(datetime.now(timezone.utc).isoformat())
    assert marked["changed"] == 25
    assert marked["unread_count"] == 0
    page = db.alerts_page(20)
    assert len(page["items"]) == 20
    assert all(row["read"] for row in page["items"])

    cleared = db.clear_alerts()
    assert cleared["alerts"] == 25
    assert db.alerts_page(20)["items"] == []
    assert db.unread_alert_count() == 0
