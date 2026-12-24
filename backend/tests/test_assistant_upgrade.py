from __future__ import annotations

import io
import json
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from backend.app import main as app_main
from backend.app.chatbot import ChatbotService
from backend.app.db import Database
from backend.app.device_profiles import DeviceProfileRegistry
from backend.app.mqtt import BackendIngestor
from backend.app.tts_normalize import normalize_vietnamese_tts
from backend.simulator.bus import InMemoryBroker
from backend.simulator.device import SimulatedMeter

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def _make_registry(tmp_path, extra_devices: dict | None = None) -> DeviceProfileRegistry:
    path = tmp_path / "profiles.json"
    data = {
        "version": 1,
        "defaults": {"profile_id": "unassigned"},
        "profiles": {
            "unassigned": {"display_name": "Thiết bị", "device_type": "unknown"},
            "light": {"display_name": "Đèn", "device_type": "light"},
            "fan": {"display_name": "Quạt", "device_type": "fan"},
            "simulation": {"display_name": "ESP32 Meter mô phỏng", "device_type": "simulation"},
        },
        "devices": {
            "esp32-light-1": {"profile_id": "light", "display_name": "Đèn hiện tại"},
            "esp32-fan-1": {"profile_id": "fan", "display_name": "Quạt phòng khách"},
            **(extra_devices or {}),
        },
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return DeviceProfileRegistry(path)


def _insert_sample(
    db: Database,
    device_id: str,
    dt_utc: datetime,
    *,
    seq: int = 1,
    power_w: float = 18.0,
    voltage_v: float = 228.5,
    current_a: float = 0.12,
    energy_kwh: float = 1.25,
    pf: float = 0.92,
    relay_on: bool = True,
) -> None:
    ts = dt_utc.astimezone(timezone.utc).isoformat()
    db.insert_measurement({
        "sample_id": f"{device_id}-{seq}-{int(dt_utc.timestamp())}",
        "device_id": device_id,
        "boot_session": "test-boot",
        "sequence_no": seq,
        "measured_at": ts,
        "timestamp_known": True,
        "received_at": ts,
        "voltage_v": voltage_v,
        "current_a": current_a,
        "power_w": power_w,
        "energy_kwh": energy_kwh,
        "pf": pf,
        "relay_on": relay_on,
    })


def test_tts_normalization_units_currency_time_and_proper_names():
    sample = "**Báo cáo:** Đèn của An kết nối WiFi dùng 17,6 W, 0,12 A, 226,9 V, 1,25 kWh (18W). Chi phí 15.500 ₫ lúc 19:30, relay ON. Xem https://example.com ✓"
    spoken = normalize_vietnamese_tts(sample)
    assert "mười bảy phẩy sáu oát" in spoken
    assert "không phẩy mười hai ampe" in spoken
    assert "hai trăm hai mươi sáu phẩy chín vôn" in spoken
    assert "một phẩy hai mươi lăm kilôoát giờ" in spoken
    assert "mười tám oát" in spoken
    assert "mười lăm nghìn năm trăm đồng" in spoken
    assert "mười chín giờ ba mươi" in spoken
    assert "rơ le đang bật" in spoken
    # Must preserve proper names and strip markdown/url/emoji
    assert "An" in spoken and "WiFi" in spoken
    assert "**" not in spoken and "https://" not in spoken and "✓" not in spoken
    # Must not double "ngày ngày" or "tháng tháng"
    dt_spoken = normalize_vietnamese_tts("Mẫu lúc 17:40 ngày 27/11/2026 trong tháng 11/2026")
    assert "ngày ngày" not in dt_spoken and "tháng tháng" not in dt_spoken
    assert "ngày 27 tháng 11 năm 2026" in dt_spoken and "tháng 11 năm 2026" in dt_spoken


def test_energy_cost_reconciliation_vn_timezone_and_intraday_comparison(tmp_path):
    db = Database(str(tmp_path / "energy.db"))
    reg = _make_registry(tmp_path)
    # Fixed clock: 2026-11-28 14:00:00+07:00
    now_vn = datetime(2026, 11, 28, 14, 0, 0, tzinfo=VN_TZ)
    now_utc = now_vn.astimezone(timezone.utc)

    # Today morning samples for light: 2 samples × 720 W × 5s / 3_600_000 = 0.002 kWh
    _insert_sample(db, "esp32-light-1", (now_vn - timedelta(hours=2)).astimezone(timezone.utc), seq=1, power_w=720.0, energy_kwh=5.5)
    _insert_sample(db, "esp32-light-1", (now_vn - timedelta(minutes=1)).astimezone(timezone.utc), seq=2, power_w=720.0, energy_kwh=5.502)

    # Yesterday morning sample (within equivalent elapsed window 00:00..14:00): 1 sample × 360 W = 0.0005 kWh
    _insert_sample(db, "esp32-light-1", (now_vn - timedelta(days=1, hours=3)).astimezone(timezone.utc), seq=3, power_w=360.0, energy_kwh=4.0)
    # Yesterday evening sample (AFTER 14:00, excluded from yesterday_same_time, included in full yesterday): 1 sample × 1440 W = 0.002 kWh
    _insert_sample(db, "esp32-light-1", datetime(2026, 11, 27, 20, 0, 0, tzinfo=VN_TZ).astimezone(timezone.utc), seq=4, power_w=1440.0, energy_kwh=4.002)

    bot = ChatbotService(db, "http://127.0.0.1:1", "none", sample_period_seconds=5, electricity_price_vnd_per_kwh=2500, profile_registry=reg, now_fn=lambda: now_utc)

    res = bot.tool_get_energy_and_cost(period="today", device_id="esp32-light-1", compare_period="yesterday")
    assert res["has_data"] is True
    assert res["sample_count"] == 2
    assert abs(res["period_consumption_kwh"] - 0.002) < 1e-6
    assert res["estimated_cost_vnd"] == 5
    # Distinct from cumulative PZEM meter reading (5.502 kWh)
    assert abs(res["meter_cumulative_energy_kwh"] - 5.502) < 1e-4
    # Intraday comparison automatically matched elapsed window (same_elapsed_window=True)
    cmp = res["comparison"]
    assert cmp["same_elapsed_window"] is True
    assert cmp["sample_count"] == 1
    assert abs(cmp["period_consumption_kwh"] - 0.0005) < 1e-6


def test_followup_context_chains_voice_and_session_isolation(tmp_path):
    db = Database(str(tmp_path / "ctx.db"))
    reg = _make_registry(tmp_path)
    now_vn = datetime(2026, 11, 28, 15, 30, 0, tzinfo=VN_TZ)
    clock = {"now": now_vn.astimezone(timezone.utc)}

    # Light: today + yesterday samples
    _insert_sample(db, "esp32-light-1", (now_vn - timedelta(minutes=2)).astimezone(timezone.utc), seq=1, power_w=18.0, relay_on=True)
    _insert_sample(db, "esp32-light-1", (now_vn - timedelta(days=1, hours=2)).astimezone(timezone.utc), seq=2, power_w=36.0, relay_on=True)
    # Fan: monthly sample
    _insert_sample(db, "esp32-fan-1", (now_vn - timedelta(hours=1)).astimezone(timezone.utc), seq=1, power_w=60.0, relay_on=False)

    bot = ChatbotService(db, "http://127.0.0.1:1", "none", profile_registry=reg, now_fn=lambda: clock["now"])

    # Chain 1: "Đèn hôm nay dùng bao nhiêu điện?" -> "Thế hôm qua?"
    r1 = bot.answer("Đèn hôm nay dùng bao nhiêu điện?", session_id="sess-A")
    assert r1["context"]["device_id"] == "esp32-light-1"
    assert "hôm nay" in r1["reply"].lower()
    r2 = bot.answer("Thế hôm qua?", session_id="sess-A")
    assert r2["context"]["device_id"] == "esp32-light-1"
    assert "hôm qua" in r2["reply"].lower()
    assert "Đèn hiện tại" in r2["reply"]

    # Chain 2: "Quạt tháng này tốn bao nhiêu tiền?" -> "Còn đèn?"
    r3 = bot.answer("Quạt tháng này tốn bao nhiêu tiền?", session_id="sess-B")
    assert r3["context"]["device_id"] == "esp32-fan-1"
    assert "Quạt phòng khách" in r3["reply"]
    r4 = bot.answer("Còn đèn?", session_id="sess-B")
    assert r4["context"]["device_id"] == "esp32-light-1"
    assert "Đèn hiện tại" in r4["reply"]
    assert "tháng" in r4["reply"].lower()

    # Chain 3: Text -> Voice same session + live fresh sample check
    r5 = bot.answer("Relay của đèn đang bật không?", session_id="sess-C", input_mode="text")
    assert "đang bật" in r5["reply"].lower()
    r6 = bot.answer("Thế lần cuối cập nhật lúc mấy giờ?", session_id="sess-C", input_mode="voice")
    assert r6["context"]["device_id"] == "esp32-light-1"
    assert "Đèn hiện tại" in r6["reply"] and "15:28" in r6["reply"]

    # Insert a brand-new sample and ask "bây giờ" -> MUST fetch fresh DB measurement (22.5 W, not old 18.0 W)
    clock["now"] = (now_vn + timedelta(minutes=2)).astimezone(timezone.utc)
    _insert_sample(db, "esp32-light-1", clock["now"], seq=9, power_w=22.5, relay_on=True)
    r7 = bot.answer("Bây giờ công suất bao nhiêu?", session_id="sess-C")
    assert "22,5 W" in r7["reply"]

    # New conversation reset clears context completely
    bot.reset_session("sess-C")
    r8 = bot.answer("Thế hôm qua?", session_id="sess-C")
    assert r8["context"]["device_id"] is None


def test_duplicate_name_missing_samples_stale_and_anomaly_explanation(tmp_path):
    db = Database(str(tmp_path / "edge.db"))
    reg = _make_registry(tmp_path, extra_devices={
        "esp32-fan-2": {"profile_id": "fan", "display_name": "Quạt phòng ngủ"},
    })
    now_vn = datetime(2026, 11, 28, 18, 0, 0, tzinfo=VN_TZ)
    now_utc = now_vn.astimezone(timezone.utc)

    # Register two fans (one with no samples) + one light with stale sample (3 hours old) + AI alert
    db.update_device_state("esp32-fan-1", {"relay_on": False}, now_utc.isoformat())
    db.update_device_state("esp32-fan-2", {"relay_on": False}, now_utc.isoformat())
    stale_dt = (now_vn - timedelta(hours=3)).astimezone(timezone.utc)
    _insert_sample(db, "esp32-light-1", stale_dt, seq=1, power_w=42.0, current_a=0.35, pf=0.62, relay_on=True)
    db.add_alert({
        "alert_id": "ai-sample-1",
        "device_id": "esp32-light-1",
        "alert_type": "ai_anomaly",
        "severity": "warning",
        "message": "AI phát hiện mẫu công suất bất thường",
        "created_at": stale_dt.isoformat(),
        "measured_at": stale_dt.isoformat(),
        "details": {"score": -0.31},
    })

    bot = ChatbotService(db, "http://127.0.0.1:1", "none", profile_registry=reg, now_fn=lambda: now_utc)

    # 1. Ambiguous "quạt" asks user to clarify instead of guessing
    ambig = bot.answer("Quạt hôm nay dùng bao nhiêu điện?", session_id="edge-1")
    assert ambig["intent"] == "clarify"
    assert "Quạt phòng khách" in ambig["reply"] and "Quạt phòng ngủ" in ambig["reply"]

    # 2. Specific device with zero samples clearly reports missing data (NOT 0 kWh)
    missing = bot.answer("Quạt phòng ngủ hôm nay dùng bao nhiêu điện?", session_id="edge-2")
    assert "chưa có mẫu đo" in missing["reply"].lower()

    # 3. Stale sample states "Mẫu gần nhất lúc..." and offline
    stale = bot.answer("Công suất đèn hiện tại bao nhiêu?", session_id="edge-3")
    assert "Mẫu gần nhất lúc" in stale["reply"] and "offline" in stale["reply"].lower()

    # 4. Anomaly explanation uses real measurements & frames AI cause as possibility
    why = bot.answer("Vì sao đèn có cảnh báo bất thường?", session_id="edge-3")
    assert "cảnh báo AI" in why["reply"]
    assert "42,0 W" in why["reply"]
    assert "có thể" in why["reply"].lower()

    # 5. "Tất cả thiết bị" (ui_device_id="") must NOT create a bulk relay command
    bulk = bot.answer("Tắt thiết bị", session_id="edge-4", ui_device_id="")
    assert bulk["requires_confirmation"] is False
    assert "draft" not in bulk


def test_gemini_function_calling_allowlist_and_quota_fallback(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "gemini.db"))
    reg = _make_registry(tmp_path)
    now_utc = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
    _insert_sample(db, "esp32-light-1", now_utc, seq=1, power_w=17.6, voltage_v=226.9, current_a=0.12, pf=0.91, relay_on=True)

    secret_key = "SUPER_SECRET_TEST_KEY_NEVER_LEAK"
    bot = ChatbotService(db, "http://127.0.0.1:1", "none", gemini_api_key=secret_key, profile_registry=reg, now_fn=lambda: now_utc)

    # 1. Mock 2-round Gemini function calling (including 1 disallowed tool attempt blocked by allowlist)
    calls = {"n": 0, "tool_responses": []}

    def fake_gemini_http(body):
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "candidates": [{
                    "content": {
                        "role": "model",
                        "parts": [
                            {"functionCall": {"name": "get_latest_measurement", "args": {"device_id": "esp32-light-1"}}},
                            {"functionCall": {"name": "drop_database_table", "args": {}}},
                        ],
                    }
                }]
            }, None
        calls["tool_responses"] = body["contents"][-1]["parts"]
        return {
            "candidates": [{
                "content": {
                    "role": "model",
                    "parts": [{"text": "Đèn hiện tại đang tiêu thụ 17,6 W, điện áp 226,9 V và relay ON."}],
                }
            }]
        }, None

    monkeypatch.setattr(bot, "_call_gemini_http", fake_gemini_http)
    res = bot.answer("Đèn đang dùng bao nhiêu W?", session_id="gem-1")
    assert res["provider"] == "gemini"
    assert res["tools_used"] == ["get_latest_measurement"]
    assert "17,6 W" in res["reply"]
    assert "mười bảy phẩy sáu oát" in res["tts_text"]
    # Disallowed tool was rejected cleanly
    rejected_part = calls["tool_responses"][1]["functionResponse"]["response"]["result"]
    assert rejected_part["ok"] is False

    # 2. Simulate Gemini HTTP 429 quota exceeded -> fallback to local-rules, NEVER leak secret key
    def fake_quota_err(_req, timeout=15):
        raise HTTPError("https://generativelanguage.googleapis.com", 429, "Quota exceeded", {}, io.BytesIO(b""))

    monkeypatch.undo()
    monkeypatch.setattr("backend.app.chatbot.urlopen", fake_quota_err)
    res_fallback = bot.answer("Công suất đèn bao nhiêu?", session_id="gem-2")
    assert res_fallback["provider"] == "local-rules"
    assert res_fallback["fallback_reason"] == "quota_exceeded"
    assert "17,6 W" in res_fallback["reply"]
    assert secret_key not in json.dumps(res_fallback, ensure_ascii=False)


