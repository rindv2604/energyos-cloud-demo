# EnergyOS — mã nguồn đồ án một ESP32 MicroPython

Project hiện gồm firmware MicroPython cho một ESP32 Meter, backend FastAPI, giao diện Web, MQTT, AI, simulator MQTT bằng Python, test, báo cáo và dataset UCI. Firmware dùng trên bo thật nằm ở `firmware/micropython/`. Không có bo Remote hoặc Wokwi trong project chạy hiện tại.

## Chuẩn bị

- Windows, Python 3.13, Docker Desktop và Thonny nếu nạp ESP32 thật.
- Tạo `.env` từ `.env.example` trong thư mục gốc. Không gửi API key trong bài nộp.
- Sửa `firmware/micropython/config.py` theo Wi-Fi và IP máy chạy Mosquitto của người dùng trước khi nạp bằng Thonny. Tham khảo `README.md` trong cùng thư mục firmware.

## Chạy phần mềm trên CMD

Tại thư mục vừa giải nén:

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d mqtt
```

CMD thứ hai:

```cmd
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Mở `http://127.0.0.1:8000`. Có thể chạy bộ phát MQTT Python nếu chưa nạp bo thật:

```cmd
.venv\Scripts\python.exe -m simulator.live_mqtt --profile demo --interval 5 --cycle-seconds 75 --seconds 0
```

Chọn `ESP32 Meter mô phỏng` trên Web. Để kiểm thử mã nguồn:

```cmd
.venv\Scripts\python.exe -m pytest -q
```

## Dữ liệu AI

Dataset UCI gốc ở `ai/datasets/public/individual_household_electric_power_consumption.zip`, dữ liệu đã xử lý ở `ai/datasets/processed/uci_235_features.csv.gz`. SQLite hiện hành ở `backend/data/energy.db`; cân nhắc loại dữ liệu cá nhân khi tạo gói nộp riêng. Báo cáo AI đầy đủ ở `ai/docs/AI_ISOLATION_FOREST_REPORT_FULL.md`.
