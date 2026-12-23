# Sơ đồ kiến trúc bản một ESP32

Đây là kiến trúc mặc định của đồ án: một ESP32 duy nhất đo PZEM, điều khiển
relay, hiển thị TFT và nhận nút ON/OFF tại hộp. MQTT là đường điều khiển từ
Dashboard; ESP-NOW và bo remote thứ hai không thuộc bản chạy mặc định.

```mermaid
flowchart LR
  subgraph BOX[Ổ cắm IoT · vùng điều khiển thấp áp]
    ESP[ESP32 DevKit\nMeter + Relay Safety + UI]
    PZEM[PZEM-004T v3.0\nUART Modbus RTU]
    RELAY[Relay 1 kênh\nCOM / NO]
    BULB[Bóng đèn ảo\nphản hồi sau NO]
    TFT[TFT ST7735\n128x160 xoay ngang]
    BTN[Nút ON / OFF]
    LED[LED trạng thái + R220]
    BUZZ[Buzzer]
    PROFILE[Nút profile\n245 / 720 / 3200 W]
    PZEM -- "TX → GPIO16 / RX → GPIO17" --> ESP
    ESP -- GPIO26 --> RELAY
    RELAY -- "NO / thấp áp mô phỏng" --> BULB
    RELAY -- "LOAD_FEEDBACK" --> PZEM
    BTN --> ESP
    PROFILE --> PZEM
    ESP --> TFT
    ESP --> LED
    ESP --> BUZZ
  end

  ESP <-->|Wi-Fi · MQTT| MQTT[ Mosquitto Broker ]
  MQTT <--> API[FastAPI + SQLite\nIsolation Forest]
  API <--> WEB[Web Dashboard\nAI / biểu đồ / điều khiển / lịch]
  WEB --> PHONE[Điện thoại HTTPS\nQuick Tunnel tùy chọn]

  AC[Hi-Link AC/DC\nnguồn điều khiển] --> ESP
  MAINS[Điện lưới / tải thật\nchỉ triển khai an toàn] --> RELAY
```

## Ranh giới mô phỏng và phần cứng

- Wokwi chạy một `esp32dev` với PZEM Custom Chip, relay module, bóng đèn
  framebuffer, TFT ST7735, nút tại chỗ, LED và buzzer. Các profile công suất
  là dữ liệu giả lập do PZEM chip trả lời Modbus, không phải định mức của tải.
- `relay:NO` là nguồn duy nhất cho `LOAD_FEEDBACK` và bóng đèn. Khi relay mở,
  ESP32/TFT vẫn được cấp nguồn điều khiển nhưng dòng, công suất và kWh của tải
  về 0; hình bóng tắt.
- Phần cứng thật phải tách vùng điện lưới khỏi vùng thấp áp, dùng Hi-Link AC/DC
  và relay/contactor phù hợp. Không suy ra khả năng vận hành 220 V từ kết quả
  Wokwi. Biến thể PZEM 10 A/100 A hoặc loại CT thực tế chưa được xác nhận.
- AI chỉ phát cảnh báo `ai_anomaly`. Luật auto-trip trên ESP32 mới được phép
  ngắt relay và khóa ON; AI không gửi lệnh relay.