def test_schedule_draft_edit_cancel_save_and_relay_ack_with_simulated_broker(tmp_path, monkeypatch):
    test_db = Database(str(tmp_path / "e2e-chat.db"))
    reg = _make_registry(tmp_path)
    now_vn = datetime(2026, 11, 28, 16, 0, 0, tzinfo=VN_TZ)
    clock = {"now": now_vn.astimezone(timezone.utc)}

    broker = InMemoryBroker()
    ingestor = BackendIngestor(test_db, detector=None, ack_publisher=broker.publish)
    broker.subscribe("energy/+/measurement", ingestor.handle)
    broker.subscribe("energy/+/state", ingestor.handle)
    broker.subscribe("energy/+/alert", ingestor.handle)
    broker.subscribe("energy/+/command_ack", ingestor.handle)

    fan_meter = SimulatedMeter(broker, device_id="esp32-fan-1")
    light_meter = SimulatedMeter(broker, device_id="esp32-light-1")
    fan_meter.sample(clock["now"], current_a=0.3, power_w=65.0)
    light_meter.sample(clock["now"], current_a=0.1, power_w=18.0)

    class FakePublishResult:
        rc = 0
        def wait_for_publish(self, timeout=3): pass
        def is_published(self): return True

    class FakeBridge:
        def __init__(self, bus):
            self.bus = bus
            self.published = []
            self.client = self
        def is_connected(self): return True
        def publish(self, topic, payload, qos=1):
            self.published.append((topic, payload))
            self.bus.publish(topic, payload)
            return FakePublishResult()

    fake_bridge = FakeBridge(broker)
    test_bot = ChatbotService(
        test_db, "http://127.0.0.1:1", "none",
        profile_registry=reg,
        web_control_enabled=True,
        now_fn=lambda: clock["now"],
    )

    monkeypatch.setattr(app_main, "db", test_db)
    monkeypatch.setattr(app_main, "profile_registry", reg)
    monkeypatch.setattr(app_main, "chatbot", test_bot)
    monkeypatch.setattr(app_main, "bridge", fake_bridge)
    monkeypatch.setattr(app_main, "settings", type("S", (), {"chatbot_enabled": True, "web_control_enabled": True})())

    client = TestClient(app_main.app)
    monkeypatch.setitem(app_main._control_sessions, "Bearer unit-test", float("inf"))
    client.headers["Authorization"] = "Bearer unit-test"

    # A. Ambiguous time "lúc 7 giờ" asks clarification first, no draft yet
    r_ambig = client.post("/api/chat", json={"message": "Bật quạt lúc 7 giờ", "session_id": "s-sched"}).json()
    assert r_ambig["requires_confirmation"] is False
    assert "7 giờ sáng" in r_ambig["reply"] and "7 giờ tối" in r_ambig["reply"]

    # B. Clear schedule request creates preview draft without writing to SQLite yet
    r_sched = client.post("/api/chat", json={
        "message": "Bật quạt lúc 7 giờ tối, tắt lúc 10 giờ tối từ thứ Hai tới thứ Sáu.",
        "session_id": "s-sched",
    }).json()
    assert r_sched["requires_confirmation"] is True
    draft = r_sched["draft"]
    assert draft["kind"] == "recurring_schedule"
    assert draft["payload"]["on_time"] == "19:00"
    assert draft["payload"]["off_time"] == "22:00"
    assert draft["payload"]["weekdays"] == [0, 1, 2, 3, 4]
    assert test_db.list_recurring_rules() == []

    # Cancel draft -> does NOT save, and later confirm is rejected (409)
    assert client.post(f"/api/chat/drafts/{draft['draft_id']}/cancel", json={"session_id": "s-sched"}).status_code == 200
    assert client.post(f"/api/chat/drafts/{draft['draft_id']}/confirm", json={"session_id": "s-sched"}).status_code == 409
    assert test_db.list_recurring_rules() == []

    # Create fresh draft, edit via overrides, confirm & save
    r_sched2 = client.post("/api/chat", json={
        "message": "Bật quạt lúc 7 giờ tối, tắt lúc 10 giờ tối từ thứ Hai tới thứ Sáu.",
        "session_id": "s-sched",
    }).json()
    draft2_id = r_sched2["draft"]["draft_id"]
    # Cross-session confirm MUST be rejected with 403
    assert client.post(f"/api/chat/drafts/{draft2_id}/confirm", json={"session_id": "other-session"}).status_code == 403

    confirm_sched = client.post(f"/api/chat/drafts/{draft2_id}/confirm", json={
        "session_id": "s-sched",
        "overrides": {"name": "Quạt buổi tối", "on_time": "19:30", "off_time": "22:00", "weekdays": [0, 1, 2, 3, 4]},
    })
    assert confirm_sched.status_code == 200
    saved_rules = test_db.list_recurring_rules("esp32-fan-1")
    assert len(saved_rules) == 2
    assert {r["local_time"] for r in saved_rules} == {"19:30", "22:00"}

    unauthenticated = client.post("/api/chat", headers={"Authorization": ""}, json={
        "message": "Tắt đèn", "session_id": "s-legacy", "ui_device_id": "esp32-light-1",
        "confirm": True,
    })
    assert unauthenticated.status_code == 200
    assert not unauthenticated.json().get("command_sent")
    draft = unauthenticated.json()["draft"]["draft_id"]
    assert client.post(f"/api/chat/drafts/{draft}/confirm", headers={"Authorization": ""},
                       json={"session_id": "s-legacy"}).status_code == 401
    assert fake_bridge.published == []

    # C. Relay command: bare text "ừ" MUST NOT send MQTT
    r_relay = client.post("/api/chat", json={"message": "Tắt đèn", "session_id": "s-relay"}).json()
    assert r_relay["requires_confirmation"] is True
    relay_draft_id = r_relay["draft"]["draft_id"]
    assert fake_bridge.published == []

    r_yes = client.post("/api/chat", json={"message": "ừ", "session_id": "s-relay"}).json()
    assert fake_bridge.published == []
    assert "không tự thực thi" in r_yes["reply"].lower()

    # Confirm once -> sends strictly 1 MQTT command -> simulated meter ACKs -> verify matching ID & device
    r_conf1 = client.post(f"/api/chat/drafts/{relay_draft_id}/confirm", json={"session_id": "s-relay"})
    assert r_conf1.status_code == 200
    cmd_id = r_conf1.json()["command_id"]
    assert len(fake_bridge.published) == 1
    assert light_meter.relay_on is False

    # Double-click confirm -> rejected (409), still strictly 1 MQTT command!
    assert client.post(f"/api/chat/drafts/{relay_draft_id}/confirm", json={"session_id": "s-relay"}).status_code == 409
    assert len(fake_bridge.published) == 1

    # Check ACK endpoint: matching ID + matching device => accepted; wrong device => mismatch; wrong ID => pending
    ack_ok = client.get(f"/api/commands/{cmd_id}?device_id=esp32-light-1").json()
    assert ack_ok["acked"] is True and ack_ok["accepted"] is True and ack_ok["relay_on"] is False
    ack_wrong_dev = client.get(f"/api/commands/{cmd_id}?device_id=esp32-fan-1").json()
    assert ack_wrong_dev["acked"] is False and ack_wrong_dev["status"] == "mismatch"
    ack_wrong_id = client.get("/api/commands/nonexistent-cmd?device_id=esp32-light-1").json()
    assert ack_wrong_id["acked"] is False and ack_wrong_id["status"] == "pending"

    # D. Expired draft rejected with 410
    r_exp = client.post("/api/chat", json={"message": "Bật đèn", "session_id": "s-exp"}).json()
    exp_id = r_exp["draft"]["draft_id"]
    clock["now"] = clock["now"] + timedelta(minutes=5)
    assert client.post(f"/api/chat/drafts/{exp_id}/confirm", json={"session_id": "s-exp"}).status_code == 410


