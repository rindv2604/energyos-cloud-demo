# EnergyOS — ổ cắm IoT giám sát điện năng

Dự án hiện dùng **một ESP32 chạy MicroPython**, PZEM, relay và Web Dashboard. AI Isolation Forest chạy ở backend để cảnh báo, không tự điều khiển relay. Mã Wokwi và ESP32 Remote đã được bỏ khỏi project chạy hiện tại.

## Cấu trúc dự án

| Thư mục | Nội dung |
|---|---|
| `frontend/` | Dashboard HTML/CSS/JavaScript và ảnh QR HTTPS tạo khi cần. FastAPI phục vụ phần này tại `/`. |
| `backend/` | FastAPI, SQLite, MQTT, cấu hình broker, script vận hành, bộ mô phỏng MQTT **không phải Wokwi** và test. |
| `firmware/` | Mã MicroPython nạp bằng Thonny cho một ESP32. |
| `hardware/` | Schematic và PCB KiCad, hồ sơ phần cứng và thiết kế cơ khí FreeCAD. |
| `ai/` | Dataset UCI/PZEM, model Isolation Forest, huấn luyện, đánh giá, cấu hình profile và báo cáo. |

Ở gốc chỉ giữ cấu hình chung (`.env`, `.env.example`, `docker-compose.yml`, `requirements.txt`), README và môi trường Python `.venv` đã cài. `.venv` là thư mục ẩn chứa thư viện để chạy, không phải mã nguồn.

## Chạy trên Windows PowerShell

Mở PowerShell tại `final/`. Nếu chưa có `.venv`, chạy:

```powershell
.\backend\ops\scripts\install.ps1
```

Khởi động MQTT broker (cần Docker Desktop đang chạy):

```powershell
docker compose up -d mqtt
docker compose ps
```

Mở PowerShell khác tại `final/`, chạy Web + API:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Mở `http://127.0.0.1:8000`. ESP32 thật phải kết nối Wi-Fi và dùng địa chỉ broker mà nó truy cập được; không dùng `localhost` trong `firmware/micropython/config.py` để chỉ máy tính từ ESP32.

## Kiểm tra phần mềm

```powershell
& .\.venv\Scripts\python.exe -m pytest backend\tests -q
& .\.venv\Scripts\python.exe -m backend.simulator.run_demo
& .\.venv\Scripts\python.exe -m ai.evaluate
```

`backend.simulator` là bộ phát MQTT/test bằng Python, **không phải Wokwi**. Chỉ chạy bộ phát MQTT liên tục khi không có ESP32 thật dùng cùng `device_id`:

```powershell
& .\.venv\Scripts\python.exe -m backend.simulator.live_mqtt --profile realistic --interval 5
```

## AI, điện thoại và QR

- Dataset/model nằm trong `ai/`. Model UCI là nghiên cứu trên điện tổng hộ gia đình, không mặc định dùng cho cảnh báo thiết bị thật. Cấu hình profile ở `ai/device_profiles.json`.
- Script Quick Tunnel: `.\backend\ops\scripts\quick_tunnel.ps1 -Port 8000`. URL mới được lưu tại `frontend/qr/public_url.txt`.
- Tạo QR sau khi tunnel đã có URL: `& .\.venv\Scripts\python.exe backend\ops\scripts\qr_from_url.py`. Ảnh được tạo tại `frontend/qr/qr_https.png`. Quick Tunnel chỉ chuyển Web HTTPS, không chuyển cổng MQTT.
- `firmware/micropython/README.md` hướng dẫn nạp bằng Thonny. PCB KiCad ở `hardware/revA/` đang phát triển, chưa phải bản sẵn sàng sản xuất.

SQLite thật ở `backend/data/energy.db` và các model/dataset hiện có được giữ lại. Không đưa `.env` hoặc `firmware/micropython/config.py` chứa thông tin riêng vào gói công khai.
