from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .db import Database
from .device_profiles import DeviceProfileRegistry
from .tts_normalize import normalize_vietnamese_tts

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
MAX_HISTORY_TURNS = 12
MAX_TOOL_ROUNDS = 4
RELAY_DRAFT_TTL_SECONDS = 180
SCHEDULE_DRAFT_TTL_SECONDS = 300
STALE_SAMPLE_SECONDS = 120
LIVE_ONLINE_SECONDS = 30

DEVICE_TYPE_VI: dict[str, str] = {
    "light": "đèn",
    "fan": "quạt",
    "fridge": "tủ lạnh",
    "tv": "tivi",
    "washing_machine": "máy giặt",
    "simulation": "mô phỏng",
    "unknown": "thiết bị",
}

DEVICE_TYPE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "light": ("den", "bong den", "light"),
    "fan": ("quat", "fan"),
    "fridge": ("tu lanh", "fridge"),
    "tv": ("tivi", "ti vi", "tv"),
    "washing_machine": ("may giat", "washing machine"),
    "simulation": ("mo phong", "simulation", "sim"),
}

WEEKDAY_NAMES_VI = ("Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật")
WEEKDAY_SHORT_VI = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")

ALERT_TYPE_VI = {
    "ai_anomaly": "cảnh báo AI",
    "threshold": "cảnh báo vượt ngưỡng",
    "auto_trip": "cảnh báo tự ngắt quá tải",
}

ALLOWED_TOOLS = frozenset({
    "list_devices",
    "get_latest_measurement",
    "get_energy_and_cost",
    "get_alerts",
    "get_schedules_and_rules",
    "propose_relay_command",
    "propose_recurring_schedule",
})


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFD", str(text or "").lower().replace("đ", "d"))
    return "".join(char for char in text if unicodedata.category(char) != "Mn")


def _parse_iso_utc(raw: str | None) -> datetime | None:
    text = str(raw or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _fmt_vn_dt(dt_utc: datetime | None, now_utc: datetime | None = None) -> str:
    if not dt_utc:
        return "chưa rõ thời điểm"
    dt_vn = dt_utc.astimezone(VN_TZ)
    if now_utc:
        now_vn = now_utc.astimezone(VN_TZ)
        if dt_vn.date() == now_vn.date():
            return f"{dt_vn.strftime('%H:%M')} hôm nay"
        if dt_vn.date() == (now_vn.date() - timedelta(days=1)):
            return f"{dt_vn.strftime('%H:%M')} hôm qua"
    return dt_vn.strftime("%H:%M ngày %d/%m/%Y")


def _weekdays_text_vi(days: list[int]) -> str:
    clean = sorted({int(d) for d in days if 0 <= int(d) <= 6})
    if not clean:
        return "chưa chọn ngày"
    if clean == [0, 1, 2, 3, 4, 5, 6]:
        return "Hằng ngày (T2–CN)"
    if clean == [0, 1, 2, 3, 4]:
        return "Thứ 2 đến Thứ 6"
    if clean == [5, 6]:
        return "Cuối tuần (T7, CN)"
    return ", ".join(WEEKDAY_NAMES_VI[d] for d in clean)


def _fmt_num(value: object, digits: int = 2) -> str:
    try:
        return f"{float(value):,.{digits}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt_vnd(value: object) -> str:
    try:
        return f"{round(float(value)):,}".replace(",", ".") + " VND"
    except (TypeError, ValueError):
        return "— VND"


@dataclass
class ActionDraft:
    draft_id: str
    session_id: str
    kind: str  # "relay" | "recurring_schedule"
    payload: dict[str, Any]
    created_at: datetime
    expires_at: datetime
    status: str = "pending"  # "pending" | "confirmed" | "cancelled" | "expired"
    command_id: str | None = None
    result: dict[str, Any] | None = None

    def to_public(self) -> dict[str, Any]:
        return {
            "draft_id": self.draft_id,
            "session_id": self.session_id,
            "kind": self.kind,
            "status": self.status,
            "payload": dict(self.payload),
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
        }


@dataclass
class ChatSession:
    session_id: str
    history: list[dict[str, str]] = field(default_factory=list)
    context: dict[str, Any] = field(default_factory=lambda: {
        "device_id": None,
        "device_name": None,
        "topic": None,
        "period": None,
        "date_str": None,
        "month_str": None,
        "pending_clarification": None,
    })
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


GEMINI_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": "list_devices",
        "description": "Liệt kê toàn bộ thiết bị hiện có trong EnergyOS gồm device_id, tên hiển thị, loại thiết bị, trạng thái online/offline và relay đã xác nhận.",
        "parameters": {"type": "OBJECT", "properties": {}},
    },
    {
        "name": "get_latest_measurement",
        "description": "Lấy mẫu đo gần nhất từ SQLite cho một thiết bị cụ thể (hoặc toàn hệ thống nếu không truyền device_id): công suất (W), điện áp (V), dòng điện (A), điện năng tích lũy đồng hồ (kWh), hệ số công suất PF, thời điểm đo giờ Việt Nam, trạng thái relay đã xác nhận và dấu hiệu mẫu cũ/offline.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device_id": {"type": "STRING", "description": "Mã device_id chính xác từ list_devices. Bỏ trống nếu hỏi toàn hệ thống."},
            },
        },
    },
    {
        "name": "get_energy_and_cost",
        "description": "Tính điện năng tiêu thụ (kWh) và chi phí ước tính (VND) trong một khoảng thời gian theo giờ Việt Nam (UTC+7), phân biệt rõ tiêu thụ trong kỳ với chỉ số tích lũy trên đồng hồ. Hỗ trợ so sánh hai khoảng tương đương.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "period": {
                    "type": "STRING",
                    "description": "Một trong các giá trị: today, yesterday, yesterday_same_time, this_week, last_week, this_month, last_month, date, month.",
                },
                "device_id": {"type": "STRING", "description": "Mã device_id cụ thể nếu hỏi riêng 1 thiết bị."},
                "date_str": {"type": "STRING", "description": "Ngày dạng YYYY-MM-DD khi period='date'."},
                "month_str": {"type": "STRING", "description": "Tháng dạng YYYY-MM khi period='month'."},
                "compare_period": {
                    "type": "STRING",
                    "description": "Khoảng so sánh tùy chọn: yesterday_same_time, yesterday, last_week, last_month.",
                },
            },
            "required": ["period"],
        },
    },
    {
        "name": "get_alerts",
        "description": "Lấy danh sách cảnh báo đã ghi nhận theo thiết bị, khoảng thời gian và loại (ai_anomaly, threshold, auto_trip, all), kèm bằng chứng số đo gần thời điểm bất thường để giải thích.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device_id": {"type": "STRING", "description": "Mã device_id cụ thể nếu cần lọc theo thiết bị."},
                "period": {"type": "STRING", "description": "all, today, yesterday, this_week, this_month."},
                "alert_type": {"type": "STRING", "description": "all, ai_anomaly, threshold, auto_trip."},
                "limit": {"type": "INTEGER", "description": "Số cảnh báo tối đa (1 đến 20)."},
            },
        },
    },
    {
        "name": "get_schedules_and_rules",
        "description": "Xem danh sách lịch bật/tắt lặp lại (recurring rules) và hẹn giờ tự tắt (one-shot schedules) đã lưu, kèm trạng thái bật/tắt và lần chạy kế tiếp theo giờ Việt Nam.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device_id": {"type": "STRING", "description": "Mã device_id cụ thể nếu cần lọc."},
            },
        },
    },
    {
        "name": "propose_relay_command",
        "description": "CHỈ TẠO BẢN NHÁP XÁC NHẬN lệnh bật/tắt relay (KHÔNG gửi lệnh MQTT). Chỉ gọi khi xác định rõ đúng 1 thiết bị cụ thể và người dùng thực sự yêu cầu bật hoặc tắt.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device_id": {"type": "STRING", "description": "Mã device_id cụ thể từ list_devices. Tuyệt đối không dùng 'all' hay để trống."},
                "relay_on": {"type": "BOOLEAN", "description": "true để đề xuất BẬT, false để đề xuất TẮT."},
                "reason": {"type": "STRING", "description": "Mô tả ngắn yêu cầu của người dùng."},
            },
            "required": ["device_id", "relay_on"],
        },
    },
    {
        "name": "propose_recurring_schedule",
        "description": "CHỈ TẠO THẺ XEM TRƯỚC lịch bật/tắt lặp lại (KHÔNG lưu vào SQLite). Chỉ gọi khi đã rõ 1 thiết bị, giờ bật 24h (HH:mm), giờ tắt 24h (HH:mm) và các ngày lặp (0=Thứ 2 .. 6=Chủ nhật). Nếu giờ như '7 giờ' chưa rõ sáng hay tối, KHÔNG gọi công cụ mà phải hỏi lại người dùng.",
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "device_id": {"type": "STRING", "description": "Mã device_id cụ thể từ list_devices."},
                "name": {"type": "STRING", "description": "Tên kịch bản ngắn gọn tiếng Việt, ví dụ 'Quạt buổi tối'."},
                "on_time": {"type": "STRING", "description": "Giờ bật 24h dạng HH:mm, ví dụ '19:00'."},
                "off_time": {"type": "STRING", "description": "Giờ tắt 24h dạng HH:mm, ví dụ '22:00'."},
                "weekdays": {
                    "type": "ARRAY",
                    "items": {"type": "INTEGER"},
                    "description": "Danh sách thứ lặp lại: 0=Thứ 2, 1=Thứ 3, 2=Thứ 4, 3=Thứ 5, 4=Thứ 6, 5=Thứ 7, 6=Chủ nhật.",
                },
            },
            "required": ["device_id", "name", "on_time", "off_time", "weekdays"],
        },
    },
]