def test_chat_pending_relay_intent_switch_light_ambiguous_not_found_and_cancel(tmp_path):
    db = Database(str(tmp_path / "pending-intent.db"))
    reg = _make_registry(tmp_path, extra_devices={
        "esp32-fan-2": {"profile_id": "fan", "display_name": "Quạt phòng ngủ"},
    })
    now_utc = datetime(2026, 11, 28, 10, 0, 0, tzinfo=timezone.utc)
    _insert_sample(db, "esp32-light-1", now_utc, seq=1, power_w=18.0, relay_on=False)
    _insert_sample(db, "esp32-fan-1", now_utc, seq=1, power_w=45.0, relay_on=False)
    _insert_sample(db, "esp32-fan-2", now_utc, seq=1, power_w=30.0, relay_on=False)

    bot = ChatbotService(db, "http://127.0.0.1:1", "none", profile_registry=reg, now_fn=lambda: now_utc)

    # 1. "bật công tắc" -> asks device -> "đèn" -> proposes "Bật Đèn hiện tại?" (no intro loop!)
    r1 = bot.answer("bật công tắc", session_id="p1")
    assert r1["requires_confirmation"] is False
    assert "bật thiết bị nào" in r1["reply"].lower()
    r2 = bot.answer("đèn", session_id="p1", input_mode="voice")
    assert r2["requires_confirmation"] is True
    assert r2["draft"]["kind"] == "relay"
    assert r2["draft"]["payload"]["device_id"] == "esp32-light-1"
    assert r2["draft"]["payload"]["relay_on"] is True
    assert "Bật Đèn hiện tại" in r2["reply"]

    # 2. Ambiguous follow-up ("quạt") lists both fans, then "quạt phòng ngủ" resolves cleanly
    bot.answer("tắt công tắc", session_id="p2")
    r_amb = bot.answer("quạt", session_id="p2")
    assert r_amb["requires_confirmation"] is False
    assert "Quạt phòng khách" in r_amb["reply"] and "Quạt phòng ngủ" in r_amb["reply"]
    r_pick = bot.answer("quạt phòng ngủ", session_id="p2")
    assert r_pick["requires_confirmation"] is True
    assert r_pick["draft"]["payload"]["device_id"] == "esp32-fan-2"
    assert r_pick["draft"]["payload"]["relay_on"] is False

    # 3. Unknown device reports clearly with real suggestions, and "hủy" clears pending intent
    bot.answer("bật công tắc", session_id="p3")
    r_nf = bot.answer("máy lạnh", session_id="p3")
    assert r_nf["requires_confirmation"] is False
    assert "chưa tìm thấy" in r_nf["reply"].lower() and "Đèn hiện tại" in r_nf["reply"]
    r_cancel = bot.answer("hủy", session_id="p3")
    assert "hủy" in r_cancel["reply"].lower()

    # 4. Switching to a different question clears pending intent cleanly
    bot.answer("bật công tắc", session_id="p4")
    r_switch = bot.answer("Công suất đèn hiện tại bao nhiêu?", session_id="p4")
    assert r_switch["intent"] == "status"
    assert "18,0 W" in r_switch["reply"]


