from __future__ import annotations

import csv
import hmac
import json
import os
import secrets
from threading import Lock
from time import monotonic
from io import StringIO
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

VN_TZ = ZoneInfo("Asia/Ho_Chi_Minh")

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request as FastAPIRequest, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .insights import insights
from .chatbot import ChatbotService
from .config import settings
from .db import Database
from .device_profiles import DeviceProfileRegistry
from .mqtt import BackendIngestor, PahoBackendBridge
from .scheduler import AutoOffScheduler, next_recurring_run
from .stt import SttError, SttService
from .tts_normalize import normalize_vietnamese_tts
from backend.simulator.cloud_demo import CloudDemoMeter

db = Database(settings.database_path)
profile_registry = DeviceProfileRegistry()
ingestor = BackendIngestor(db)
app = FastAPI(title="IoT Giám sát điện năng", version="1.0.0")
web_dir = Path(__file__).resolve().parents[2] / "frontend"
app.mount("/static", StaticFiles(directory=web_dir), name="static")
bridge: PahoBackendBridge | None = None
scheduler = AutoOffScheduler(db, lambda: bridge)
demo_meter = CloudDemoMeter(ingestor) if settings.cloud_demo_enabled else None
chatbot = ChatbotService(
    db,
    settings.ollama_url,
    settings.ollama_model,
    settings.sample_period_seconds,
    settings.electricity_price_vnd_per_kwh,
    settings.ollama_timeout_seconds,
    settings.gemini_api_key,
    settings.gemini_model,
    profile_registry=profile_registry,
    web_control_enabled=lambda: settings.web_control_enabled,
)
stt_service = SttService(
    enabled=settings.stt_enabled,
    provider=settings.stt_provider,
    api_key=settings.stt_api_key,
    gemini_api_key=settings.gemini_api_key,
    model=settings.stt_model,
    max_bytes=settings.stt_max_bytes,
    max_duration_seconds=settings.stt_max_duration_seconds,
    timeout_seconds=settings.stt_timeout_seconds,
    rate_limit_per_minute=settings.stt_rate_limit_per_minute,
    rate_limit_per_day=settings.stt_rate_limit_per_day,
)


_control_lock = Lock()
_failed_pins: list[float] = []
_control_sessions: dict[str, float] = {}


def require_control(request: FastAPIRequest) -> None:
    """Relay routes accept only temporary sessions, never the short PIN."""
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    auth = request.headers.get("authorization", "")
    with _control_lock:
        if _control_sessions.get(auth, 0) <= monotonic():
            raise HTTPException(status_code=401, detail="Cần mở khóa điều khiển.")


@app.post("/api/control/unlock")
def check_control_key(request: FastAPIRequest, response: Response) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    key = os.getenv("WEB_CONTROL_PIN", "").strip()
    if not re.fullmatch(r"[0-9]{6}", key):
        raise HTTPException(status_code=503, detail="Chưa cấu hình mã 6 số")
    auth = request.headers.get("authorization", "")
    with _control_lock:
        now = monotonic()
        _failed_pins[:] = [t for t in _failed_pins if now - t < 300]
        if len(_failed_pins) >= 5:
            raise HTTPException(status_code=429, detail="Tạm khóa do nhập sai nhiều lần",
                                headers={"Retry-After": str(int(_failed_pins[0] + 300 - now) + 1)})
        if not hmac.compare_digest(auth.encode(), ("Bearer " + key).encode()):
            if auth:
                _failed_pins.append(now)
            raise HTTPException(status_code=401, detail="Mã chưa đúng.")
        _failed_pins.clear()
        for token in list(_control_sessions):
            if _control_sessions[token] <= now:
                del _control_sessions[token]
        if len(_control_sessions) >= 32:
            del _control_sessions[next(iter(_control_sessions))]
        token = secrets.token_urlsafe(32)
        _control_sessions["Bearer " + token] = now + 12 * 3600
    response.headers["Cache-Control"] = "no-store"
    return {"token": token}


@app.on_event("startup")
def start_mqtt() -> None:
    global bridge
    try:
        bridge = PahoBackendBridge(settings.mqtt_host, settings.mqtt_port, ingestor, settings.mqtt_username, settings.mqtt_password, settings.mqtt_tls, settings.mqtt_client_id)
        bridge.start()
    except Exception as exc:
        # The dashboard and API remain usable in offline/demo mode.
        print(f"MQTT connection unavailable: {exc}")
    scheduler.start()
    if demo_meter:
        demo_meter.seed_forecast_history(db)
        demo_meter.start()


@app.on_event("shutdown")
def stop_mqtt() -> None:
    if demo_meter:
        demo_meter.stop()
    scheduler.stop()
    if bridge:
        bridge.stop()


@app.get("/", response_class=FileResponse)
def index() -> str:
    return str(web_dir / "index.html")


@app.get("/health")
def health() -> dict:
    return {"ok": True, "ai_ready": True, "web_control_enabled": settings.web_control_enabled, "mqtt": {"host": settings.mqtt_host, "port": settings.mqtt_port}}