class ChatbotService:
    """EnergyOS Assistant with grounded Gemini function-calling, session memory,
    server-backed confirmation drafts, and natural Vietnamese fallback."""

    def __init__(
        self,
        db: Database,
        ollama_url: str,
        ollama_model: str,
        sample_period_seconds: float = 5,
        electricity_price_vnd_per_kwh: float = 2500,
        timeout: float = 4,
        gemini_api_key: str = "",
        gemini_model: str = "gemini-2.5-flash",
        profile_registry: DeviceProfileRegistry | None = None,
        web_control_enabled: bool | Callable[[], bool] = False,
        now_fn: Callable[[], datetime] | None = None,
    ):
        self.db = db
        self.ollama_url = ollama_url.rstrip("/")
        self.ollama_model = ollama_model
        self.sample_period_seconds = sample_period_seconds
        self.electricity_price_vnd_per_kwh = electricity_price_vnd_per_kwh
        self.timeout = timeout
        self.gemini_api_key = gemini_api_key
        self.gemini_model = gemini_model
        self.profile_registry = profile_registry or DeviceProfileRegistry()
        self._web_control_enabled = web_control_enabled
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._sessions: dict[str, ChatSession] = {}
        self._drafts: dict[str, ActionDraft] = {}

    def _now(self) -> datetime:
        return self._now_fn().astimezone(timezone.utc)

    def _is_web_control_enabled(self) -> bool:
        if callable(self._web_control_enabled):
            return bool(self._web_control_enabled())
        return bool(self._web_control_enabled)

    # ------------------------------------------------------------------
    # Session & Draft Store (strictly isolated by session_id)
    # ------------------------------------------------------------------
    def _get_or_create_session(self, session_id: str | None) -> ChatSession:
        sid = str(session_id or "").strip() or str(uuid.uuid4())
        with self._lock:
            self._prune_expired_locked()
            session = self._sessions.get(sid)
            if session is None:
                session = ChatSession(session_id=sid, updated_at=self._now())
                self._sessions[sid] = session
            else:
                session.updated_at = self._now()
            return session

    def _prune_expired_locked(self) -> None:
        now = self._now()
        for draft in self._drafts.values():
            if draft.status == "pending" and now >= draft.expires_at:
                draft.status = "expired"
        # Prune stale sessions older than 6 hours if session table grows large
        if len(self._sessions) > 200:
            cutoff = now - timedelta(hours=6)
            stale_sids = [sid for sid, sess in self._sessions.items() if sess.updated_at < cutoff]
            for sid in stale_sids:
                self._sessions.pop(sid, None)

    def reset_session(self, session_id: str) -> dict[str, Any]:
        sid = str(session_id or "").strip()
        cancelled = 0
        with self._lock:
            self._sessions.pop(sid, None)
            for draft in self._drafts.values():
                if draft.session_id == sid and draft.status == "pending":
                    draft.status = "cancelled"
                    cancelled += 1
        return {"reset": True, "session_id": sid, "cancelled_drafts": cancelled}

    def _create_draft(self, session_id: str, kind: str, payload: dict[str, Any]) -> ActionDraft:
        now = self._now()
        ttl = RELAY_DRAFT_TTL_SECONDS if kind == "relay" else SCHEDULE_DRAFT_TTL_SECONDS
        draft = ActionDraft(
            draft_id=str(uuid.uuid4()),
            session_id=session_id,
            kind=kind,
            payload=dict(payload),
            created_at=now,
            expires_at=now + timedelta(seconds=ttl),
        )
        with self._lock:
            self._drafts[draft.draft_id] = draft
        return draft

    def has_pending_draft(self, session_id: str) -> ActionDraft | None:
        now = self._now()
        with self._lock:
            candidates = [
                d for d in self._drafts.values()
                if d.session_id == session_id and d.status == "pending" and now < d.expires_at
            ]
            if not candidates:
                return None
            return max(candidates, key=lambda d: d.created_at)

    def cancel_draft(self, draft_id: str, session_id: str) -> tuple[int, dict[str, Any]]:
        sid = str(session_id or "").strip()
        with self._lock:
            self._prune_expired_locked()
            draft = self._drafts.get(draft_id)
            if not draft:
                return 404, {"detail": "Bản nháp không tồn tại."}
            if draft.session_id != sid:
                return 403, {"detail": "Bản nháp không thuộc phiên hội thoại này."}
            if draft.status == "confirmed":
                return 409, {"detail": "Bản nháp đã được xác nhận nên không thể hủy."}
            if draft.status == "expired":
                return 410, {"detail": "Bản nháp đã hết hạn."}
            draft.status = "cancelled"
            return 200, {"cancelled": True, "draft": draft.to_public()}

    def claim_draft_for_confirm(
        self,
        draft_id: str,
        session_id: str,
        overrides: dict[str, Any] | None = None,
    ) -> tuple[int, ActionDraft | None, dict[str, Any]]:
        """Atomically validate & transition a pending draft to 'confirmed'.

        Prevents double-clicks, replay, cross-session tampering, expired or
        cancelled drafts from ever emitting a second command or saving twice.
        """
        sid = str(session_id or "").strip()
        with self._lock:
            self._prune_expired_locked()
            draft = self._drafts.get(draft_id)
            if not draft:
                return 404, None, {"detail": "Bản nháp hành động không tồn tại."}
            if draft.session_id != sid:
                return 403, None, {"detail": "Bản nháp thuộc phiên hội thoại khác nên bị từ chối."}
            if draft.status == "expired":
                return 410, None, {"detail": "Bản nháp đã hết hạn. Hãy yêu cầu lại để tạo thẻ xác nhận mới."}
            if draft.status == "cancelled":
                return 409, None, {"detail": "Bản nháp này đã bị hủy trước đó."}
            if draft.status == "confirmed":
                return 409, None, {"detail": "Bản nháp này đã được xác nhận trước đó; hệ thống không gửi lặp lại."}

            merged = dict(draft.payload)
            if draft.kind == "recurring_schedule" and isinstance(overrides, dict):
                for key in ("name", "on_time", "off_time", "weekdays", "device_id"):
                    if key in overrides and overrides[key] is not None:
                        merged[key] = overrides[key]

            # Re-validate target & constraints before claiming
            device_id = str(merged.get("device_id") or "").strip()
            if not device_id:
                return 400, None, {"detail": "Thiếu thiết bị cụ thể để thực thi."}
            device_row = self.db.one("SELECT * FROM devices WHERE device_id=?", (device_id,))
            if not device_row:
                return 404, None, {"detail": "Thiết bị đích không còn tồn tại trong hệ thống."}

            if draft.kind == "relay":
                state_json: dict[str, Any] = {}
                try:
                    state_json = json.loads(device_row.get("last_state_json") or "{}")
                except (ValueError, TypeError):
                    state_json = {}
                if bool(merged.get("relay_on")) and bool(state_json.get("auto_trip_latched")):
                    return 409, None, {
                        "detail": "Thiết bị đang bị khóa tự ngắt quá tải, hãy kiểm tra tải rồi chọn Đặt lại bảo vệ trong Điều khiển tải.",
                        "reason": "blocked_by_auto_trip_reset_required",
                    }
            elif draft.kind == "recurring_schedule":
                name = str(merged.get("name") or "").strip()[:80]
                on_time = str(merged.get("on_time") or "").strip()
                off_time = str(merged.get("off_time") or "").strip()
                weekdays = merged.get("weekdays")
                if not name or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", on_time) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", off_time):
                    return 400, None, {"detail": "Tên kịch bản hoặc khung giờ bật/tắt (HH:mm) không hợp lệ."}
                if not isinstance(weekdays, list) or not weekdays or any(type(d) is not int or d not in range(7) for d in weekdays):
                    return 400, None, {"detail": "Chọn ít nhất một thứ trong tuần (0=Thứ 2 .. 6=Chủ nhật)."}
                if on_time == off_time:
                    return 400, None, {"detail": "Giờ bật và giờ tắt không được trùng nhau."}
                merged["name"] = name
                merged["on_time"] = on_time
                merged["off_time"] = off_time
                merged["weekdays"] = sorted(set(weekdays))

            draft.payload = merged
            draft.status = "confirmed"
            return 200, draft, merged

    def revert_draft_on_error(self, draft_id: str) -> None:
        with self._lock:
            draft = self._drafts.get(draft_id)
            if draft and draft.status == "confirmed" and not draft.command_id:
                if self._now() < draft.expires_at:
                    draft.status = "pending"
                else:
                    draft.status = "expired"

    def record_draft_outcome(self, draft_id: str, command_id: str | None = None, result: dict[str, Any] | None = None) -> None:
        with self._lock:
            draft = self._drafts.get(draft_id)
            if draft:
                draft.command_id = command_id
                draft.result = result

    # ------------------------------------------------------------------
    # Grounded Read-Only Data Tools (SQLite + DeviceProfileRegistry)
    # ------------------------------------------------------------------
    def _enriched_devices(self) -> list[dict[str, Any]]:
        now = self._now()
        raw_devices = self.profile_registry.enrich_devices(
            self.db.rows("SELECT * FROM devices ORDER BY device_id")
        )
        counts = {
            row["device_id"]: int(row["n"] or 0)
            for row in self.db.rows("SELECT device_id, COUNT(*) AS n FROM measurements GROUP BY device_id")
        }
        enriched: list[dict[str, Any]] = []
        for dev in raw_devices:
            dev_id = dev["device_id"]
            profile = dev.get("profile") or {}
            dtype = str(profile.get("device_type") or "unknown")
            display_name = str(profile.get("display_name") or dev_id)
            last_recv = _parse_iso_utc(dev.get("last_received_at"))
            age_s = round(max(0.0, (now - last_recv).total_seconds()), 1) if last_recv else None

            state_obj: dict[str, Any] = {}
            try:
                state_obj = json.loads(dev.get("last_state_json") or "{}")
            except (ValueError, TypeError):
                state_obj = {}

            latest_m = self.db.one(
                "SELECT power_w, relay_on, measured_at, received_at FROM measurements WHERE device_id=? "
                "ORDER BY received_at DESC LIMIT 1",
                (dev_id,),
            )
            m_time = _parse_iso_utc((latest_m or {}).get("received_at"))
            if "relay_on" in state_obj and last_recv and (not m_time or last_recv >= m_time):
                relay_on = bool(state_obj["relay_on"])
            elif latest_m is not None:
                relay_on = bool(latest_m["relay_on"])
            else:
                relay_on = None

            conn_str = str(state_obj.get("connection") or "").lower()
            is_stale = age_s is None or age_s > STALE_SAMPLE_SECONDS
            is_offline = (
                "offline" in conn_str
                or "disconnect" in conn_str
                or not bool(dev.get("online"))
                or (age_s is not None and age_s > STALE_SAMPLE_SECONDS)
            )
            enriched.append({
                "device_id": dev_id,
                "display_name": display_name,
                "device_type": dtype,
                "device_type_vi": DEVICE_TYPE_VI.get(dtype, dtype),
                "is_simulation": dtype == "simulation",
                "sample_count": counts.get(dev_id, 0),
                "last_received_at": dev.get("last_received_at"),
                "last_received_at_vn": _fmt_vn_dt(last_recv, now) if last_recv else None,
                "age_seconds": age_s,
                "is_stale": is_stale,
                "online_status": "online" if (age_s is not None and age_s <= LIVE_ONLINE_SECONDS and not is_offline) else "offline",
                "confirmed_relay_on": relay_on,
                "auto_trip_latched": bool(state_obj.get("auto_trip_latched", False)),
                "connection_detail": state_obj.get("connection") or None,
            })
        return enriched

    def tool_list_devices(self) -> dict[str, Any]:
        devices = self._enriched_devices()
        return {
            "count": len(devices),
            "devices": devices,
            "timezone": "Asia/Ho_Chi_Minh (UTC+7)",
        }

    def tool_get_latest_measurement(self, device_id: str | None = None) -> dict[str, Any]:
        now = self._now()
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}

        dev_id = str(device_id or "").strip() or None
        if dev_id and dev_id not in by_id:
            return {"found": False, "error": f"Không tìm thấy thiết bị '{dev_id}'."}

        if dev_id:
            row = self.db.one(
                "SELECT * FROM measurements WHERE device_id=? "
                "ORDER BY COALESCE(NULLIF(measured_at,''), received_at) DESC, id DESC LIMIT 1",
                (dev_id,),
            )
        else:
            row = self.db.one(
                "SELECT * FROM measurements "
                "ORDER BY COALESCE(NULLIF(measured_at,''), received_at) DESC, id DESC LIMIT 1"
            )

        target_dev = by_id.get(dev_id or (row["device_id"] if row else ""))
        if not row:
            return {
                "found": True,
                "has_data": False,
                "device_id": dev_id,
                "display_name": target_dev["display_name"] if target_dev else None,
                "device_offline": target_dev["online_status"] != "online" if target_dev else True,
                "message": "Chưa có mẫu đo nào được ghi nhận.",
            }

        ts_raw = (row.get("measured_at") or "").strip() or row.get("received_at")
        sample_dt = _parse_iso_utc(ts_raw) or _parse_iso_utc(row.get("received_at"))
        recv_dt = _parse_iso_utc(row.get("received_at"))
        age_seconds = round(max(0.0, (now - (recv_dt or sample_dt or now)).total_seconds()), 1)
        is_stale = age_seconds > STALE_SAMPLE_SECONDS
        device_offline = bool(target_dev and target_dev["online_status"] != "online") or is_stale

        relay_on = (
            target_dev["confirmed_relay_on"]
            if target_dev and target_dev["confirmed_relay_on"] is not None
            else bool(row.get("relay_on"))
        )
        return {
            "found": True,
            "has_data": True,
            "device_id": row["device_id"],
            "display_name": target_dev["display_name"] if target_dev else row["device_id"],
            "device_type_vi": target_dev["device_type_vi"] if target_dev else "thiết bị",
            "power_w": round(float(row["power_w"]), 2),
            "voltage_v": round(float(row["voltage_v"]), 2),
            "current_a": round(float(row["current_a"]), 3),
            "pf": round(float(row["pf"]), 3),
            "meter_cumulative_energy_kwh": round(float(row["energy_kwh"]), 4),
            "confirmed_relay_on": relay_on,
            "relay_state": "ON" if relay_on else "OFF",
            "auto_trip_latched": bool(target_dev and target_dev["auto_trip_latched"]),
            "measured_at": ts_raw,
            "received_at": row.get("received_at"),
            "timestamp_vn": _fmt_vn_dt(sample_dt, now),
            "received_at_vn": _fmt_vn_dt(recv_dt, now),
            "age_seconds": age_seconds,
            "is_stale": is_stale,
            "device_offline": device_offline,
            "is_backfill": bool(row.get("is_backfill")),
            "ai_score": row.get("ai_score"),
        }

    def _resolve_period_window(
        self,
        period: str,
        date_str: str | None = None,
        month_str: str | None = None,
    ) -> dict[str, Any]:
        now_utc = self._now()
        now_vn = now_utc.astimezone(VN_TZ)
        today_start = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
        p = str(period or "today").strip().lower()

        if p == "date" and date_str and re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_str):
            y, m, d = map(int, date_str.split("-"))
            start_vn = datetime(y, m, d, 0, 0, 0, tzinfo=VN_TZ)
            end_vn = start_vn + timedelta(days=1) - timedelta(microseconds=1)
            if start_vn.date() == now_vn.date():
                end_vn = now_vn
            label = f"ngày {d:02d}/{m:02d}/{y}"
        elif p == "month" and month_str and re.fullmatch(r"\d{4}-\d{2}", month_str):
            y, m = map(int, month_str.split("-"))
            start_vn = datetime(y, m, 1, 0, 0, 0, tzinfo=VN_TZ)
            next_m = datetime(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1, tzinfo=VN_TZ)
            end_vn = next_m - timedelta(microseconds=1)
            if y == now_vn.year and m == now_vn.month:
                end_vn = now_vn
            label = f"tháng {m:02d}/{y}"
        elif p == "yesterday":
            start_vn = today_start - timedelta(days=1)
            end_vn = today_start - timedelta(microseconds=1)
            label = f"hôm qua ({start_vn.strftime('%d/%m/%Y')})"
        elif p == "yesterday_same_time":
            start_vn = today_start - timedelta(days=1)
            elapsed = now_vn - today_start
            end_vn = start_vn + elapsed
            label = f"hôm qua tính đến {end_vn.strftime('%H:%M')}"
        elif p == "this_week":
            start_vn = today_start - timedelta(days=today_start.weekday())
            end_vn = now_vn
            label = f"tuần này (từ {start_vn.strftime('%d/%m')} đến nay)"
        elif p == "last_week":
            this_mon = today_start - timedelta(days=today_start.weekday())
            start_vn = this_mon - timedelta(days=7)
            end_vn = this_mon - timedelta(microseconds=1)
            label = f"tuần trước ({start_vn.strftime('%d/%m')}–{end_vn.strftime('%d/%m/%Y')})"
        elif p == "this_month":
            start_vn = today_start.replace(day=1)
            end_vn = now_vn
            label = f"tháng {now_vn.strftime('%m/%Y')}"
        elif p == "last_month":
            first_this = today_start.replace(day=1)
            end_vn = first_this - timedelta(microseconds=1)
            start_vn = end_vn.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            label = f"tháng {start_vn.strftime('%m/%Y')}"
        else:
            p = "today"
            start_vn = today_start
            end_vn = now_vn
            label = f"hôm nay ({now_vn.strftime('%d/%m/%Y')})"

        return {
            "period": p,
            "label": label,
            "start_vn": start_vn,
            "end_vn": end_vn,
            "start_utc": start_vn.astimezone(timezone.utc),
            "end_utc": end_vn.astimezone(timezone.utc),
            "duration_seconds": max(0.0, (end_vn - start_vn).total_seconds()),
        }

    def _query_window_consumption(
        self,
        start_utc: datetime,
        end_utc: datetime,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        # Broad SQL filter (+/- 1 day) then exact aware datetime comparison in Python
        sql_start = (start_utc - timedelta(days=1)).isoformat()
        sql_end = (end_utc + timedelta(days=1)).isoformat()
        if device_id:
            rows = self.db.rows(
                """
                SELECT power_w, energy_kwh, measured_at, received_at
                FROM measurements
                WHERE device_id=?
                  AND COALESCE(NULLIF(measured_at,''), received_at) >= ?
                  AND COALESCE(NULLIF(measured_at,''), received_at) <= ?
                ORDER BY COALESCE(NULLIF(measured_at,''), received_at) ASC
                """,
                (device_id, sql_start, sql_end),
            )
        else:
            rows = self.db.rows(
                """
                SELECT power_w, energy_kwh, measured_at, received_at
                FROM measurements
                WHERE COALESCE(NULLIF(measured_at,''), received_at) >= ?
                  AND COALESCE(NULLIF(measured_at,''), received_at) <= ?
                ORDER BY COALESCE(NULLIF(measured_at,''), received_at) ASC
                """,
                (sql_start, sql_end),
            )

        matched_watts = 0.0
        sample_count = 0
        first_dt: datetime | None = None
        last_dt: datetime | None = None
        last_cumulative: float | None = None
        max_power: float | None = None

        for row in rows:
            ts = _parse_iso_utc((row.get("measured_at") or "").strip() or row.get("received_at"))
            if ts is None:
                continue
            if start_utc <= ts <= end_utc:
                pw = float(row["power_w"] or 0.0)
                matched_watts += pw
                sample_count += 1
                if first_dt is None:
                    first_dt = ts
                last_dt = ts
                last_cumulative = float(row["energy_kwh"] or 0.0)
                if max_power is None or pw > max_power:
                    max_power = pw

        energy_kwh = round(matched_watts * self.sample_period_seconds / 3600000.0, 6)
        cost_vnd = round(energy_kwh * self.electricity_price_vnd_per_kwh)
        return {
            "has_data": sample_count > 0,
            "sample_count": sample_count,
            "period_consumption_kwh": energy_kwh if sample_count > 0 else None,
            "estimated_cost_vnd": cost_vnd if sample_count > 0 else None,
            "unit_price_vnd_per_kwh": self.electricity_price_vnd_per_kwh,
            "meter_cumulative_energy_kwh": round(last_cumulative, 4) if last_cumulative is not None else None,
            "peak_power_w": round(max_power, 2) if max_power is not None else None,
            "first_sample_vn": _fmt_vn_dt(first_dt, self._now()) if first_dt else None,
            "last_sample_vn": _fmt_vn_dt(last_dt, self._now()) if last_dt else None,
        }

    def tool_get_energy_and_cost(
        self,
        period: str = "today",
        device_id: str | None = None,
        date_str: str | None = None,
        month_str: str | None = None,
        compare_period: str | None = None,
    ) -> dict[str, Any]:
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}
        dev_id = str(device_id or "").strip() or None
        if dev_id and dev_id not in by_id:
            return {"found": False, "error": f"Không tìm thấy thiết bị '{dev_id}'."}

        win = self._resolve_period_window(period, date_str, month_str)
        stats = self._query_window_consumption(win["start_utc"], win["end_utc"], dev_id)
        latest_all = self.tool_get_latest_measurement(dev_id)

        result: dict[str, Any] = {
            "found": True,
            "device_id": dev_id,
            "display_name": by_id[dev_id]["display_name"] if dev_id else "tất cả thiết bị",
            "period": win["period"],
            "period_label": win["label"],
            "timezone": "Asia/Ho_Chi_Minh (UTC+7)",
            "window_start_vn": win["start_vn"].strftime("%H:%M %d/%m/%Y"),
            "window_end_vn": win["end_vn"].strftime("%H:%M %d/%m/%Y"),
            **stats,
            "latest_meter_cumulative_kwh": latest_all.get("meter_cumulative_energy_kwh"),
            "latest_sample_vn": latest_all.get("timestamp_vn"),
            "formula_note": f"Tính tiêu thụ trong kỳ bằng tổng công suất mẫu × {self.sample_period_seconds:g}s / 3.600.000 × đơn giá {self.electricity_price_vnd_per_kwh:,.0f} VND/kWh; tách biệt với chỉ số tích lũy trên đồng hồ PZEM.",
        }

        if compare_period:
            cmp_key = str(compare_period).strip().lower()
            if win["period"] == "today" and cmp_key == "yesterday":
                # Auto-upgrade intraday today-vs-yesterday comparison to equivalent elapsed window
                cmp_key = "yesterday_same_time"
            cmp_win = self._resolve_period_window(cmp_key)
            cmp_stats = self._query_window_consumption(cmp_win["start_utc"], cmp_win["end_utc"], dev_id)
            same_span = abs(win["duration_seconds"] - cmp_win["duration_seconds"]) <= 120
            delta_kwh = None
            delta_vnd = None
            if stats["has_data"] and cmp_stats["has_data"]:
                delta_kwh = round((stats["period_consumption_kwh"] or 0.0) - (cmp_stats["period_consumption_kwh"] or 0.0), 6)
                delta_vnd = (stats["estimated_cost_vnd"] or 0) - (cmp_stats["estimated_cost_vnd"] or 0)
            result["comparison"] = {
                "period": cmp_win["period"],
                "period_label": cmp_win["label"],
                "window_start_vn": cmp_win["start_vn"].strftime("%H:%M %d/%m/%Y"),
                "window_end_vn": cmp_win["end_vn"].strftime("%H:%M %d/%m/%Y"),
                "same_elapsed_window": same_span,
                **cmp_stats,
                "delta_kwh": delta_kwh,
                "delta_vnd": delta_vnd,
            }
        return result

    def tool_get_alerts(
        self,
        device_id: str | None = None,
        period: str = "all",
        alert_type: str = "all",
        limit: int = 10,
    ) -> dict[str, Any]:
        now = self._now()
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}
        dev_id = str(device_id or "").strip() or None
        if dev_id and dev_id not in by_id:
            return {"found": False, "error": f"Không tìm thấy thiết bị '{dev_id}'."}

        safe_limit = max(1, min(20, int(limit or 10)))
        a_type = str(alert_type or "all").strip().lower()
        if a_type not in {"all", "ai_anomaly", "threshold", "auto_trip"}:
            a_type = "all"

        clauses: list[str] = []
        params: list[Any] = []
        if dev_id:
            clauses.append("a.device_id=?")
            params.append(dev_id)
        if a_type != "all":
            clauses.append("a.alert_type=?")
            params.append(a_type)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        rows = self.db.rows(
            f"""
            SELECT a.*, CASE WHEN r.alert_id IS NULL THEN 0 ELSE 1 END AS read
            FROM alerts a LEFT JOIN alert_reads r ON r.alert_id=a.alert_id
            {where}
            ORDER BY a.id DESC
            LIMIT 100
            """,
            tuple(params),
        )

        win = None
        if period and str(period).strip().lower() != "all":
            win = self._resolve_period_window(period)
            filtered = []
            for row in rows:
                ts = _parse_iso_utc((row.get("measured_at") or "").strip() or row.get("created_at"))
                if ts and win["start_utc"] <= ts <= win["end_utc"]:
                    filtered.append(row)
            rows = filtered

        counts_by_type = {"ai_anomaly": 0, "threshold": 0, "auto_trip": 0}
        unread_total = 0
        items: list[dict[str, Any]] = []
        for row in rows:
            t = row.get("alert_type") or ""
            if t in counts_by_type:
                counts_by_type[t] += 1
            if not row.get("read"):
                unread_total += 1
            if len(items) < safe_limit:
                ts = _parse_iso_utc((row.get("measured_at") or "").strip() or row.get("created_at"))
                details: dict[str, Any] = {}
                try:
                    details = json.loads(row.get("details_json") or "{}")
                except (ValueError, TypeError):
                    details = {}
                items.append({
                    "alert_id": row["alert_id"],
                    "device_id": row["device_id"],
                    "display_name": by_id.get(row["device_id"], {}).get("display_name", row["device_id"]),
                    "alert_type": t,
                    "alert_type_vi": ALERT_TYPE_VI.get(t, t),
                    "severity": row.get("severity"),
                    "message": row.get("message"),
                    "read": bool(row.get("read")),
                    "historical": bool(row.get("historical")),
                    "timestamp_vn": _fmt_vn_dt(ts, now),
                    "details": details,
                })

        # Evidence snapshot around the latest alert (or latest device metrics) for anomaly explanation
        evidence: dict[str, Any] | None = None
        evidence_dev = dev_id or (items[0]["device_id"] if items else None)
        if evidence_dev:
            recent_samples = self.db.rows(
                """
                SELECT power_w, current_a, voltage_v, pf, relay_on, ai_score, COALESCE(NULLIF(measured_at,''), received_at) AS ts
                FROM measurements WHERE device_id=?
                ORDER BY COALESCE(NULLIF(measured_at,''), received_at) DESC LIMIT 20
                """,
                (evidence_dev,),
            )
            if recent_samples:
                powers = [float(r["power_w"]) for r in recent_samples]
                currents = [float(r["current_a"]) for r in recent_samples]
                pfs = [float(r["pf"]) for r in recent_samples]
                evidence = {
                    "device_id": evidence_dev,
                    "recent_sample_count": len(recent_samples),
                    "latest_power_w": round(powers[0], 2),
                    "max_power_w": round(max(powers), 2),
                    "avg_power_w": round(sum(powers) / len(powers), 2),
                    "max_current_a": round(max(currents), 2),
                    "min_pf": round(min(pfs), 2),
                    "latest_ai_score": recent_samples[0].get("ai_score"),
                    "has_direct_threshold_or_trip_evidence": counts_by_type["threshold"] > 0 or counts_by_type["auto_trip"] > 0,
                }

        return {
            "found": True,
            "device_id": dev_id,
            "display_name": by_id[dev_id]["display_name"] if dev_id else "tất cả thiết bị",
            "period_label": win["label"] if win else "toàn bộ lịch sử",
            "total_matching": len(rows),
            "unread_count": unread_total,
            "counts_by_type": counts_by_type,
            "items": items,
            "measurement_evidence": evidence,
        }

    def tool_get_schedules_and_rules(self, device_id: str | None = None) -> dict[str, Any]:
        now = self._now()
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}
        dev_id = str(device_id or "").strip() or None
        if dev_id and dev_id not in by_id:
            return {"found": False, "error": f"Không tìm thấy thiết bị '{dev_id}'."}

        rules = self.db.list_recurring_rules(dev_id or "")
        one_shots = self.db.list_schedules(dev_id or "")

        formatted_rules = []
        for r in rules:
            days = [int(d) for d in str(r.get("weekdays") or "").split(",") if d.strip().isdigit()]
            next_dt = _parse_iso_utc(r.get("next_run_at"))
            formatted_rules.append({
                "id": r["id"],
                "device_id": r["device_id"],
                "display_name": by_id.get(r["device_id"], {}).get("display_name", r["device_id"]),
                "name": r["name"],
                "action": r["action"],
                "local_time": r["local_time"],
                "weekdays": days,
                "weekdays_vi": _weekdays_text_vi(days),
                "timezone": r.get("timezone") or "Asia/Ho_Chi_Minh",
                "enabled": bool(r.get("enabled")),
                "next_run_at_vn": _fmt_vn_dt(next_dt, now) if (r.get("enabled") and next_dt) else None,
                "last_status": r.get("last_status"),
            })

        formatted_one_shots = []
        for s in one_shots:
            if s.get("status") not in {"pending", "sent_waiting_ack"}:
                continue
            run_dt = _parse_iso_utc(s.get("run_at"))
            formatted_one_shots.append({
                "id": s["id"],
                "device_id": s["device_id"],
                "display_name": by_id.get(s["device_id"], {}).get("display_name", s["device_id"]),
                "action": s["action"],
                "run_at_vn": _fmt_vn_dt(run_dt, now),
                "status": s["status"],
            })

        return {
            "found": True,
            "device_id": dev_id,
            "display_name": by_id[dev_id]["display_name"] if dev_id else "tất cả thiết bị",
            "recurring_rules": formatted_rules,
            "one_shot_schedules": formatted_one_shots,
            "timezone": "Asia/Ho_Chi_Minh (UTC+7)",
        }

    def _tool_propose_relay(self, session: ChatSession, args: dict[str, Any]) -> tuple[dict[str, Any], ActionDraft | None]:
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}
        dev_id = str(args.get("device_id") or "").strip()
        if not dev_id or dev_id.lower() == "all":
            return {"ok": False, "error": "Phải chỉ định đúng 1 thiết bị cụ thể; không hỗ trợ điều khiển hàng loạt 'tất cả thiết bị'."}, None
        if dev_id not in by_id:
            return {"ok": False, "error": f"Thiết bị '{dev_id}' không tồn tại."}, None
        relay_on = args.get("relay_on")
        if type(relay_on) is not bool:
            return {"ok": False, "error": "relay_on phải là boolean (true/false)."}, None

        dev = by_id[dev_id]
        draft = self._create_draft(
            session.session_id,
            "relay",
            {
                "type": "relay",
                "device_id": dev_id,
                "display_name": dev["display_name"],
                "relay_on": relay_on,
                "auto_trip_latched": dev["auto_trip_latched"],
                "web_control_enabled": self._is_web_control_enabled(),
                "reason": str(args.get("reason") or "")[:160],
            },
        )
        session.context["device_id"] = dev_id
        session.context["device_name"] = dev["display_name"]
        session.context["topic"] = "relay"
        return {
            "ok": True,
            "executed": False,
            "requires_ui_confirmation": True,
            "draft": draft.to_public(),
            "web_control_enabled": self._is_web_control_enabled(),
            "auto_trip_latched": dev["auto_trip_latched"],
            "note": "Chưa gửi lệnh MQTT. Hãy yêu cầu người dùng bấm nút xác nhận trên thẻ.",
        }, draft

    def _tool_propose_recurring_schedule(self, session: ChatSession, args: dict[str, Any]) -> tuple[dict[str, Any], ActionDraft | None]:
        devices = self._enriched_devices()
        by_id = {d["device_id"]: d for d in devices}
        dev_id = str(args.get("device_id") or "").strip()
        if not dev_id or dev_id.lower() == "all":
            return {"ok": False, "error": "Phải chỉ định đúng 1 thiết bị cụ thể; không hỗ trợ tạo lịch hàng loạt."}, None
        if dev_id not in by_id:
            return {"ok": False, "error": f"Thiết bị '{dev_id}' không tồn tại."}, None

        name = str(args.get("name") or "").strip()[:80]
        on_time = str(args.get("on_time") or "").strip()
        off_time = str(args.get("off_time") or "").strip()
        raw_days = args.get("weekdays")
        if not name:
            name = f"{by_id[dev_id]['display_name']} tự động"
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", on_time) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", off_time):
            return {"ok": False, "error": "on_time và off_time phải theo định dạng 24 giờ HH:mm."}, None
        if on_time == off_time:
            return {"ok": False, "error": "Giờ bật và giờ tắt không được trùng nhau."}, None
        if not isinstance(raw_days, list) or not raw_days:
            return {"ok": False, "error": "Cần chọn ít nhất một thứ trong tuần (0..6)."}, None
        try:
            days = sorted({int(d) for d in raw_days if 0 <= int(d) <= 6})
        except (TypeError, ValueError):
            return {"ok": False, "error": "weekdays phải chứa số nguyên 0..6."}, None
        if not days:
            return {"ok": False, "error": "weekdays không hợp lệ."}, None

        dev = by_id[dev_id]
        draft = self._create_draft(
            session.session_id,
            "recurring_schedule",
            {
                "type": "recurring_schedule",
                "device_id": dev_id,
                "display_name": dev["display_name"],
                "name": name,
                "on_time": on_time,
                "off_time": off_time,
                "weekdays": days,
                "weekdays_vi": _weekdays_text_vi(days),
                "timezone": "Asia/Ho_Chi_Minh",
                "timezone_label": "Giờ Việt Nam (UTC+7)",
                "web_control_enabled": self._is_web_control_enabled(),
            },
        )
        session.context["device_id"] = dev_id
        session.context["device_name"] = dev["display_name"]
        session.context["topic"] = "recurring_schedule"
        return {
            "ok": True,
            "saved": False,
            "requires_ui_confirmation": True,
            "draft": draft.to_public(),
            "note": "Chưa lưu vào SQLite. Hãy mời người dùng kiểm tra, sửa nếu cần và bấm Lưu lịch trên thẻ xem trước.",
        }, draft

    def _dispatch_tool(
        self,
        name: str,
        args: dict[str, Any],
        session: ChatSession,
    ) -> tuple[dict[str, Any], ActionDraft | None]:
        if name not in ALLOWED_TOOLS:
            return {"ok": False, "error": f"Công cụ '{name}' không nằm trong danh sách cho phép."}, None
        safe_args = args if isinstance(args, dict) else {}
        if name == "list_devices":
            return self.tool_list_devices(), None
        if name == "get_latest_measurement":
            return self.tool_get_latest_measurement(safe_args.get("device_id")), None
        if name == "get_energy_and_cost":
            return self.tool_get_energy_and_cost(
                period=str(safe_args.get("period") or "today"),
                device_id=safe_args.get("device_id"),
                date_str=safe_args.get("date_str"),
                month_str=safe_args.get("month_str"),
                compare_period=safe_args.get("compare_period"),
            ), None
        if name == "get_alerts":
            return self.tool_get_alerts(
                device_id=safe_args.get("device_id"),
                period=str(safe_args.get("period") or "all"),
                alert_type=str(safe_args.get("alert_type") or "all"),
                limit=int(safe_args.get("limit") or 10),
            ), None
        if name == "get_schedules_and_rules":
            return self.tool_get_schedules_and_rules(safe_args.get("device_id")), None
        if name == "propose_relay_command":
            return self._tool_propose_relay(session, safe_args)
        if name == "propose_recurring_schedule":
            return self._tool_propose_recurring_schedule(session, safe_args)
        return {"ok": False, "error": "Không hỗ trợ công cụ này."}, None

    # ------------------------------------------------------------------
    # Device Matching & Natural Language Parsing (Shared + Local Fallback)
    # ------------------------------------------------------------------
    @staticmethod
    def _has(text: str, *words: str) -> bool:
        return any(word in text for word in words)

    @staticmethod
    def _word(text: str, *words: str) -> bool:
        return any(re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) for word in words)

    def _match_devices_in_text(self, message: str, devices: list[dict[str, Any]]) -> dict[str, Any]:
        plain = _plain(message)
        if self._has(plain, "tat ca thiet bi", "toan bo thiet bi", "ca nha", "toan he thong"):
            return {"status": "explicit_all", "device": None, "candidates": [], "explicit": True}

        # 1. Exact device_id or full display_name match
        exact_matches: list[dict[str, Any]] = []
        for dev in devices:
            did_plain = _plain(dev["device_id"])
            name_plain = _plain(dev["display_name"])
            if did_plain and did_plain in plain:
                exact_matches.append(dev)
            elif name_plain and len(name_plain) >= 3 and re.search(rf"(?<!\w){re.escape(name_plain)}(?!\w)", plain):
                exact_matches.append(dev)
        if len(exact_matches) == 1:
            return {"status": "matched", "device": exact_matches[0], "candidates": exact_matches, "explicit": True}
        if len(exact_matches) > 1:
            return {"status": "ambiguous", "device": None, "candidates": exact_matches, "explicit": True}

        # 2. Match by appliance type keyword or distinctive tokens in display_name
        type_matches: list[dict[str, Any]] = []
        matched_keyword = ""
        for dtype, aliases in DEVICE_TYPE_SYNONYMS.items():
            for alias in aliases:
                if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", plain):
                    matched_keyword = alias
                    for dev in devices:
                        name_plain = _plain(dev["display_name"])
                        if dev["device_type"] == dtype or re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", name_plain):
                            if dev not in type_matches:
                                type_matches.append(dev)
                    break
            if type_matches:
                break

        if len(type_matches) == 1:
            return {"status": "matched", "device": type_matches[0], "candidates": type_matches, "explicit": True}
        if len(type_matches) > 1:
            # Narrow down by any extra distinguishing words in display_name (e.g. "phòng khách" vs "phòng ngủ")
            scored: list[tuple[int, dict[str, Any]]] = []
            for dev in type_matches:
                tokens = [t for t in re.findall(r"\w+", _plain(dev["display_name"])) if len(t) >= 2 and t != matched_keyword]
                hits = sum(1 for tok in tokens if re.search(rf"(?<!\w){re.escape(tok)}(?!\w)", plain))
                scored.append((hits, dev))
            best_score = max(s for s, _ in scored)
            if best_score > 0:
                best = [dev for s, dev in scored if s == best_score]
                if len(best) == 1:
                    return {"status": "matched", "device": best[0], "candidates": best, "explicit": True}
                return {"status": "ambiguous", "device": None, "candidates": best, "explicit": True, "keyword": matched_keyword}
            return {"status": "ambiguous", "device": None, "candidates": type_matches, "explicit": True, "keyword": matched_keyword}

        # Check if user explicitly named an appliance type that doesn't exist at all (e.g. "quạt" when no fan exists)
        for dtype, aliases in DEVICE_TYPE_SYNONYMS.items():
            if dtype == "simulation":
                continue
            for alias in aliases:
                if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", plain):
                    return {"status": "not_found", "device": None, "candidates": [], "explicit": True, "keyword": DEVICE_TYPE_VI.get(dtype, alias)}

        return {"status": "none", "device": None, "candidates": [], "explicit": False}

    def _resolve_target_device(
        self,
        message: str,
        session: ChatSession,
        ui_device_id: str | None,
        devices: list[dict[str, Any]],
    ) -> dict[str, Any]:
        match = self._match_devices_in_text(message, devices)
        if match["status"] in {"matched", "ambiguous", "not_found", "explicit_all"}:
            return match

        by_id = {d["device_id"]: d for d in devices}
        # Inherit from session context first (preserves multi-turn topic continuity)
        sess_dev_id = session.context.get("device_id")
        if sess_dev_id and sess_dev_id in by_id:
            return {"status": "matched", "device": by_id[sess_dev_id], "candidates": [by_id[sess_dev_id]], "explicit": False, "source": "session"}

        # Then fall back to UI dropdown selection if a specific device is selected (NOT "Tất cả thiết bị" = "")
        ui_id = str(ui_device_id or "").strip()
        if ui_id and ui_id in by_id:
            return {"status": "matched", "device": by_id[ui_id], "candidates": [by_id[ui_id]], "explicit": False, "source": "ui"}

        return {"status": "none", "device": None, "candidates": [], "explicit": False, "source": "all"}

    @staticmethod
    def _extract_period(message: str) -> tuple[str | None, str | None, str | None, str | None]:
        """Return (period, date_str, month_str, compare_period)."""
        plain = _plain(message)
        compare = None
        if any(k in plain for k in ("so voi hom qua", "so voi ngay hom qua", "hon hom qua", "it hon hom qua")):
            compare = "yesterday_same_time"
        elif any(k in plain for k in ("so voi tuan truoc", "hon tuan truoc")):
            compare = "last_week"
        elif any(k in plain for k in ("so voi thang truoc", "hon thang truoc")):
            compare = "last_month"

        # Specific date dd/mm/yyyy or yyyy-mm-dd
        dm = re.search(r"(?<!\d)(\d{1,2})[/-](\d{1,2})[/-](\d{4})(?!\d)", plain)
        if dm:
            d, m, y = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
            if 1 <= m <= 12 and 1 <= d <= 31:
                return "date", f"{y:04d}-{m:02d}-{d:02d}", None, compare
        iso_m = re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)", plain)
        if iso_m:
            return "date", f"{iso_m.group(1)}-{iso_m.group(2)}-{iso_m.group(3)}", None, compare

        # Specific month mm/yyyy or "thang 11/2026"
        mm = re.search(r"(?:thang\s+)?(\d{1,2})[/-](\d{4})(?!\d)", plain)
        if mm:
            m, y = int(mm.group(1)), int(mm.group(2))
            if 1 <= m <= 12:
                return "month", None, f"{y:04d}-{m:02d}", compare

        if any(k in plain for k in ("hom qua", "ngay qua", "yesterday")):
            return "yesterday", None, None, compare
        if any(k in plain for k in ("hom nay", "ngay nay", "today")):
            return "today", None, None, compare
        if any(k in plain for k in ("tuan truoc", "last week")):
            return "last_week", None, None, compare
        if any(k in plain for k in ("tuan nay", "this week")):
            return "this_week", None, None, compare
        if any(k in plain for k in ("thang truoc", "last month")):
            return "last_month", None, None, compare
        if any(k in plain for k in ("thang nay", "this month")):
            return "this_month", None, None, compare
        return None, None, None, compare

    @staticmethod
    def _parse_single_time_expression(expr: str) -> tuple[str | None, bool, int | None]:
        """Parse Vietnamese time phrase -> (HH:mm or None, is_ambiguous_ampm, raw_hour)."""
        text = _plain(expr).strip()
        # 24-hour explicit format like 19:30 or 07:00
        m24 = re.search(r"\b([01]?\d|2[0-3])\s*:\s*([0-5]\d)\b", text)
        if m24:
            h, mi = int(m24.group(1)), int(m24.group(2))
            if "toi" in text or "dem" in text or "pm" in text or ("chieu" in text and h < 12):
                if 1 <= h <= 11:
                    h += 12
                elif h == 12 and "dem" in text:
                    h = 0
            elif "sang" in text or "am" in text:
                if h == 12:
                    h = 0
            return f"{h:02d}:{mi:02d}", False, h

        # Vietnamese spoken format: "7 gio toi", "7h30 toi", "10 gio 15 phut dem", "7 gio ruoi sang", "7 gio"
        m = re.search(
            r"\b(\d{1,2})\s*(?:gio|h)\s*(?:(ruoi)|(\d{1,2})\s*(?:phut)?)?\s*(sang|trua|chieu|toi|dem|khuya|am|pm)?\b",
            text,
        )
        if not m:
            return None, False, None
        h = int(m.group(1))
        mi = 30 if m.group(2) else (int(m.group(3)) if m.group(3) else 0)
        period = (m.group(4) or "").strip()
        if h > 23 or mi > 59:
            return None, False, None

        # Explicit 24h hours (0 or 13..23) are never ambiguous
        if h == 0 or h >= 13:
            return f"{h:02d}:{mi:02d}", False, h

        if period in {"toi", "chieu", "pm"}:
            if h < 12:
                h += 12
            return f"{h:02d}:{mi:02d}", False, h
        if period in {"dem", "khuya"}:
            if h == 12:
                h = 0
            elif 6 <= h <= 11:
                h += 12
            return f"{h:02d}:{mi:02d}", False, h
        if period in {"sang", "am"}:
            if h == 12:
                h = 0
            return f"{h:02d}:{mi:02d}", False, h
        if period == "trua":
            if 1 <= h <= 3:
                h += 12
            return f"{h:02d}:{mi:02d}", False, h

        # Hour 1..12 with no period qualifier ("lúc 7 giờ") -> AMBIGUOUS!
        return None, True, h

    @staticmethod
    def _parse_weekdays_vi(message: str) -> list[int]:
        plain = _plain(message)
        if any(k in plain for k in ("hang ngay", "moi ngay", "tat ca cac ngay", "ca tuan")):
            return [0, 1, 2, 3, 4, 5, 6]
        if "cuoi tuan" in plain:
            return [5, 6]
        if any(k in plain for k in ("ngay trong tuan", "ngay lam viec")):
            return [0, 1, 2, 3, 4]

        day_token_map = {
            "2": 0, "hai": 0, "t2": 0,
            "3": 1, "ba": 1, "t3": 1,
            "4": 2, "tu": 2, "bon": 2, "t4": 2,
            "5": 3, "nam": 3, "t5": 3,
            "6": 4, "sau": 4, "t6": 4,
            "7": 5, "bay": 5, "t7": 5,
            "cn": 6, "chu nhat": 6,
        }

        # Range: "tu thu hai toi thu sau", "tu t2 den t6"
        range_re = re.search(
            r"(?:tu\s+)?(?:thu\s+)?(hai|ba|tu|bon|nam|sau|bay|chu nhat|t[2-7]|cn|[2-7])\s*(?:toi|den|-)\s*(?:thu\s+)?(hai|ba|tu|bon|nam|sau|bay|chu nhat|t[2-7]|cn|[2-7])",
            plain,
        )
        if range_re:
            start = day_token_map.get(range_re.group(1))
            end = day_token_map.get(range_re.group(2))
            if start is not None and end is not None:
                if start <= end:
                    return list(range(start, end + 1))
                return list(range(start, 7)) + list(range(0, end + 1))

        days: set[int] = set()
        for m in re.finditer(r"(?:thu\s+(hai|ba|tu|bon|nam|sau|bay|[2-7])|\b(t[2-7]|cn|chu nhat)\b)", plain):
            tok = m.group(1) or m.group(2)
            if tok in day_token_map:
                days.add(day_token_map[tok])
        return sorted(days) if days else [0, 1, 2, 3, 4, 5, 6]

    def _parse_schedule_request(self, message: str) -> dict[str, Any] | None:
        plain = _plain(message)
        has_time_cue = bool(re.search(r"\b\d{1,2}\s*(?:gio|h|:)", plain))
        wants_on = self._word(plain, "bat", "mo")
        wants_off = self._word(plain, "tat", "ngat")
        has_sched_cue = has_time_cue or self._has(plain, "dat lich", "tao lich", "kich ban", "hen gio", "tu thu", "hang ngay", "moi ngay")
        if not (has_sched_cue and (wants_on or wants_off)):
            return None
        # Distinguish "xem lịch bật/tắt" (read-only query) from creating a schedule
        if not has_time_cue and self._has(plain, "xem", "co lich", "lich nao", "danh sach", "dang luu", "bao nhieu lich"):
            return None

        on_seg = re.search(r"(?:bat|mo)[^,.!;]*?(?:luc\s+)?(\d{1,2}\s*(?:gio|h|:)[^,.!;]*)", plain)
        off_seg = re.search(r"(?:tat|ngat)[^,.!;]*?(?:luc\s+)?(\d{1,2}\s*(?:gio|h|:)[^,.!;]*)", plain)
        on_time, on_ambig, on_raw_h = self._parse_single_time_expression(on_seg.group(1)) if on_seg else (None, False, None)
        off_time, off_ambig, off_raw_h = self._parse_single_time_expression(off_seg.group(1)) if off_seg else (None, False, None)

        weekdays = self._parse_weekdays_vi(message)
        return {
            "wants_on": wants_on,
            "wants_off": wants_off,
            "on_time": on_time,
            "on_ambiguous": on_ambig,
            "on_raw_hour": on_raw_h,
            "off_time": off_time,
            "off_ambiguous": off_ambig,
            "off_raw_hour": off_raw_h,
            "weekdays": weekdays,
        }

    # ------------------------------------------------------------------
    # Gemini Function-Calling Engine
    # ------------------------------------------------------------------
    def _build_gemini_system_instruction(self, session: ChatSession, ui_device_id: str | None) -> str:
        now_vn = self._now().astimezone(VN_TZ)
        ctx = session.context
        pending = ctx.get("pending_clarification")
        pending_note = ""
        if pending:
            if pending.get("kind") == "relay_device":
                act = "bật" if pending.get("relay_on") else "tắt"
                pending_note = f"Ý định đang chờ chọn thiết bị: {act} tải (nếu lượt này người dùng chỉ nêu tên thiết bị như 'đèn', hãy gọi list_devices rồi propose_relay_command với relay_on={str(bool(pending.get('relay_on'))).lower()}).\n"
            elif pending.get("kind") == "schedule_device":
                pending_note = "Ý định đang chờ chọn thiết bị để tạo lịch bật/tắt (nếu người dùng nêu tên thiết bị, dùng thông tin giờ đã hỏi trước đó).\n"
            elif pending.get("kind") == "device_disambiguation":
                pending_note = f"Đang chờ người dùng chọn giữa các thiết bị trùng tên cho câu trước: '{pending.get('original_message', '')}'.\n"
        return (
            "Bạn là Trợ lý EnergyOS nói tiếng Việt tự nhiên, gần gũi, rõ ràng.\n"
            f"Thời gian hiện tại (giờ Việt Nam UTC+7): {now_vn.strftime('%H:%M ngày %d/%m/%Y')} ({WEEKDAY_NAMES_VI[now_vn.weekday()]}).\n"
            f"Ngữ cảnh phiên gần nhất: device_id={ctx.get('device_id') or 'chưa chọn'}, "
            f"device_name={ctx.get('device_name') or 'chưa chọn'}, topic={ctx.get('topic') or 'chưa có'}, "
            f"period={ctx.get('period') or 'chưa có'}. "
            f"Bộ chọn trên Dashboard hiện tại: {ui_device_id or 'Tất cả thiết bị'}.\n"
            f"{pending_note}\n"
            "QUY TẮC BẮT BUỘC:\n"
            "1. LUÔN gọi công cụ để đọc dữ liệu thật trước khi trả lời về số đo, điện năng, tiền điện, cảnh báo hoặc lịch. "
            "Nếu người dùng hỏi 'bây giờ' / 'hiện tại' / 'lần cuối cập nhật', luôn gọi get_latest_measurement mới nhất, KHÔNG dùng lại số đo từ lượt trước.\n"
            "2. Không tự bịa số liệu. Nếu has_data=false hoặc sample_count=0, nói rõ chưa có dữ liệu đo; chỉ nói 0 khi thực sự ghi nhận giá trị 0.\n"
            "3. Nếu mẫu cũ (is_stale=true), nói rõ 'Mẫu gần nhất lúc...' và nêu thiết bị offline nếu device_offline=true.\n"
            "4. Phân biệt điện năng tiêu thụ trong kỳ (period_consumption_kwh) với chỉ số tích lũy trên đồng hồ (meter_cumulative_energy_kwh). "
            "Khi so sánh hôm nay với hôm qua, dùng compare_period='yesterday_same_time' hoặc nói rõ nếu hai khoảng thời gian khác nhau.\n"
            "5. Khi giải thích bất thường, bám sát số đo và cảnh báo thật từ get_alerts; nếu chưa đủ bằng chứng để kết luận, nêu nguyên nhân dưới dạng khả năng.\n"
            "6. Nếu tên như 'quạt' khớp nhiều thiết bị trong list_devices, hỏi lại người dùng muốn chọn thiết bị nào trước khi truy vấn chi tiết hoặc đề xuất hành động. "
            "Nếu người dùng nói 'bật công tắc' / 'tắt công tắc' mà chưa nêu thiết bị, hỏi ngắn 'Bạn muốn bật/tắt thiết bị nào?'; ở lượt sau nếu họ trả lời tên thiết bị (ví dụ 'đèn'), dùng tên đó để gọi propose_relay_command ngay, KHÔNG lặp câu giới thiệu. "
            "Lựa chọn 'Tất cả thiết bị' KHÔNG được dùng cho lệnh điều khiển hay tạo lịch hàng loạt.\n"
            "7. Với yêu cầu bật/tắt relay: chỉ gọi propose_relay_command (KHÔNG tự khẳng định đã bật/tắt); nhắc người dùng xác nhận trên thẻ. "
            "Với câu nói như 'ừ', 'được', 'ok', KHÔNG gọi propose_relay_command lại mà nhắc người dùng bấm nút xác nhận trên thẻ.\n"
            "8. Với yêu cầu tạo lịch lặp lại: nếu giờ như '7 giờ' chưa rõ sáng hay tối, hỏi lại trước. Khi đủ 1 thiết bị, giờ bật, giờ tắt và ngày lặp, gọi propose_recurring_schedule và mời người dùng kiểm tra/sửa/lưu trên thẻ xem trước.\n"
            "9. Văn phong: trả lời ý chính trước, xưng 'mình' và gọi 'bạn' vừa phải, tránh lặp lời chào hay lặp câu giới thiệu, không đọc hàng loạt chỉ số không được hỏi, ưu tiên tên thiết bị dễ hiểu thay cho mã device_id. Tránh Markdown phức tạp và emoji."
        )

    def _call_gemini_http(self, body: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        if not self.gemini_api_key or not self.gemini_api_key.strip():
            return None, "missing_key"
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.gemini_model}:generateContent",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": self.gemini_api_key.strip(),
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=max(self.timeout, 15)) as response:
                return json.load(response), None
        except HTTPError as exc:
            code = getattr(exc, "code", 0)
            if code == 429:
                return None, "quota_exceeded"
            if code in (401, 403):
                return None, "auth_error"
            return None, f"http_{code}"
        except TimeoutError:
            return None, "timeout"
        except (OSError, URLError, ValueError):
            return None, "network_error"

    def _gemini_tool_conversation(
        self,
        message: str,
        session: ChatSession,
        ui_device_id: str | None,
    ) -> tuple[str | None, list[str], ActionDraft | None, str | None]:
        if not self.gemini_api_key or not self.gemini_api_key.strip():
            return None, [], None, "missing_key"

        contents: list[dict[str, Any]] = []
        for turn in session.history[-MAX_HISTORY_TURNS * 2 :]:
            role = "model" if turn["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": turn["text"]}]})
        contents.append({"role": "user", "parts": [{"text": message}]})

        system_instruction = {"parts": [{"text": self._build_gemini_system_instruction(session, ui_device_id)}]}
        tools = [{"functionDeclarations": GEMINI_TOOL_DECLARATIONS}]
        tools_used: list[str] = []
        created_draft: ActionDraft | None = None

        for _round in range(MAX_TOOL_ROUNDS):
            req_body = {
                "systemInstruction": system_instruction,
                "contents": contents,
                "tools": tools,
                "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}},
                "generationConfig": {"maxOutputTokens": 550, "temperature": 0.2},
            }
            data, err = self._call_gemini_http(req_body)
            if err or not data:
                return None, tools_used, created_draft, err or "api_error"

            candidates = data.get("candidates") or []
            if not candidates:
                return None, tools_used, created_draft, "empty_response"

            content = candidates[0].get("content") or {}
            parts = content.get("parts") or []
            function_calls = [p["functionCall"] for p in parts if isinstance(p, dict) and "functionCall" in p]

            if not function_calls:
                text = " ".join(
                    str(p.get("text") or "") for p in parts if isinstance(p, dict) and "text" in p
                ).strip()
                return (text or None), tools_used, created_draft, (None if text else "empty_text")

            contents.append({"role": "model", "parts": parts})
            response_parts: list[dict[str, Any]] = []
            for fc in function_calls:
                fn_name = str(fc.get("name") or "")
                fn_args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
                tool_result, maybe_draft = self._dispatch_tool(fn_name, fn_args, session)
                if fn_name in ALLOWED_TOOLS:
                    tools_used.append(fn_name)
                    # Sync session context from read tools too
                    if fn_args.get("device_id") and tool_result.get("display_name"):
                        session.context["device_id"] = fn_args["device_id"]
                        session.context["device_name"] = tool_result["display_name"]
                    if fn_name == "get_energy_and_cost" and fn_args.get("period"):
                        session.context["period"] = fn_args["period"]
                        session.context["topic"] = "cost"
                    elif fn_name == "get_latest_measurement":
                        session.context["topic"] = "status"
                    elif fn_name == "get_alerts":
                        session.context["topic"] = "alerts"
                    elif fn_name == "get_schedules_and_rules":
                        session.context["topic"] = "schedules"
                if maybe_draft is not None:
                    created_draft = maybe_draft
                response_parts.append({
                    "functionResponse": {
                        "name": fn_name,
                        "response": {"result": tool_result},
                    }
                })
            contents.append({"role": "user", "parts": response_parts})

        return None, tools_used, created_draft, "max_tool_rounds"

    # ------------------------------------------------------------------
    # Local Deterministic Assistant (Grounded, Context-Aware, Natural VI)
    # ------------------------------------------------------------------
    def _handle_pending_clarification(
        self,
        message: str,
        session: ChatSession,
        devices: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        pending = session.context.get("pending_clarification")
        if not pending:
            return None

        plain = _plain(message)
        kind = pending.get("kind")

        if kind in {"schedule_ampm", "schedule_missing_time"}:
            # If user restated a complete schedule with both on_time & off_time, let normal parser handle it directly
            full_sched = self._parse_schedule_request(message)
            if full_sched and full_sched["on_time"] and full_sched["off_time"]:
                session.context["pending_clarification"] = None
                return None

            parsed_time, still_ambig, _ = self._parse_single_time_expression(message)
            # Also handle short replies like "tối", "buổi tối", "sáng", "buổi sáng"
            if not parsed_time and not still_ambig and kind == "schedule_ampm":
                raw_h = int(pending.get("raw_hour") or 7)
                if any(k in plain for k in ("toi", "chieu", "pm")):
                    parsed_time = f"{(raw_h + 12 if raw_h < 12 else raw_h):02d}:00"
                elif any(k in plain for k in ("sang", "am")):
                    parsed_time = f"{(0 if raw_h == 12 else raw_h):02d}:00"
            if not parsed_time:
                return None

            field_name = pending.get("field")  # "on_time" or "off_time"
            draft_data = dict(pending.get("draft_data") or {})
            draft_data[field_name] = parsed_time
            session.context["pending_clarification"] = None

            if not draft_data.get("on_time") or not draft_data.get("off_time"):
                missing = "giờ tắt" if not draft_data.get("off_time") else "giờ bật"
                session.context["pending_clarification"] = {
                    "kind": "schedule_missing_time",
                    "field": "off_time" if not draft_data.get("off_time") else "on_time",
                    "draft_data": draft_data,
                }
                return {
                    "reply": f"Mình đã ghi nhận {parsed_time}. Bạn muốn đặt {missing} vào mấy giờ?",
                    "intent": "recurring_schedule",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                }

            res, draft = self._tool_propose_recurring_schedule(session, draft_data)
            if draft:
                p = draft.payload
                return {
                    "reply": (
                        f"Mình đã tạo xem trước lịch “{p['name']}” cho {p['display_name']}: "
                        f"bật lúc {p['on_time']}, tắt lúc {p['off_time']}, lặp {p['weekdays_vi']} (UTC+7). "
                        "Bạn kiểm tra, chỉnh sửa nếu cần rồi bấm Lưu lịch nhé."
                    ),
                    "intent": "recurring_schedule",
                    "requires_confirmation": True,
                    "action": p,
                    "draft": draft.to_public(),
                    "provider": "local-rules",
                    "tools_used": ["propose_recurring_schedule"],
                }
            return {"reply": res.get("error", "Chưa tạo được bản xem trước lịch."), "intent": "recurring_schedule", "requires_confirmation": False, "provider": "local-rules"}

        if kind == "device_disambiguation":
            if plain.strip(" .!?") in {"huy", "thoi", "khong", "bo qua", "cancel"}:
                session.context["pending_clarification"] = None
                return {"reply": "Mình đã hủy yêu cầu trước đó rồi.", "intent": "cancel", "requires_confirmation": False, "provider": "local-rules"}
            cand_ids = set(pending.get("candidate_ids") or [])
            cands = [d for d in devices if d["device_id"] in cand_ids]
            match = self._match_devices_in_text(message, cands)
            if match["status"] == "matched" and match["device"]:
                chosen = match["device"]
                session.context["pending_clarification"] = None
                session.context["device_id"] = chosen["device_id"]
                session.context["device_name"] = chosen["display_name"]
                orig_msg = str(pending.get("original_message") or "")
                return self._local_answer(
                    f"{orig_msg} {chosen['display_name']}",
                    session,
                    chosen["device_id"],
                    devices,
                    allow_clarify=False,
                )
            # Clear pending clarification if user clearly switched to another question
            if self._has(plain, "cong suat", "tien dien", "kwh", "canh bao", "lich", "hen gio", "chi phi", "bao nhieu"):
                session.context["pending_clarification"] = None
                return None

        if kind == "relay_device":
            if plain.strip(" .!?") in {"huy", "thoi", "khong", "bo qua", "cancel", "dung"}:
                session.context["pending_clarification"] = None
                return {"reply": "Đã hủy yêu cầu điều khiển thiết bị.", "intent": "relay", "requires_confirmation": False, "provider": "local-rules"}
            # Clear pending intent if user clearly switches to a different request
            if self._has(plain, "cong suat", "tien dien", "kwh", "canh bao", "chi phi", "bao nhieu", "hen gio", "lich ", "kich ban", "giup", "help"):
                session.context["pending_clarification"] = None
                return None

            relay_on = bool(pending.get("relay_on"))
            action_word = "bật" if relay_on else "tắt"
            action_title = "Bật" if relay_on else "Tắt"
            cand_ids = set(pending.get("candidate_ids") or [])
            pool = [d for d in devices if d["device_id"] in cand_ids] if cand_ids else devices
            match = self._match_devices_in_text(message, pool)

            if match["status"] == "matched" and match["device"]:
                chosen = match["device"]
                session.context["pending_clarification"] = None
                res, draft = self._tool_propose_relay(
                    session,
                    {"device_id": chosen["device_id"], "relay_on": relay_on, "reason": f"{action_title} {chosen['display_name']}"},
                )
                if draft:
                    warn = " Lưu ý thiết bị đang bị khóa tự ngắt quá tải, hãy kiểm tra tải rồi chọn Đặt lại bảo vệ trong Điều khiển tải." if (relay_on and chosen["auto_trip_latched"]) else ""
                    return {
                        "reply": f"{action_title} {chosen['display_name']}? Bạn vui lòng bấm nút xác nhận trên thẻ bên dưới để gửi lệnh.{warn}",
                        "intent": "relay",
                        "requires_confirmation": True,
                        "action": draft.payload,
                        "draft": draft.to_public(),
                        "provider": "local-rules",
                        "tools_used": ["list_devices", "propose_relay_command"],
                    }
                return {"reply": res.get("error", "Không tạo được bản nháp điều khiển."), "intent": "relay", "requires_confirmation": False, "provider": "local-rules"}

            if match["status"] == "ambiguous":
                names = ", ".join(f"“{d['display_name']}”" for d in match["candidates"])
                session.context["pending_clarification"] = {
                    "kind": "relay_device",
                    "relay_on": relay_on,
                    "candidate_ids": [d["device_id"] for d in match["candidates"]],
                }
                return {
                    "reply": f"Có nhiều thiết bị khớp tên bạn nêu ({names}). Bạn muốn {action_word} thiết bị nào?",
                    "intent": "relay",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                    "tools_used": ["list_devices"],
                }

            avail = ", ".join(f"“{d['display_name']}”" for d in devices) if devices else "chưa có thiết bị nào"
            return {
                "reply": f"Mình chưa tìm thấy thiết bị khớp với “{message.strip()}”. Hiện có: {avail}. Bạn muốn {action_word} thiết bị nào, hay nhắn “hủy” để bỏ qua?",
                "intent": "relay",
                "requires_confirmation": False,
                "provider": "local-rules",
                "tools_used": ["list_devices"],
            }

        if kind == "schedule_device":
            if plain.strip(" .!?") in {"huy", "thoi", "khong", "bo qua", "cancel"}:
                session.context["pending_clarification"] = None
                return {"reply": "Đã hủy yêu cầu tạo lịch.", "intent": "recurring_schedule", "requires_confirmation": False, "provider": "local-rules"}
            if self._has(plain, "cong suat", "tien dien", "kwh", "canh bao", "chi phi", "bao nhieu"):
                session.context["pending_clarification"] = None
                return None
            match = self._match_devices_in_text(message, devices)
            if match["status"] == "matched" and match["device"]:
                chosen = match["device"]
                session.context["pending_clarification"] = None
                session.context["device_id"] = chosen["device_id"]
                session.context["device_name"] = chosen["display_name"]
                orig_msg = str(pending.get("original_message") or "")
                return self._local_answer(
                    f"{orig_msg} {chosen['display_name']}",
                    session,
                    chosen["device_id"],
                    devices,
                    allow_clarify=False,
                )
        return None

    def _is_bare_confirmation_text(self, message: str) -> bool:
        plain = _plain(message).strip(" .!?")
        return plain in {
            "u", "uh", "uhm", "ok", "oke", "okay", "duoc", "dc", "dong y",
            "xac nhan", "lam di", "thuc hien di", "gui di", "bat di", "tat di", "co", "yes",
        }

    def _local_answer(
        self,
        message: str,
        session: ChatSession,
        ui_device_id: str | None,
        devices: list[dict[str, Any]],
        allow_clarify: bool = True,
    ) -> dict[str, Any]:
        plain = _plain(message)
        tools_used: list[str] = []

        # Guard: text like "ừ", "được", "ok" NEVER executes a pending relay or schedule draft!
        pending_draft = self.has_pending_draft(session.session_id)
        if pending_draft and self._is_bare_confirmation_text(message):
            label = "bấm nút xác nhận trên thẻ" if pending_draft.kind == "relay" else "bấm nút Lưu lịch trên thẻ xem trước"
            return {
                "reply": f"Để đảm bảo an toàn, câu xác nhận bằng chữ không tự thực thi lệnh. Bạn vui lòng {label} phía trên nhé.",
                "intent": pending_draft.kind,
                "requires_confirmation": False,
                "provider": "local-rules",
                "tools_used": [],
            }

        if allow_clarify:
            clarified = self._handle_pending_clarification(message, session, devices)
            if clarified is not None:
                return clarified

        dev_match = self._match_devices_in_text(message, devices)
        if dev_match["status"] == "ambiguous":
            names = ", ".join(f"“{d['display_name']}”" for d in dev_match["candidates"])
            session.context["pending_clarification"] = {
                "kind": "device_disambiguation",
                "candidate_ids": [d["device_id"] for d in dev_match["candidates"]],
                "original_message": message,
            }
            return {
                "reply": f"Hiện có nhiều thiết bị khớp tên bạn hỏi ({names}). Bạn muốn mình kiểm tra hay thao tác với thiết bị nào?",
                "intent": "clarify",
                "requires_confirmation": False,
                "provider": "local-rules",
                "tools_used": ["list_devices"],
            }

        if dev_match["status"] == "not_found":
            kw = dev_match.get("keyword") or "thiết bị đó"
            avail = ", ".join(d["display_name"] for d in devices) if devices else "chưa có thiết bị nào"
            return {
                "reply": f"Mình chưa thấy thiết bị {kw} nào trong EnergyOS (hiện có: {avail}). Bạn muốn xem thiết bị nào trong danh sách này?",
                "intent": "clarify",
                "requires_confirmation": False,
                "provider": "local-rules",
                "tools_used": ["list_devices"],
            }

        resolved = self._resolve_target_device(message, session, ui_device_id, devices)
        target_dev = resolved.get("device")
        target_dev_id = target_dev["device_id"] if target_dev else None
        if dev_match["status"] == "explicit_all":
            target_dev = None
            target_dev_id = None
            session.context["device_id"] = None
            session.context["device_name"] = None
        elif dev_match["status"] == "matched" and target_dev:
            session.context["device_id"] = target_dev["device_id"]
            session.context["device_name"] = target_dev["display_name"]

        # 1. Recurring schedule creation request (with preview draft & AM/PM check)
        sched_req = self._parse_schedule_request(message)
        if sched_req is not None:
            if not target_dev_id:
                if len(devices) == 1:
                    target_dev = devices[0]
                    target_dev_id = target_dev["device_id"]
                elif len(devices) > 1:
                    names = ", ".join(f"“{d['display_name']}”" for d in devices)
                    session.context["pending_clarification"] = {
                        "kind": "schedule_device",
                        "original_message": message,
                    }
                    return {
                        "reply": f"Bạn muốn tạo lịch cho thiết bị nào ({names})? Mình không tạo lịch hàng loạt cho mục “Tất cả thiết bị”.",
                        "intent": "recurring_schedule",
                        "requires_confirmation": False,
                        "provider": "local-rules",
                        "tools_used": ["list_devices"],
                    }
                else:
                    return {
                        "reply": "Hiện chưa có thiết bị nào trong hệ thống để tạo lịch bật/tắt.",
                        "intent": "recurring_schedule",
                        "requires_confirmation": False,
                        "provider": "local-rules",
                        "tools_used": ["list_devices"],
                    }

            draft_data = {
                "device_id": target_dev_id,
                "name": f"{target_dev['display_name']} tự động",
                "on_time": sched_req["on_time"],
                "off_time": sched_req["off_time"],
                "weekdays": sched_req["weekdays"],
            }
            if sched_req["on_ambiguous"]:
                h = sched_req["on_raw_hour"]
                session.context["pending_clarification"] = {
                    "kind": "schedule_ampm",
                    "field": "on_time",
                    "raw_hour": h,
                    "draft_data": draft_data,
                }
                return {
                    "reply": f"Bạn muốn bật {target_dev['display_name']} lúc {h} giờ sáng ({h:02d}:00) hay {h} giờ tối ({(h + 12 if h < 12 else h):02d}:00)?",
                    "intent": "recurring_schedule",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                }
            if sched_req["off_ambiguous"]:
                h = sched_req["off_raw_hour"]
                session.context["pending_clarification"] = {
                    "kind": "schedule_ampm",
                    "field": "off_time",
                    "raw_hour": h,
                    "draft_data": draft_data,
                }
                return {
                    "reply": f"Bạn muốn tắt {target_dev['display_name']} lúc {h} giờ sáng ({h:02d}:00) hay {h} giờ tối ({(h + 12 if h < 12 else h):02d}:00)?",
                    "intent": "recurring_schedule",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                }
            if not draft_data["on_time"] or not draft_data["off_time"]:
                missing = "giờ tắt" if not draft_data["off_time"] else "giờ bật"
                return {
                    "reply": f"Để tạo lịch cho {target_dev['display_name']}, bạn cho mình biết thêm {missing} cụ thể (sáng/tối hoặc dạng 24 giờ như 22:00) nhé.",
                    "intent": "recurring_schedule",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                }

            res, draft = self._tool_propose_recurring_schedule(session, draft_data)
            if draft:
                p = draft.payload
                return {
                    "reply": (
                        f"Mình đã chuẩn bị thẻ xem trước lịch cho {p['display_name']}: "
                        f"bật lúc {p['on_time']}, tắt lúc {p['off_time']}, lặp {p['weekdays_vi']} (UTC+7). "
                        "Bạn có thể sửa trực tiếp hoặc bấm Lưu lịch khi sẵn sàng."
                    ),
                    "intent": "recurring_schedule",
                    "requires_confirmation": True,
                    "action": p,
                    "draft": draft.to_public(),
                    "provider": "local-rules",
                    "tools_used": ["list_devices", "propose_recurring_schedule"],
                }
            return {
                "reply": res.get("error", "Chưa tạo được bản xem trước lịch."),
                "intent": "recurring_schedule",
                "requires_confirmation": False,
                "provider": "local-rules",
            }

        # 2. Relay immediate command (always draft + UI confirmation)
        plain_no_sim = re.sub(r"\bmo\s+phong\b", "simulation", plain)
        plain_no_sim = re.sub(r"\bdong\s+dien\b", "current_amp", plain_no_sim)
        control_target = (
            self._word(plain, "relay", "socket", "ro le")
            or self._has(plain, "cong tac", "nguon", "o cam", "thiet bi", "tai dien", "bat tai", "tat tai")
            or dev_match["status"] == "matched"
        )
        wants_on = self._word(plain_no_sim, "bat", "mo", "on") and not self._has(plain_no_sim, "dang bat", "bat khong", "bat chua", "co bat")
        wants_off = self._word(plain_no_sim, "tat", "ngat", "off", "dong") and not self._has(plain_no_sim, "dang tat", "tat khong", "tat chua", "tu ngat", "hen gio tat", "lich tat")
        asks_telemetry_metric = self._has(plain, "thong so", "dien ap", "dong dien", "cong suat", "he so", "bao nhieu", "luc may gio", "vi sao")
        if control_target and (wants_on ^ wants_off) and not asks_telemetry_metric:
            relay_on = bool(wants_on)
            action_word = "bật" if relay_on else "tắt"
            action_title = "Bật" if relay_on else "Tắt"
            if dev_match["status"] == "explicit_all":
                session.context["pending_clarification"] = {
                    "kind": "relay_device",
                    "relay_on": relay_on,
                }
                return {
                    "reply": f"Mình không gửi lệnh hàng loạt cho “Tất cả thiết bị”. Bạn muốn {action_word} thiết bị nào?",
                    "intent": "relay",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                    "tools_used": ["list_devices"],
                }
            if not target_dev_id:
                if len(devices) == 1:
                    target_dev = devices[0]
                    target_dev_id = target_dev["device_id"]
                elif len(devices) > 1:
                    names = ", ".join(f"“{d['display_name']}”" for d in devices)
                    session.context["pending_clarification"] = {
                        "kind": "relay_device",
                        "relay_on": relay_on,
                    }
                    return {
                        "reply": f"Bạn muốn {action_word} thiết bị nào? Hiện có: {names}.",
                        "intent": "relay",
                        "requires_confirmation": False,
                        "provider": "local-rules",
                        "tools_used": ["list_devices"],
                    }
                else:
                    # Preserve backward compatibility with empty-DB unit tests (`test_chatbot.py`)
                    return {
                        "reply": f"Bạn muốn {action_word} relay. Vui lòng bấm nút xác nhận trên thẻ để gửi lệnh đến ESP32.",
                        "intent": "relay",
                        "requires_confirmation": True,
                        "action": {"type": "relay", "relay_on": relay_on},
                        "provider": "local-rules",
                        "tools_used": [],
                    }

            res, draft = self._tool_propose_relay(session, {"device_id": target_dev_id, "relay_on": relay_on, "reason": message})
            if draft:
                warn = " Lưu ý thiết bị đang bị khóa tự ngắt quá tải, hãy kiểm tra tải rồi chọn Đặt lại bảo vệ trong Điều khiển tải." if (relay_on and target_dev["auto_trip_latched"]) else ""
                return {
                    "reply": f"{action_title} {target_dev['display_name']}? Bạn vui lòng bấm nút xác nhận trên thẻ bên dưới để gửi lệnh.{warn}",
                    "intent": "relay",
                    "requires_confirmation": True,
                    "action": draft.payload,
                    "draft": draft.to_public(),
                    "provider": "local-rules",
                    "tools_used": ["list_devices", "propose_relay_command"],
                }
            return {
                "reply": res.get("error", "Không tạo được bản nháp điều khiển."),
                "intent": "relay",
                "requires_confirmation": False,
                "provider": "local-rules",
            }

        # 3. Extract time period and detect follow-up topic inheritance
        period, date_str, month_str, compare_period = self._extract_period(message)
        asks_alerts = self._has(plain, "canh bao", "bat thuong", "auto trip", "tu ngat", "vuot nguong", "vi sao", "tai sao")
        asks_schedules = self._has(plain, "hen gio", "lich tat", "lich bat", "kich ban", "schedule")
        asks_cost = self._has(plain, "tien dien", "chi phi", "bao nhieu tien", "ton bao nhieu", "het bao nhieu")
        asks_energy = self._has(plain, "kwh", "dien nang", "dung bao nhieu dien", "tieu thu")
        asks_last_update = self._has(plain, "lan cuoi", "cap nhat luc", "may gio", "moi nhat luc", "khi nao")
        asks_relay_state = self._has(plain, "relay", "ro le", "dang bat", "dang tat", "bat khong", "tat khong")
        asks_power = self._has(plain, "cong suat", "power", "watt", "dien ap", "dong dien", "he so", "trang thai", "bay gio", "hien tai")
        asks_devices_list = self._has(plain, "danh sach thiet bi", "co nhung thiet bi", "may thiet bi")

        # Determine effective intent (including follow-up carry-over!)
        topic: str | None = None
        if asks_devices_list:
            topic = "devices"
        elif asks_alerts:
            topic = "alerts"
        elif asks_schedules:
            topic = "schedules"
        elif asks_cost:
            topic = "cost"
        elif asks_energy:
            # Ambiguous "Đèn đang dùng bao nhiêu điện?" (present progressive without period) -> give both instantaneous + today
            if self._has(plain, "dang dung", "hien tai", "bay gio") and not period:
                topic = "power_and_energy"
            else:
                topic = "energy"
        elif asks_last_update:
            topic = "last_update"
        elif asks_relay_state or asks_power:
            topic = "status"
        else:
            # Pure follow-up ("Thế hôm qua?", "Còn đèn?", "Thế còn tháng trước?")
            prev_topic = session.context.get("topic")
            if prev_topic and (period or dev_match["status"] in {"matched", "explicit_all"} or self._has(plain, "the con", "con ", "the ")):
                topic = prev_topic
                if not period and prev_topic in {"cost", "energy"}:
                    period = session.context.get("period")
                    date_str = session.context.get("date_str")
                    month_str = session.context.get("month_str")

        if topic == "devices":
            data = self.tool_list_devices()
            tools_used.append("list_devices")
            if not data["devices"]:
                reply = "Hiện chưa có thiết bị nào được ghi nhận trong EnergyOS."
            else:
                parts = [
                    f"{d['display_name']} ({d['device_type_vi']}, {'online' if d['online_status'] == 'online' else 'offline'}, relay {'ON' if d['confirmed_relay_on'] else 'OFF'})"
                    for d in data["devices"]
                ]
                reply = f"Hệ thống đang có {data['count']} thiết bị: " + "; ".join(parts) + "."
            return {"reply": reply, "intent": "devices", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

        if topic in {"status", "last_update", "power_and_energy"}:
            latest = self.tool_get_latest_measurement(target_dev_id)
            tools_used.append("get_latest_measurement")
            session.context["topic"] = "status"
            if latest.get("device_id") and not target_dev_id:
                session.context["device_id"] = latest["device_id"]
                session.context["device_name"] = latest["display_name"]

            if not latest.get("has_data"):
                name = latest.get("display_name") or "ESP32 Meter"
                return {
                    "reply": f"Chưa có mẫu đo nào cho {name}. Thiết bị hiện chưa gửi dữ liệu lên hệ thống.",
                    "intent": "status",
                    "requires_confirmation": False,
                    "provider": "local-rules",
                    "tools_used": tools_used,
                }

            name = latest["display_name"]
            ts_vn = latest["timestamp_vn"]
            stale_prefix = f"Mẫu gần nhất lúc {ts_vn}" + (" (thiết bị đang offline)" if latest["device_offline"] else "")

            if topic == "last_update":
                reply = f"Lần cập nhật gần nhất của {name} là lúc {ts_vn}"
                if latest["device_offline"]:
                    reply += "; hiện thiết bị đang offline."
                else:
                    reply += ", thiết bị đang online."
                return {"reply": reply, "intent": "status", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

            if asks_relay_state and not self._has(plain, "cong suat", "dien ap", "dong dien"):
                relay_txt = "đang bật (ON)" if latest["confirmed_relay_on"] else "đang tắt (OFF)"
                if latest["is_stale"]:
                    reply = f"Relay của {name} {relay_txt} theo mẫu gần nhất lúc {ts_vn} (hiện thiết bị đang offline)."
                else:
                    reply = f"Relay của {name} hiện {relay_txt}, xác nhận lúc {ts_vn}."
                return {"reply": reply, "intent": "status", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

            if topic == "power_and_energy":
                today_data = self.tool_get_energy_and_cost("today", latest["device_id"])
                tools_used.append("get_energy_and_cost")
                pw_str = f"{_fmt_num(latest['power_w'], 1)} W"
                if latest["is_stale"]:
                    reply = f"{name} đang ghi nhận {pw_str} theo mẫu gần nhất lúc {ts_vn} (thiết bị đang offline)."
                else:
                    reply = f"{name} đang tiêu thụ công suất {pw_str} (relay {latest['relay_state']})."
                if today_data["has_data"]:
                    reply += f" Tính riêng hôm nay đã dùng {_fmt_num(today_data['period_consumption_kwh'], 3)} kWh."
                else:
                    reply += " Hôm nay chưa có mẫu đo mới nào."
                return {"reply": reply, "intent": "status", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

            # Concise power / full telemetry status (keeps exact "245,0 W" formatting!)
            pw = f"{_fmt_num(latest['power_w'], 1)} W"
            v = f"{_fmt_num(latest['voltage_v'], 1)} V"
            a = f"{_fmt_num(latest['current_a'], 2)} A"
            pf = _fmt_num(latest["pf"], 2)
            relay = latest["relay_state"]
            if self._has(plain, "cong suat", "power", "watt") and not self._has(plain, "dien ap", "dong dien", "he so", "chi tiet"):
                if latest["is_stale"]:
                    reply = f"{stale_prefix}: {name} ở mức {pw}, relay {relay}."
                else:
                    reply = f"Công suất hiện tại của {name} là {pw} (relay {relay}, cập nhật lúc {ts_vn})."
            else:
                if latest["is_stale"]:
                    reply = f"{stale_prefix} của {name}: {pw}, {v}, {a}, PF {pf}, relay {relay}."
                else:
                    reply = f"Hiện tại {name}: {pw}, {v}, {a}, PF {pf}, relay {relay}."
            return {"reply": reply, "intent": "status", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

        if topic in {"cost", "energy"}:
            eff_period = period or ("today" if topic == "energy" else "this_month")
            session.context["topic"] = topic
            session.context["period"] = eff_period
            session.context["date_str"] = date_str
            session.context["month_str"] = month_str

            data = self.tool_get_energy_and_cost(
                period=eff_period,
                device_id=target_dev_id,
                date_str=date_str,
                month_str=month_str,
                compare_period=compare_period,
            )
            tools_used.append("get_energy_and_cost")
            intent_name = "daily_cost" if eff_period in {"today", "yesterday", "date"} else "monthly_cost"
            name = data["display_name"]

            if not data["has_data"]:
                latest_note = f" Mẫu gần nhất của {name} là lúc {data['latest_sample_vn']}." if data.get("latest_sample_vn") else ""
                reply = f"Trong {data['period_label']}, {name} chưa có mẫu đo nào nên mình chưa thể tính điện năng và tiền điện (không lấy số 0 thay cho dữ liệu thiếu).{latest_note}"
                return {"reply": reply, "intent": intent_name, "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

            kwh_str = f"{_fmt_num(data['period_consumption_kwh'], 3)} kWh"
            vnd_str = _fmt_vnd(data["estimated_cost_vnd"])
            price_str = _fmt_vnd(data["unit_price_vnd_per_kwh"])
            if topic == "energy":
                reply = f"Trong {data['period_label']}, {name} tiêu thụ khoảng {kwh_str} (ước tính {vnd_str} theo đơn giá {price_str}/kWh, từ {data['sample_count']} mẫu)."
            else:
                reply = f"Tiền điện ước tính của {name} trong {data['period_label']} là {vnd_str}, ứng với lượng tiêu thụ {kwh_str} theo đơn giá {price_str}/kWh."

            if data.get("comparison"):
                cmp = data["comparison"]
                if cmp["has_data"]:
                    diff_kwh = cmp["delta_kwh"] or 0.0
                    direction = "tăng" if diff_kwh > 0 else "giảm" if diff_kwh < 0 else "tương đương"
                    span_note = "trong cùng khung thời gian tính từ đầu ngày" if cmp["same_elapsed_window"] else "trên hai khoảng thời gian có độ dài khác nhau"
                    reply += f" So với {cmp['period_label']} ({_fmt_num(cmp['period_consumption_kwh'], 3)} kWh, {span_note}), mức tiêu thụ {direction} {_fmt_num(abs(diff_kwh), 3)} kWh."
                else:
                    reply += f" Mình chưa có mẫu đo trong {cmp['period_label']} để so sánh."

            return {"reply": reply, "intent": intent_name, "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

        if topic == "alerts":
            alert_type = "all"
            if self._has(plain, "tu ngat", "auto trip"):
                alert_type = "auto_trip"
            elif self._has(plain, "vuot nguong", "qua tai"):
                alert_type = "threshold"
            elif self._has(plain, "ai"):
                alert_type = "ai_anomaly"
            data = self.tool_get_alerts(device_id=target_dev_id, period=period or "all", alert_type=alert_type)
            tools_used.append("get_alerts")
            session.context["topic"] = "alerts"

            if data["total_matching"] == 0:
                reply = f"Hiện chưa có cảnh báo nào được ghi nhận cho {data['display_name']} trong {data['period_label']}."
                if self._has(plain, "vi sao", "tai sao"):
                    reply += " Vì chưa có sự kiện bất thường nào nên mình chưa thấy dấu hiệu lỗi tải."
                return {"reply": reply, "intent": "alerts", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

            c = data["counts_by_type"]
            breakdown = ", ".join(
                f"{n} {ALERT_TYPE_VI[k]}" for k, n in c.items() if n > 0
            )
            first = data["items"][0]
            reply = (
                f"Có {data['total_matching']} cảnh báo cho {data['display_name']} ({data['unread_count']} chưa đọc; gồm {breakdown}). "
                f"Gần nhất lúc {first['timestamp_vn']}: {first['message']}."
            )
            if self._has(plain, "vi sao", "tai sao") and data.get("measurement_evidence"):
                ev = data["measurement_evidence"]
                reply += (
                    f" Dựa trên {ev['recent_sample_count']} mẫu gần đây, công suất đỉnh đạt {_fmt_num(ev['max_power_w'], 1)} W, "
                    f"dòng cao nhất {_fmt_num(ev['max_current_a'], 2)} A, PF thấp nhất {_fmt_num(ev['min_pf'], 2)}."
                )
                if not ev["has_direct_threshold_or_trip_evidence"]:
                    reply += " Đây mới là cảnh báo AI phát hiện độ lệch so với mẫu bình thường; nguyên nhân có thể do tải thay đổi đột ngột hoặc thiết bị chưa được hiệu chỉnh, chưa đủ dữ liệu để kết luận chắc chắn lỗi phần cứng."
            return {"reply": reply, "intent": "alerts", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

        if topic == "schedules":
            data = self.tool_get_schedules_and_rules(target_dev_id)
            tools_used.append("get_schedules_and_rules")
            session.context["topic"] = "schedules"
            rules = data["recurring_rules"]
            one_shots = data["one_shot_schedules"]
            if not rules and not one_shots:
                reply = f"Hiện chưa có lịch bật/tắt hay hẹn giờ nào đang lưu cho {data['display_name']}."
            else:
                segments: list[str] = []
                if rules:
                    rule_txt = "; ".join(
                        f"{r['name']} ({r['action']} lúc {r['local_time']}, {r['weekdays_vi']}, {'đang bật' + (f', lần tới {r['next_run_at_vn']}' if r['next_run_at_vn'] else '') if r['enabled'] else 'tạm dừng'})"
                        for r in rules[:6]
                    )
                    segments.append(f"Lịch lặp lại: {rule_txt}")
                if one_shots:
                    os_txt = "; ".join(f"{s['action']} lúc {s['run_at_vn']} ({s['status']})" for s in one_shots[:4])
                    segments.append(f"Hẹn giờ tự tắt: {os_txt}")
                reply = ". ".join(segments) + "."
            return {"reply": reply, "intent": "schedules", "requires_confirmation": False, "provider": "local-rules", "tools_used": tools_used}

        if self._has(plain, "giup", "help", "co the lam gi", "xin chao", "hello"):
            return {
                "reply": "Mình có thể xem công suất, điện năng, tiền điện, giải thích cảnh báo, xem lịch bật/tắt và tạo thẻ xác nhận bật/tắt relay hoặc đặt lịch theo giờ Việt Nam cho bạn.",
                "intent": "help",
                "requires_confirmation": False,
                "provider": "local-rules",
                "tools_used": [],
            }

        return {
            "reply": "Mình có thể xem công suất, điện năng, tiền điện, cảnh báo, lịch bật/tắt hoặc tạo thẻ xác nhận điều khiển thiết bị. Bạn muốn kiểm tra thiết bị nào?",
            "intent": "unknown",
            "requires_confirmation": False,
            "provider": "local-rules",
            "tools_used": [],
        }

    def _ollama_answer(self, message: str, context: dict[str, Any]) -> str | None:
        prompt = (
            "Bạn là trợ lý EnergyOS bằng tiếng Việt. Chỉ trả lời dựa trên dữ liệu được cung cấp; "
            "không tự ý điều khiển relay và không bịa số liệu. Nếu thiếu dữ liệu, nói rõ chưa có dữ liệu.\n"
            f"Dữ liệu hiện tại: {json.dumps(context, ensure_ascii=False, default=str)}\n"
            f"Câu hỏi: {message}"
        )
        payload = json.dumps({"model": self.ollama_model, "stream": False, "messages": [{"role": "user", "content": prompt}]}).encode("utf-8")
        request = Request(f"{self.ollama_url}/api/chat", data=payload, headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
            answer = data.get("message", {}).get("content", "").strip()
            return answer or None
        except (OSError, URLError, ValueError, TimeoutError):
            return None

    # ------------------------------------------------------------------
    # Main Entrypoint
    # ------------------------------------------------------------------
    def answer(
        self,
        message: str,
        session_id: str | None = None,
        ui_device_id: str | None = None,
        input_mode: str = "text",
    ) -> dict[str, Any]:
        text = str(message or "").strip()
        session = self._get_or_create_session(session_id)
        devices = self._enriched_devices()

        # Hard safety guard BEFORE Gemini: bare confirmation words NEVER trigger execution
        pending_draft = self.has_pending_draft(session.session_id)
        if pending_draft and self._is_bare_confirmation_text(text):
            label = "bấm nút xác nhận trên thẻ" if pending_draft.kind == "relay" else "bấm nút Lưu lịch trên thẻ xem trước"
            reply = f"Để đảm bảo an toàn, câu xác nhận bằng chữ không tự thực thi lệnh. Bạn vui lòng {label} phía trên nhé."
            return self._finalize_turn(
                session, text, reply,
                intent=pending_draft.kind,
                provider="local-rules",
                requires_confirmation=False,
                input_mode=input_mode,
            )

        # Try grounded Gemini tool-calling when configured
        gemini_reply, tools_used, gemini_draft, gemini_err = self._gemini_tool_conversation(text, session, ui_device_id)
        if gemini_reply:
            intent = gemini_draft.kind if gemini_draft else (session.context.get("topic") or "chat")
            return self._finalize_turn(
                session, text, gemini_reply,
                intent=intent,
                provider="gemini",
                requires_confirmation=gemini_draft is not None,
                action=gemini_draft.payload if gemini_draft else None,
                draft=gemini_draft.to_public() if gemini_draft else None,
                tools_used=tools_used,
                input_mode=input_mode,
            )

        # Fallback to deterministic local assistant (keeps all real-data, session-memory, and draft features working)
        local_res = self._local_answer(text, session, ui_device_id, devices)
        if local_res.get("intent") == "unknown":
            snapshot = {
                "devices": devices,
                "latest": self.tool_get_latest_measurement(session.context.get("device_id") or ui_device_id or None),
            }
            ollama_reply = self._ollama_answer(text, snapshot)
            if ollama_reply:
                return self._finalize_turn(
                    session, text, ollama_reply,
                    intent="chat",
                    provider="ollama",
                    requires_confirmation=False,
                    fallback_reason=gemini_err,
                    input_mode=input_mode,
                )

        return self._finalize_turn(
            session,
            text,
            local_res["reply"],
            intent=local_res.get("intent", "chat"),
            provider=local_res.get("provider", "local-rules"),
            requires_confirmation=bool(local_res.get("requires_confirmation")),
            action=local_res.get("action"),
            draft=local_res.get("draft"),
            tools_used=local_res.get("tools_used", []),
            fallback_reason=gemini_err,
            input_mode=input_mode,
        )

    def _finalize_turn(
        self,
        session: ChatSession,
        user_text: str,
        reply_text: str,
        *,
        intent: str,
        provider: str,
        requires_confirmation: bool,
        action: dict[str, Any] | None = None,
        draft: dict[str, Any] | None = None,
        tools_used: list[str] | None = None,
        fallback_reason: str | None = None,
        input_mode: str = "text",
    ) -> dict[str, Any]:
        with self._lock:
            session.history.append({"role": "user", "text": user_text})
            session.history.append({"role": "assistant", "text": reply_text})
            max_msgs = MAX_HISTORY_TURNS * 2
            if len(session.history) > max_msgs:
                session.history = session.history[-max_msgs:]
            session.updated_at = self._now()

        tts_text = normalize_vietnamese_tts(reply_text)
        out: dict[str, Any] = {
            "session_id": session.session_id,
            "reply": reply_text,
            "tts_text": tts_text,
            "intent": intent,
            "provider": provider,
            "requires_confirmation": requires_confirmation,
            "input_mode": input_mode,
            "tools_used": list(tools_used or []),
            "context": {
                "device_id": session.context.get("device_id"),
                "device_name": session.context.get("device_name"),
                "topic": session.context.get("topic"),
                "period": session.context.get("period"),
            },
        }
        if action is not None:
            out["action"] = action
        if draft is not None:
            out["draft"] = draft
        if fallback_reason:
            out["fallback_reason"] = fallback_reason
        return out