def test_auto_off_schedule_cancel_race_in_flight_and_remove_record(tmp_path, monkeypatch):
    from backend.app.scheduler import AutoOffScheduler

    test_db = Database(str(tmp_path / "sched-lifecycle.db"))
    monkeypatch.setattr(app_main, "db", test_db)
    monkeypatch.setattr(app_main, "settings", type("S", (), {"web_control_enabled": True})())
    client = TestClient(app_main.app)
    monkeypatch.setitem(app_main._control_sessions, "Bearer unit-test", float("inf"))
    client.headers["Authorization"] = "Bearer unit-test"

    now = datetime.now(timezone.utc)
    # 1. Create pending schedule, cancel it, then run scheduler after due -> MUST NOT publish MQTT!
    created = client.post("/api/schedules", json={
        "device_id": "esp32-meter-sim-02",
        "action": "OFF",
        "run_at": (now + timedelta(seconds=2)).isoformat(),
    })
    assert created.status_code == 200
    sched_id = created.json()["id"]

    cancelled = client.post(f"/api/schedules/{sched_id}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["cancelled"] is True

    published = []

    class FakeBridge:
        def __init__(self):
            self.client = self
        def is_connected(self): return True
        def publish(self, topic, payload, qos=1):
            published.append((topic, payload))
            return type("R", (), {"rc": 0})()

    # Force run_at in past and run scheduler dispatch_due -> cancelled schedule must NOT fire
    with test_db.connect() as c:
        c.execute("UPDATE schedules SET run_at=? WHERE id=?", ((now - timedelta(seconds=5)).isoformat(), sched_id))
    sched = AutoOffScheduler(test_db, lambda: FakeBridge())
    assert sched.dispatch_due() == 0
    assert published == []

    # Removing cancelled row succeeds
    assert client.delete(f"/api/schedules/{sched_id}/remove").status_code == 200
    assert test_db.list_schedules() == []

    # 2. In-flight (sent_waiting_ack) cannot be cancelled or removed; after ACK -> removable while keeping command_acks
    s2 = test_db.create_schedule("esp32-meter-sim-02", (now - timedelta(seconds=1)).isoformat(), now.isoformat(), "OFF")
    assert sched.dispatch_due() == 1
    assert len(published) == 1
    cmd_id = json.loads(published[0][1])["command_id"]

    assert client.post(f"/api/schedules/{s2['id']}/cancel").status_code == 409
    assert client.delete(f"/api/schedules/{s2['id']}/remove").status_code == 409

    # Complete via ACK -> now removable, and command_acks record stays intact
    test_db.add_command_ack({
        "command_id": cmd_id,
        "device_id": "esp32-meter-sim-02",
        "action": "OFF",
        "accepted": True,
        "reason": "executed",
        "executed_at": now.isoformat(),
        "relay_on": False,
    })
    assert test_db.one("SELECT status FROM schedules WHERE id=?", (s2["id"],))["status"] == "completed"
    assert client.delete(f"/api/schedules/{s2['id']}/remove").status_code == 200
    assert test_db.one("SELECT * FROM schedules WHERE id=?", (s2["id"],)) is None
    assert test_db.one("SELECT * FROM command_acks WHERE command_id=?", (cmd_id,)) is not None


def test_cost_range_api_cross_month_single_day_empty_and_zero_samples(tmp_path, monkeypatch):
    test_db = Database(str(tmp_path / "range-cost.db"))
    monkeypatch.setattr(app_main, "db", test_db)
    monkeypatch.setattr(app_main, "settings", type("S", (), {"sample_period_seconds": 5.0, "electricity_price_vnd_per_kwh": 2500.0})())
    client = TestClient(app_main.app)

    # Insert samples across Nov 30 -> Dec 01 in Vietnam time (UTC+7), including late night & early morning
    # 2026-11-30 23:30+07:00 (= 2026-11-30 16:30 UTC): 720 W -> 0.001 kWh
    _insert_sample(test_db, "esp32-light-1", datetime(2026, 11, 30, 23, 30, 0, tzinfo=VN_TZ).astimezone(timezone.utc), seq=1, power_w=720.0)
    # 2026-12-01 00:30+07:00 (= 2026-11-30 17:30 UTC!): 1440 W -> 0.002 kWh (must bucket into 2026-12-01 VN!)
    _insert_sample(test_db, "esp32-light-1", datetime(2026, 12, 1, 0, 30, 0, tzinfo=VN_TZ).astimezone(timezone.utc), seq=2, power_w=1440.0)
    # 2026-12-02 10:00+07:00: genuine 0 W sample
    _insert_sample(test_db, "esp32-light-1", datetime(2026, 12, 2, 10, 0, 0, tzinfo=VN_TZ).astimezone(timezone.utc), seq=3, power_w=0.0)

    # Cross-month range: 2026-11-30 .. 2026-12-01
    r_cross = client.get("/api/cost/range?start_date=2026-11-30&end_date=2026-12-01&device_id=esp32-light-1").json()
    assert r_cross["has_data"] is True
    assert r_cross["total_samples"] == 2
    assert abs(r_cross["energy_kwh"] - 0.003) < 1e-6
    assert r_cross["cost_vnd"] == 8
    assert [d["day"] for d in r_cross["days"]] == ["2026-11-30", "2026-12-01"]

    # Single-day range (2026-12-01 only)
    r_one = client.get("/api/cost/range?start_date=2026-12-01&end_date=2026-12-01&device_id=esp32-light-1").json()
    assert r_one["has_data"] is True and r_one["day_count"] == 1
    assert abs(r_one["energy_kwh"] - 0.002) < 1e-6

    # Genuine zero consumption day (2026-12-02)
    r_zero = client.get("/api/cost/range?start_date=2026-12-02&end_date=2026-12-02&device_id=esp32-light-1").json()
    assert r_zero["has_data"] is True and r_zero["total_samples"] == 1 and r_zero["energy_kwh"] == 0.0 and r_zero["cost_vnd"] == 0

    # Empty range with no samples (2026-10-01 .. 2026-10-05)
    r_empty = client.get("/api/cost/range?start_date=2026-10-01&end_date=2026-10-05&device_id=esp32-light-1").json()
    assert r_empty["has_data"] is False and r_empty["total_samples"] == 0 and r_empty["energy_kwh"] is None and r_empty["cost_vnd"] is None