@app.get("/api/tts/vi")
def vietnamese_speech(text: str = Query(min_length=1, max_length=180)) -> Response:
    """Proxy Vietnamese audio so the browser never substitutes an English voice."""
    url = "https://translate.google.com/translate_tts?" + urlencode(
        {"ie": "UTF-8", "client": "tw-ob", "tl": "vi", "q": text}
    )
    try:
        request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(request, timeout=12) as upstream:
            content_type = upstream.headers.get("Content-Type", "")
            audio = upstream.read(256_001)
        if "audio/" not in content_type or not audio or len(audio) > 256_000:
            raise ValueError("invalid audio response")
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Giọng Việt trực tuyến hiện không khả dụng") from exc
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=300"})


@app.get("/api/demo/ceiling")
def demo_ceiling_status():
    if demo_meter is None:
        raise HTTPException(404, "Thiết bị mô phỏng chưa bật")
    return demo_meter.ceiling_status()


@app.post("/api/demo/ceiling")
def run_demo_ceiling(value: int = Query(..., ge=1, le=2500)):
    if demo_meter is None:
        raise HTTPException(404, "Thiết bị mô phỏng chưa bật")
    return demo_meter.ceiling_status(value)


@app.get("/api/ai/info")
def ai_info(device_id: str = Query(""), price: float = Query(2500, ge=0, le=100000000)):
    meter = device_id or "esp32-meter-02"
    result = insights(db, meter, price)
    if meter == "esp32-meter-02":
        record = db.one("SELECT last_state_json FROM devices WHERE device_id=?", (meter,))
        state = json.loads(record["last_state_json"] or "{}") if record else {}
        if state and "profiles" in state:
            try:
                age = (datetime.now(timezone.utc)-datetime.fromisoformat(state["created_at"].replace("Z","+00:00"))).total_seconds()
            except (KeyError, ValueError, TypeError, AttributeError):
                age = 999
            if -3 <= age <= 35:
                names = profile_registry.data.get("appliances", {})
                chosen = state.get("selected_kind")
                kind = state.get("load_kind")
                if chosen in names:
                    result.update(load_kind=chosen, recognition="Đã chọn "+names[chosen])
                elif state.get("relay_on") and state.get("pzem_status") == "ok" and kind in names:
                    result.update(load_kind=kind, recognition="Mẫu đo gần với "+names[kind])
                elif not kind and result.get("load_kind"):
                    result.update(load_kind="", recognition="Chưa nhận diện chắc chắn")
    return result



def fan_status():
    active = ingestor.fan_capture
    counts = db.rows("SELECT fan_speed, count(*) AS n FROM measurements WHERE fan_session IS NOT NULL GROUP BY fan_speed")
    return {"active": active, "counts": {r["fan_speed"]: r["n"] for r in counts}}


@app.post("/api/fan/capture", dependencies=[Depends(require_control)])
def set_fan_capture(body: dict):
    from uuid import uuid4
    from time import time
    speed = body.get("speed")
    if type(speed) is not int or not 0 <= speed <= 3:
        raise HTTPException(status_code=422, detail="Chọn số quạt từ 1 đến 3 hoặc 0 để dừng.")
    ingestor.fan_capture = {"id": uuid4().hex, "speed": speed, "start": time()} if speed else None
    return fan_status()


@app.get("/api/fan/data.csv")
def fan_csv():
    from io import StringIO
    buf = StringIO()
    cols = "fan_session,fan_speed,device_id,boot_session,sequence_no,measured_at,voltage_v,current_a,power_w,pf"
    writer = csv.writer(buf)
    writer.writerow(cols.split(","))
    for row in db.rows("SELECT " + cols + " FROM measurements WHERE fan_session IS NOT NULL ORDER BY id"):
        writer.writerow(row.values())
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition":"attachment; filename=senko-l1638.csv","Cache-Control":"no-store"})


@app.get("/api/device-profiles")
def device_profiles() -> dict:
    """Expose the configured appliance types and public dataset references."""
    return {
        "version": profile_registry.data.get("version", 1),
        "profiles": profile_registry.data.get("profiles", {}),
        "devices": profile_registry.data.get("devices", {}),
        "public_datasets": profile_registry.public_datasets(),
    }


@app.get("/api/summary")
def summary(device_id: str = Query("")) -> dict:
    if device_id:
        latest = db.one("SELECT * FROM measurements WHERE device_id=? ORDER BY received_at DESC LIMIT 1", (device_id,))
    else:
        latest = db.one("SELECT * FROM measurements ORDER BY received_at DESC LIMIT 1")
    devices = profile_registry.enrich_devices(db.rows("SELECT * FROM devices ORDER BY device_id"))
    return {"fan": fan_status(), "latest": latest, "devices": devices, "ai_ready": True, "web_control_enabled": settings.web_control_enabled}


@app.get("/api/measurements")
def measurements(device_id: str = Query(""), limit: int = Query(120, ge=1, le=1000)) -> list[dict]:
    if device_id:
        return db.rows("SELECT * FROM measurements WHERE device_id=? ORDER BY COALESCE(NULLIF(measured_at,''),received_at) DESC LIMIT ?", (device_id, limit))[::-1]
    return db.rows("SELECT * FROM measurements ORDER BY COALESCE(NULLIF(measured_at,''),received_at) DESC LIMIT ?", (limit,))[::-1]


@app.get("/api/alerts")
def alerts(limit: int = Query(20, ge=1, le=20), before_id: int | None = Query(None, ge=1)) -> dict:
    return db.alerts_page(limit, before_id)


@app.post("/api/alerts/{alert_id}/read")
def mark_alert_read(alert_id: str) -> dict:
    result = db.mark_alert_read(alert_id, datetime.now(timezone.utc).isoformat())
    if not result["found"]:
        raise HTTPException(status_code=404, detail="Cảnh báo không tồn tại")
    return result


