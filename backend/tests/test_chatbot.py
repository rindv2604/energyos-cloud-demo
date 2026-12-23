from datetime import datetime, timezone

from backend.app.chatbot import ChatbotService
from backend.app.db import Database


def add_measurement(db: Database, power: float = 245) -> None:
    now = datetime.now(timezone.utc).isoformat()
    db.insert_measurement({
        "sample_id": "chat-sample-1", "device_id": "esp32-meter-02", "boot_session": "chat-test",
        "sequence_no": 1, "measured_at": now, "timestamp_known": True, "received_at": now,
        "voltage_v": 230, "current_a": power / 230, "power_w": power, "energy_kwh": .01,
        "pf": .98, "relay_on": True,
    })


def test_chatbot_reports_live_status_without_ollama(tmp_path):
    db = Database(str(tmp_path / "chat.db"))
    add_measurement(db)
    bot = ChatbotService(db, "http://127.0.0.1:1", "missing-model", timeout=.05)
    result = bot.answer("Công suất hiện tại bao nhiêu?")
    assert result["provider"] == "local-rules"
    assert "245,0 W" in result["reply"]


def test_chatbot_answers_short_vietnamese_power_question(tmp_path):
    db = Database(str(tmp_path / "chat-short-question.db"))
    add_measurement(db, 320)
    bot = ChatbotService(db, "http://127.0.0.1:1", "missing-model", timeout=.05)
    result = bot.answer("Công suất bao nhiêu?")
    assert result["intent"] == "status"
    assert result["provider"] == "local-rules"
    assert "320,0 W" in result["reply"]


def test_chatbot_requires_confirmation_before_relay_command(tmp_path):
    db = Database(str(tmp_path / "chat.db"))
    bot = ChatbotService(db, "http://127.0.0.1:1", "missing-model", timeout=.05)
    result = bot.answer("Bật ổ cắm")
    assert result["intent"] == "relay"
    assert result["requires_confirmation"] is True
    assert result["action"]["relay_on"] is True


def test_chatbot_reports_daily_cost(tmp_path):
    db = Database(str(tmp_path / "chat.db"))
    add_measurement(db, 720)
    bot = ChatbotService(db, "http://127.0.0.1:1", "missing-model", timeout=.05)
    result = bot.answer("Hôm nay tốn bao nhiêu tiền điện?")
    assert result["intent"] == "daily_cost"
    assert "kWh" in result["reply"] and "VND" in result["reply"]
