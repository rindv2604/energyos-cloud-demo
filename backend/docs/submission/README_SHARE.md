# EnergyOS — bản chia sẻ phần mềm

Bản ZIP gồm Web Dashboard, FastAPI, MQTT, AI và bộ phát dữ liệu MQTT bằng Python. Cần Windows, Python 3.13, Docker Desktop và Internet để cài thư viện. Cloudflare Tunnel là tùy chọn để mở Web trên điện thoại.

Giải nén ZIP. Mở CMD trong thư mục vừa giải nén rồi chạy:

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
docker compose up -d mqtt
```

Mở CMD thứ hai tại cùng thư mục:

```cmd
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Mở `http://127.0.0.1:8000`. Mở CMD thứ ba để phát dữ liệu demo:

```cmd
.venv\Scripts\python.exe -m backend.simulator.live_mqtt --profile demo --interval 5 --cycle-seconds 75 --seconds 0
```

Chọn **ESP32 Meter mô phỏng** trên Web. Các giá trị 245 W, 720 W và 3200 W chỉ là dữ liệu demo. Dừng bằng Ctrl+C.

Để mở trên điện thoại, cài `cloudflared` rồi chạy trong CMD khác:

```cmd
powershell -NoProfile -ExecutionPolicy Bypass -File backend\ops\scripts\quick_tunnel.ps1 -Port 8000
```

Khi hiện URL HTTPS, mở CMD mới để tạo QR:

```cmd
.venv\Scripts\python.exe -X utf8 backend\ops\scripts\qr_from_url.py
start "" frontend\qr\qr_https.png
```

Giữ backend và tunnel chạy trong lúc truy cập. Mỗi lần tạo tunnel mới, tạo lại QR. Nếu muốn dùng API Gemini, tự thêm `GEMINI_API_KEY` vào file `.env` tạo từ `.env.example`. Không chia sẻ file `.env` hoặc dữ liệu đo thật.