@app.post("/api/alerts/read-all")
def mark_all_alerts_read() -> dict:
    return db.mark_all_alerts_read(datetime.now(timezone.utc).isoformat())


@app.post("/api/alerts/clear")
def clear_alerts(payload: dict) -> dict:
    if payload.get("confirm") != "CLEAR_ALERTS":
        raise HTTPException(status_code=400, detail="Cần xác nhận CLEAR_ALERTS")
    return db.clear_alerts()


@app.get("/api/energy/daily")
def daily_energy(device_id: str = Query("")) -> list[dict]:
    if device_id:
        rows = db.rows("""
          SELECT substr(COALESCE(measured_at, received_at), 1, 10) AS day,
                 ROUND(SUM(power_w) * 5.0 / 3600000.0, 6) AS energy_kwh
          FROM measurements WHERE device_id=? GROUP BY day ORDER BY day DESC LIMIT 7
        """, (device_id,))
    else:
        rows = db.rows("""
          SELECT substr(COALESCE(measured_at, received_at), 1, 10) AS day,
                 ROUND(SUM(power_w) * 5.0 / 3600000.0, 6) AS energy_kwh
          FROM measurements GROUP BY day ORDER BY day DESC LIMIT 7
        """)
    return rows[::-1]


@app.get("/api/cost/monthly")
def monthly_cost(month: str = Query(""), device_id: str = Query(""), price_vnd_per_kwh: float | None = Query(None, gt=0)) -> dict:
    selected_month = month or datetime.now(timezone.utc).strftime("%Y-%m")
    if not re.fullmatch(r"\d{4}-\d{2}", selected_month):
        raise HTTPException(status_code=400, detail="month phải có dạng YYYY-MM")
    price = price_vnd_per_kwh if price_vnd_per_kwh is not None else settings.electricity_price_vnd_per_kwh
    if device_id:
        rows = db.rows("""
          SELECT substr(COALESCE(measured_at, received_at), 1, 10) AS day,
                 ROUND(SUM(power_w) * ? / 3600000.0, 6) AS energy_kwh
          FROM measurements
          WHERE device_id=? AND substr(COALESCE(measured_at, received_at), 1, 7)=?
          GROUP BY day ORDER BY day
        """, (settings.sample_period_seconds, device_id, selected_month))
    else:
        rows = db.rows("""
          SELECT substr(COALESCE(measured_at, received_at), 1, 10) AS day,
                 ROUND(SUM(power_w) * ? / 3600000.0, 6) AS energy_kwh
          FROM measurements
          WHERE substr(COALESCE(measured_at, received_at), 1, 7)=?
          GROUP BY day ORDER BY day
        """, (settings.sample_period_seconds, selected_month))
    for row in rows:
        row["cost_vnd"] = round(float(row["energy_kwh"] or 0) * price)
    energy = round(sum(float(row["energy_kwh"] or 0) for row in rows), 6)
    return {"month": selected_month, "energy_kwh": energy, "unit_price_vnd_per_kwh": price, "cost_vnd": round(energy * price), "days": rows}


@app.get("/api/cost/daily")
def daily_cost(day: str = Query(""), device_id: str = Query(""), price_vnd_per_kwh: float | None = Query(None, gt=0)) -> dict:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        raise HTTPException(status_code=400, detail="day phải có dạng YYYY-MM-DD")
    price = price_vnd_per_kwh if price_vnd_per_kwh is not None else settings.electricity_price_vnd_per_kwh
    if device_id:
        row = db.one("""
          SELECT COUNT(*) AS samples, ROUND(SUM(power_w) * ? / 3600000.0, 6) AS energy_kwh
          FROM measurements WHERE device_id=? AND substr(COALESCE(measured_at, received_at),1,10)=?
        """, (settings.sample_period_seconds, device_id, day))
    else:
        row = db.one("""
          SELECT COUNT(*) AS samples, ROUND(SUM(power_w) * ? / 3600000.0, 6) AS energy_kwh
          FROM measurements WHERE substr(COALESCE(measured_at, received_at),1,10)=?
        """, (settings.sample_period_seconds, day))
    energy = float((row or {}).get("energy_kwh") or 0)
    return {"day": day, "samples": int((row or {}).get("samples") or 0), "energy_kwh": energy, "unit_price_vnd_per_kwh": price, "cost_vnd": round(energy * price)}


@app.get("/api/cost/range")
def range_cost(
    start_date: str = Query(...),
    end_date: str = Query(...),
    device_id: str = Query(""),
    price_vnd_per_kwh: float | None = Query(None, gt=0),
) -> dict:
    """Compute energy & estimated cost over inclusive [start_date..end_date] in Vietnam time (UTC+7)."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", start_date) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", end_date):
        raise HTTPException(status_code=400, detail="start_date và end_date phải có dạng YYYY-MM-DD")
    try:
        y1, m1, d1 = map(int, start_date.split("-"))
        y2, m2, d2 = map(int, end_date.split("-"))
        start_vn = datetime(y1, m1, d1, 0, 0, 0, tzinfo=VN_TZ)
        end_day_vn = datetime(y2, m2, d2, 0, 0, 0, tzinfo=VN_TZ)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Ngày không hợp lệ") from exc
    if end_day_vn < start_vn:
        raise HTTPException(status_code=400, detail="Ngày kết thúc phải lớn hơn hoặc bằng ngày bắt đầu")
    day_count = (end_day_vn.date() - start_vn.date()).days + 1
    if day_count > 366:
        raise HTTPException(status_code=400, detail="Khoảng ngày tối đa là 366 ngày")

    end_exclusive_vn = end_day_vn + timedelta(days=1)
    start_utc = start_vn.astimezone(timezone.utc)
    end_exclusive_utc = end_exclusive_vn.astimezone(timezone.utc)
    price = price_vnd_per_kwh if price_vnd_per_kwh is not None else settings.electricity_price_vnd_per_kwh

    sql_start = (start_utc - timedelta(days=1)).isoformat()
    sql_end = (end_exclusive_utc + timedelta(days=1)).isoformat()
    dev = str(device_id or "").strip()
    if dev:
        rows = db.rows(
            """
            SELECT power_w, COALESCE(NULLIF(measured_at,''), received_at) AS ts
            FROM measurements
            WHERE device_id=?
              AND COALESCE(NULLIF(measured_at,''), received_at) >= ?
              AND COALESCE(NULLIF(measured_at,''), received_at) <= ?
            """,
            (dev, sql_start, sql_end),
        )
    else:
        rows = db.rows(
            """
            SELECT power_w, COALESCE(NULLIF(measured_at,''), received_at) AS ts
            FROM measurements
            WHERE COALESCE(NULLIF(measured_at,''), received_at) >= ?
              AND COALESCE(NULLIF(measured_at,''), received_at) <= ?
            """,
            (sql_start, sql_end),
        )

    by_day: dict[str, dict[str, float | int]] = {}
    total_samples = 0
    total_watts = 0.0
    for row in rows:
        raw_ts = str(row.get("ts") or "").strip()
        if not raw_ts:
            continue
        try:
            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt_utc = dt.astimezone(timezone.utc)
        except ValueError:
            continue
        if start_utc <= dt_utc < end_exclusive_utc:
            day_key = dt_utc.astimezone(VN_TZ).strftime("%Y-%m-%d")
            pw = float(row.get("power_w") or 0.0)
            bucket = by_day.setdefault(day_key, {"samples": 0, "watts": 0.0})
            bucket["samples"] = int(bucket["samples"]) + 1
            bucket["watts"] = float(bucket["watts"]) + pw
            total_samples += 1
            total_watts += pw

    days_out: list[dict] = []
    for day_key in sorted(by_day.keys()):
        b = by_day[day_key]
        kwh = round(float(b["watts"]) * settings.sample_period_seconds / 3600000.0, 6)
        days_out.append({
            "day": day_key,
            "samples": int(b["samples"]),
            "energy_kwh": kwh,
            "cost_vnd": round(kwh * price),
        })

    has_data = total_samples > 0
    total_energy = round(total_watts * settings.sample_period_seconds / 3600000.0, 6) if has_data else None
    total_cost = round(total_energy * price) if total_energy is not None else None
    return {
        "start_date": start_date,
        "end_date": end_date,
        "day_count": day_count,
        "days_with_data": len(days_out),
        "has_data": has_data,
        "total_samples": total_samples,
        "energy_kwh": total_energy,
        "unit_price_vnd_per_kwh": price,
        "cost_vnd": total_cost,
        "timezone": "Asia/Ho_Chi_Minh",
        "days": days_out,
    }


@app.get("/api/measurements.csv")
def export_measurements(device_id: str = Query("")) -> StreamingResponse:
    params: tuple = (device_id,) if device_id else ()
    sql = "SELECT sample_id,device_id,boot_session,sequence_no,measured_at,received_at,voltage_v,current_a,power_w,energy_kwh,pf,relay_on,is_backfill,ai_score,fan_session,fan_speed FROM measurements"
    if device_id:
        sql += " WHERE device_id=?"
    sql += " ORDER BY COALESCE(measured_at,received_at) ASC"
    rows = db.rows(sql, params)
    output = StringIO()
    fields = ["sample_id", "device_id", "boot_session", "sequence_no", "measured_at", "received_at", "voltage_v", "current_a", "power_w", "energy_kwh", "pf", "relay_on", "is_backfill", "ai_score", "fan_session", "fan_speed"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    writer.writerows(rows)
    return StreamingResponse(iter(["\ufeff" + output.getvalue()]), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=energy_measurements.csv"})


@app.get("/api/schedules")
def schedules(device_id: str = Query("")) -> list[dict]:
    return db.list_schedules(device_id)


@app.get("/api/recurring-rules")
def recurring_rules(device_id: str = Query("")) -> list[dict]:
    return db.list_recurring_rules(device_id)


@app.post("/api/recurring-rules", dependencies=[Depends(require_control)])
def create_recurring_rule(body: dict) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    device_id = str(body.get("device_id", "")).strip()
    name = str(body.get("name", "")).strip()[:80]
    action = str(body.get("action", "")).upper()
    local_time = str(body.get("local_time", ""))
    days = body.get("weekdays")
    if not device_id or not name or action not in {"ON", "OFF"} or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", local_time):
        raise HTTPException(status_code=400, detail="Tên, thiết bị, hành động hoặc giờ không hợp lệ")
    if not isinstance(days, list) or not days or any(type(day) is not int or day not in range(7) for day in days):
        raise HTTPException(status_code=400, detail="Chọn ít nhất một thứ trong tuần (0=thứ Hai, 6=Chủ nhật)")
    if not db.one("SELECT device_id FROM devices WHERE device_id=?", (device_id,)):
        raise HTTPException(status_code=404, detail="Thiết bị không tồn tại")
    weekdays = ",".join(str(day) for day in sorted(set(days)))
    now = datetime.now(timezone.utc)
    return db.create_recurring_rule(device_id, name, action, local_time, weekdays,
                                    next_recurring_run(local_time, weekdays, now), now.isoformat())


@app.patch("/api/recurring-rules/{rule_id}", dependencies=[Depends(require_control)])
def toggle_recurring_rule(rule_id: int, body: dict) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    if type(body.get("enabled")) is not bool:
        raise HTTPException(status_code=400, detail="enabled phải là boolean")
    rule = db.one("SELECT * FROM recurring_rules WHERE id=?", (rule_id,))
    if not rule:
        raise HTTPException(status_code=404, detail="Kịch bản không tồn tại")
    next_at = next_recurring_run(rule["local_time"], rule["weekdays"]) if body["enabled"] else None
    db.set_recurring_enabled(rule_id, body["enabled"], next_at)
    return db.one("SELECT * FROM recurring_rules WHERE id=?", (rule_id,))


@app.put("/api/recurring-rules/{rule_id}", dependencies=[Depends(require_control)])
def update_recurring_rule(rule_id: int, body: dict) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    current = db.one("SELECT * FROM recurring_rules WHERE id=?", (rule_id,))
    if not current:
        raise HTTPException(status_code=404, detail="Kịch bản không tồn tại")
    device_id = str(body.get("device_id", current["device_id"])).strip()
    name = str(body.get("name", current["name"])).strip()[:80]
    action = str(body.get("action", current["action"])).upper()
    local_time = str(body.get("local_time", current["local_time"]))
    days = body.get("weekdays", [int(day) for day in current["weekdays"].split(",") if day != ""])
    if not device_id or not name or action not in {"ON", "OFF"} or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", local_time):
        raise HTTPException(status_code=400, detail="Tên, thiết bị, hành động hoặc giờ không hợp lệ")
    if not isinstance(days, list) or not days or any(type(day) is not int or day not in range(7) for day in days):
        raise HTTPException(status_code=400, detail="Chọn ít nhất một thứ trong tuần (0=thứ Hai, 6=Chủ nhật)")
    weekdays = ",".join(str(day) for day in sorted(set(days)))
    next_at = next_recurring_run(local_time, weekdays) if current["enabled"] else current["next_run_at"]
    db.update_recurring_rule(rule_id, name, action, local_time, weekdays, next_at)
    return db.one("SELECT * FROM recurring_rules WHERE id=?", (rule_id,))


@app.delete("/api/recurring-rules/{rule_id}", dependencies=[Depends(require_control)])
def delete_recurring_rule(rule_id: int) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt")
    if not db.delete_recurring_rule(rule_id):
        raise HTTPException(status_code=404, detail="Kịch bản không tồn tại")
    return {"deleted": True, "rule_id": rule_id}


@app.post("/api/schedules", dependencies=[Depends(require_control)])
def create_schedule(body: dict) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Hẹn giờ điều khiển đang tắt; bật WEB_CONTROL_ENABLED sau khi cấu hình xác thực")
    device_id = str(body.get("device_id", "")).strip()
    action = str(body.get("action", "OFF")).upper()
    if not device_id or action != "OFF":
        raise HTTPException(status_code=400, detail="Chỉ hỗ trợ hẹn giờ tắt OFF và cần device_id")
    try:
        run_at = datetime.fromisoformat(str(body["run_at"]).replace("Z", "+00:00"))
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=timezone.utc)
        run_at = run_at.astimezone(timezone.utc)
    except (KeyError, ValueError):
        raise HTTPException(status_code=400, detail="run_at không hợp lệ")
    if run_at <= datetime.now(timezone.utc):
        raise HTTPException(status_code=400, detail="Thời gian hẹn phải ở tương lai")
    return db.create_schedule(device_id, run_at.isoformat(), datetime.now(timezone.utc).isoformat(), action)


def _cancel_schedule_impl(schedule_id: int) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Hẹn giờ điều khiển đang tắt")
    row = db.one("SELECT status FROM schedules WHERE id=?", (schedule_id,))
    if not row:
        raise HTTPException(status_code=404, detail="Lịch tự tắt không tồn tại")
    if row["status"] == "sent_waiting_ack":
        raise HTTPException(status_code=409, detail="Lệnh tắt đã được gửi đi và đang chờ ổ cắm xác nhận, không thể hủy nữa.")
    if row["status"] != "pending":
        raise HTTPException(status_code=409, detail="Lịch này đã kết thúc hoặc đã hủy trước đó.")
    if not db.cancel_schedule(schedule_id):
        raise HTTPException(status_code=409, detail="Lệnh vừa được bộ lập lịch phát đi, không còn hủy được nữa.")
    return {"cancelled": True, "schedule_id": schedule_id}


@app.post("/api/schedules/{schedule_id}/cancel", dependencies=[Depends(require_control)])
def cancel_schedule_post(schedule_id: int) -> dict:
    return _cancel_schedule_impl(schedule_id)


@app.delete("/api/schedules/{schedule_id}", dependencies=[Depends(require_control)])
def cancel_schedule(schedule_id: int) -> dict:
    return _cancel_schedule_impl(schedule_id)


@app.delete("/api/schedules/{schedule_id}/remove", dependencies=[Depends(require_control)])
def remove_schedule_record(schedule_id: int) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Hẹn giờ điều khiển đang tắt")
    deleted, reason = db.delete_schedule_record(schedule_id)
    if deleted:
        return {"deleted": True, "schedule_id": schedule_id}
    if reason == "not_found":
        raise HTTPException(status_code=404, detail="Lịch tự tắt không tồn tại")
    if reason == "pending":
        raise HTTPException(status_code=409, detail="Hãy hủy lịch đang chờ trước khi xóa khỏi danh sách.")
    raise HTTPException(status_code=409, detail="Lệnh tắt đã gửi đi và đang chờ ACK, không thể xóa khỏi danh sách.")


@app.post("/api/data/clear")
def clear_data(body: dict) -> dict:
    if body.get("confirm") != "CLEAR":
        raise HTTPException(status_code=400, detail="Cần confirm=CLEAR để xóa dữ liệu")
    return {"cleared": db.clear_telemetry(), "model_kept": True}


def _publish_command(device_id: str, body: dict) -> dict:
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt trong bản demo")
    # This endpoint intentionally only publishes a command when explicitly enabled.
    if not bridge:
        raise HTTPException(status_code=503, detail="MQTT chưa kết nối")
    import json
    import uuid
    payload = dict(body)
    if str(payload.get("action", "")).upper() == "SET_PROFILE":
        key, rated = payload.get("profile"), payload.get("rated_w")
        if (device_id != "esp32-meter-02" or set(payload) != {"action","profile","rated_w"}
                or not isinstance(key,str) or type(rated) is not int
                or not ((key == "" and rated == 0) or
                        (key in profile_registry.data.get("appliances", {}) and rated >= 1))):
            raise HTTPException(422, "Loại tải hoặc công suất không hợp lệ.")
        record = db.one("SELECT last_state_json FROM devices WHERE device_id=?", (device_id,))
        status = json.loads(record["last_state_json"] or "{}") if record else {}
        now = datetime.now(timezone.utc)
        try:
            age = (now-datetime.fromisoformat(status["created_at"].replace("Z","+00:00"))).total_seconds()
        except (KeyError, TypeError, ValueError, AttributeError):
            age = 999
        if (not -3 <= age <= 35 or "profiles" not in status or not status.get("auto_limit")
                or status.get("relay_on") is not False or status.get("auto_trip_latched")):
            raise HTTPException(409, "Cần ESP32 trực tuyến, chế độ tự động và relay OFF, chưa bị khóa.")
        if key and rated + 50 > min(2500,status.get("hard_w",0)):
            raise HTTPException(422, "Công suất cộng 50 W vượt trần firmware.")
        payload = dict(action="SET_PROFILE", profile=key, rated_w=rated,
                       expires_at=(now+timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    elif str(payload.get("action", "")).upper() == "RESET_PROTECTION":
        if device_id != "esp32-meter-02" or set(payload) != {"action", "trip_id"}:
            raise HTTPException(422, "Yêu cầu đặt lại không hợp lệ")
        record = db.one("SELECT last_state_json FROM devices WHERE device_id=?", (device_id,))
        status = json.loads(record["last_state_json"] or "{}") if record else {}
        now = datetime.now(timezone.utc)
        try:
            age = (now - datetime.fromisoformat(status["created_at"].replace("Z", "+00:00"))).total_seconds()
        except (KeyError, TypeError, ValueError, AttributeError):
            age = 999
        if not status.get("reset_supported"):
            raise HTTPException(409, "Cần cập nhật firmware ESP32 để đặt lại trên web.")
        if (not -3 <= age <= 20 or not status.get("auto_trip_latched")
                or not status.get("reset_ready") or status.get("relay_on") is not False
                or not status.get("trip_id") or status["trip_id"] != payload["trip_id"]):
            raise HTTPException(409, "Trạng thái đã thay đổi hoặc chưa xác nhận tải đã tắt.")
        payload = dict(action="RESET_PROTECTION", trip_id=status["trip_id"],
                       expires_at=(now+timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    elif str(payload.get("action", "")).upper() == "SET_LIMIT":
        record = db.one("SELECT last_state_json FROM devices WHERE device_id=?", (device_id,))
        status = json.loads(record["last_state_json"] or "{}") if record else {}
        value = payload.get("limit_w")
        if device_id != "esp32-meter-02" or not status.get("hard_w"):
            raise HTTPException(409, "Chờ ESP32 kết nối với firmware hỗ trợ ngưỡng")
        if type(value) is not int or not 1 <= value <= min(status["hard_w"], 2500):
            raise HTTPException(422, "Ngưỡng công suất không hợp lệ")
        automatic = payload.get("auto_limit", False)
        if type(automatic) is not bool:
            raise HTTPException(422, "Chế độ ngưỡng không hợp lệ")
        if automatic or status.get("auto_limit"):
            live_cap_edit = automatic and status.get("auto_limit") is True and status.get("auto_cap_live") is True
            if ("auto_limit" not in status or status.get("auto_trip_latched")
                    or status.get("selected_kind") or (status.get("relay_on") is not False and not live_cap_edit)):
                raise HTTPException(409, "Cập nhật firmware rồi tắt tải và kiểm tra khóa bảo vệ.")
            if automatic and value != status.get("manual_w") and not status.get("auto_cap_edit"):
                raise HTTPException(409, "Cần nạp firmware hỗ trợ chỉnh mức trần tự động.")
        payload = dict(action="SET_LIMIT", limit_w=value, auto_limit=automatic,
                       expires_at=(datetime.now(timezone.utc)+timedelta(seconds=15)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    payload.setdefault("command_id", str(uuid.uuid4()))
    try:
        if not bridge.client.is_connected():
            bridge.client.reconnect()
        result = bridge.client.publish(
            f"energy/{device_id}/command", json.dumps(payload), qos=1
        )
        if result.rc != 0:
            raise RuntimeError(f"MQTT publish rc={result.rc}")
        result.wait_for_publish(timeout=3)
        if not result.is_published():
            raise RuntimeError("MQTT publish timeout")
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Không gửi được lệnh MQTT: {exc}") from exc
    return {"sent": True, "command_id": payload["command_id"]}


@app.post("/api/commands/", dependencies=[Depends(require_control)])
def command_default(body: dict) -> dict:
    """Backward-compatible target for an older cached dashboard bundle."""
    device = db.one("SELECT device_id FROM devices WHERE device_id LIKE 'esp32-meter-%' ORDER BY device_id LIMIT 1")
    if not device:
        raise HTTPException(status_code=404, detail="Chưa có thiết bị đo để điều khiển")
    return _publish_command(device["device_id"], body)


@app.post("/api/commands/{device_id}", dependencies=[Depends(require_control)])
def command(device_id: str, body: dict) -> dict:
    return _publish_command(device_id, body)


@app.get("/api/commands/{command_id}")
def command_status(command_id: str, device_id: str = "") -> dict:
    row = db.one("SELECT * FROM command_acks WHERE command_id=?", (command_id,))
    if not row:
        return {"command_id": command_id, "status": "pending", "acked": False}
    expected_device = device_id.strip() if isinstance(device_id, str) else ""
    if expected_device and row["device_id"] != expected_device:
        return {
            "command_id": command_id,
            "status": "mismatch",
            "acked": False,
            "expected_device_id": expected_device,
            "actual_device_id": row["device_id"],
        }
    return {
        "command_id": command_id,
        "status": "accepted" if row["accepted"] else "rejected",
        "acked": True,
        "accepted": bool(row["accepted"]),
        "reason": row["reason"],
        "executed_at": row["executed_at"],
        "relay_on": bool(row["relay_on"]),
        "device_id": row["device_id"],
    }


@app.post("/api/chat")
def chat(body: dict) -> dict:
    if not settings.chatbot_enabled:
        raise HTTPException(status_code=503, detail="Chatbot đang tắt trong cấu hình")
    message = str(body.get("message", "")).strip()
    if not message:
        raise HTTPException(status_code=400, detail="message không được để trống")

    session_id = str(body.get("session_id", "")).strip() or None
    if "ui_device_id" in body:
        ui_device_id = str(body.get("ui_device_id") or "").strip()
    else:
        ui_device_id = str(body.get("device_id") or "").strip()
    input_mode = "voice" if str(body.get("input_mode", "")).strip().lower() == "voice" else "text"

    result = chatbot.answer(
        message,
        session_id=session_id,
        ui_device_id=ui_device_id or None,
        input_mode=input_mode,
    )
    action = result.get("action") or {}
    # Legacy explicit confirm=true compatibility path (strictly requires explicit specific device)
    if result.get("intent") == "relay" and body.get("confirm") is True:
        target_id = str(action.get("device_id") or ui_device_id or "").strip()
        if not target_id:
            return {
                **result,
                "reply": "Cần chọn đúng một thiết bị cụ thể và xác nhận trên thẻ trước khi gửi lệnh.",
                "tts_text": normalize_vietnamese_tts("Cần chọn đúng một thiết bị cụ thể và xác nhận trên thẻ trước khi gửi lệnh."),
                "requires_confirmation": False,
                "command_sent": False,
            }
        sent = _publish_command(
            target_id,
            {
                "action": "SET_RELAY",
                "relay_on": bool(action.get("relay_on")),
                "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=8)).isoformat(),
            },
        )
        reply = f"Đã gửi lệnh {'bật' if action.get('relay_on') else 'tắt'}. Đang chờ ổ cắm xác nhận."
        return {
            **result,
            "reply": reply,
            "tts_text": normalize_vietnamese_tts(reply),
            "requires_confirmation": False,
            "command_sent": True,
            "device_id": target_id,
            **sent,
        }
    return result


@app.post("/api/chat/reset")
def reset_chat_session(body: dict) -> dict:
    session_id = str(body.get("session_id", "")).strip()
    if not session_id:
        return {"reset": True, "session_id": "", "cancelled_drafts": 0}
    return chatbot.reset_session(session_id)


@app.post("/api/chat/drafts/{draft_id}/confirm", dependencies=[Depends(require_control)])
def confirm_chat_draft(draft_id: str, body: dict) -> dict:
    if not settings.chatbot_enabled:
        raise HTTPException(status_code=503, detail="Chatbot đang tắt trong cấu hình")
    if not settings.web_control_enabled:
        raise HTTPException(status_code=403, detail="Điều khiển Web đang tắt trong cấu hình")

    session_id = str(body.get("session_id", "")).strip()
    if not session_id:
        raise HTTPException(status_code=400, detail="Thiếu session_id của phiên hội thoại.")

    overrides = body.get("overrides") if isinstance(body.get("overrides"), dict) else None
    code, draft, info = chatbot.claim_draft_for_confirm(draft_id, session_id, overrides)
    if code != 200 or draft is None:
        raise HTTPException(status_code=code, detail=info.get("detail", "Không thể xác nhận bản nháp"))

    if draft.kind == "relay":
        device_id = str(info["device_id"])
        relay_on = bool(info["relay_on"])
        display_name = str(info.get("display_name") or device_id)
        try:
            sent = _publish_command(
                device_id,
                {
                    "action": "SET_RELAY",
                    "relay_on": relay_on,
                    "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=8)).isoformat(),
                    "source": "assistant_draft",
                },
            )
        except HTTPException:
            chatbot.revert_draft_on_error(draft.draft_id)
            raise
        except Exception as exc:
            chatbot.revert_draft_on_error(draft.draft_id)
            raise HTTPException(status_code=503, detail=f"Không gửi được lệnh: {exc}") from exc

        outcome = {
            "confirmed": True,
            "kind": "relay",
            "draft_id": draft.draft_id,
            "device_id": device_id,
            "display_name": display_name,
            "relay_on": relay_on,
            "command_id": sent["command_id"],
            "status": "waiting_ack",
            "message": f"Đã gửi lệnh {'bật' if relay_on else 'tắt'} cho {display_name}. Đang chờ ổ cắm xác nhận…",
        }
        outcome["tts_text"] = normalize_vietnamese_tts(outcome["message"])
        chatbot.record_draft_outcome(draft.draft_id, command_id=sent["command_id"], result=outcome)
        return outcome

    if draft.kind == "recurring_schedule":
        device_id = str(info["device_id"])
        display_name = str(info.get("display_name") or device_id)
        name = str(info["name"])
        on_time = str(info["on_time"])
        off_time = str(info["off_time"])
        days = list(info["weekdays"])
        weekdays_csv = ",".join(str(d) for d in days)
        now = datetime.now(timezone.utc)
        try:
            on_rule = db.create_recurring_rule(
                device_id,
                f"{name} · Bật",
                "ON",
                on_time,
                weekdays_csv,
                next_recurring_run(on_time, weekdays_csv, now),
                now.isoformat(),
            )
            off_rule = db.create_recurring_rule(
                device_id,
                f"{name} · Tắt",
                "OFF",
                off_time,
                weekdays_csv,
                next_recurring_run(off_time, weekdays_csv, now),
                now.isoformat(),
            )
        except Exception as exc:
            chatbot.revert_draft_on_error(draft.draft_id)
            raise HTTPException(status_code=500, detail=f"Không lưu được kịch bản: {exc}") from exc

        outcome = {
            "confirmed": True,
            "kind": "recurring_schedule",
            "draft_id": draft.draft_id,
            "device_id": device_id,
            "display_name": display_name,
            "name": name,
            "on_time": on_time,
            "off_time": off_time,
            "weekdays": days,
            "timezone": "Asia/Ho_Chi_Minh",
            "rules": [on_rule, off_rule],
            "next_run_at": on_rule.get("next_run_at"),
            "message": f"Đã lưu lịch “{name}” cho {display_name}: bật lúc {on_time}, tắt lúc {off_time}.",
        }
        outcome["tts_text"] = normalize_vietnamese_tts(outcome["message"])
        chatbot.record_draft_outcome(draft.draft_id, result=outcome)
        return outcome

    chatbot.revert_draft_on_error(draft.draft_id)
    raise HTTPException(status_code=400, detail="Loại bản nháp không được hỗ trợ.")


@app.post("/api/chat/drafts/{draft_id}/cancel")
def cancel_chat_draft(draft_id: str, body: dict) -> dict:
    session_id = str(body.get("session_id", "")).strip()
    if not session_id:
        raise HTTPException(status_code=400, detail="Thiếu session_id của phiên hội thoại.")
    code, payload = chatbot.cancel_draft(draft_id, session_id)
    if code != 200:
        raise HTTPException(status_code=code, detail=payload.get("detail", "Không thể hủy bản nháp"))
    return payload


@app.get("/api/stt/status")
def stt_status() -> dict:
    return stt_service.status()


@app.post("/api/stt/transcribe")
async def transcribe_audio(
    request: FastAPIRequest,
    audio: UploadFile = File(...),
    duration_sec: float | None = Form(default=None),
) -> dict:
    """Transcribe a short Vietnamese voice recording without logging audio or transcript."""
    limit = stt_service.max_bytes
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = await audio.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise SttError(
                    413,
                    "stt_audio_too_large",
                    f"Đoạn ghi âm vượt quá dung lượng tối đa ({limit / (1024 * 1024):.1f} MB). Hãy nói ngắn hơn.",
                )
            chunks.append(chunk)
    except SttError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.detail}) from exc
    finally:
        await audio.close()

    audio_bytes = b"".join(chunks)
    forwarded_for = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    client_ip = forwarded_for or (request.client.host if request.client else "unknown")

    try:
        return stt_service.transcribe(
            audio_bytes=audio_bytes,
            content_type=audio.content_type,
            filename=audio.filename,
            duration_sec=duration_sec,
            client_key=client_ip,
        )
    except SttError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.detail}) from exc

