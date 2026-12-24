# MicroPython firmware cho ESP32 Meter

Thư mục này là firmware hiện dùng cho **một ESP32 Meter**. Mã Wokwi,
PlatformIO và Remote đã được tách khỏi project chạy hiện tại.

## Bản Flespi đang dùng trên ESP32

Bo ESP32 Generic đang chạy MicroPython v1.29.0. Để đủ RAM kết nối TLS,
máy tính biên dịch trước mã nguồn `main.py` thành `thonny/energyos.mpy`.
Tệp `thonny/main.py` chỉ khởi động chương trình. Nạp nhầm `main.py`
ở thư mục gốc có thể gây lỗi thiếu bộ nhớ khi ESP32 kết nối Flespi.

Nếu chỉ đổi Wi-Fi hoặc token, sửa `config.py` trên máy rồi nạp lại riêng
tệp này. Dùng `python configure_flespi.py` để thay token mà không hiện
token trong cửa sổ dòng lệnh. Giữ kín `config.py` và các bản sao của nó.

Khi sửa mã nguồn `main.py`, mở PowerShell tại thư mục chứa tệp này và chạy

```powershell
python -m pip install mpy-cross==1.29.0.post2
python build_esp32.py
```

1. Trong Thonny chọn MicroPython (ESP32) và đúng cổng USB của bo.
2. Chép `config.py`, `mqtt_simple.py`, `mqtt_flespi_ca.der`, `pzem004t.py`
   và `display.py` vào thư mục gốc trên ESP32 nếu nạp lần đầu.
3. Mở thư mục `thonny` trên máy và chép **ba tệp bên trong** vào
   thư mục gốc trên bo, `rf1.bin` và `energyos.mpy` trước rồi `main.py` sau.
4. Khởi động lại bo. Kiểm tra log `Clock synchronized` và
   `MQTT connected to mqtt.flespi.io:8883`.

Khi thử riêng ESP32 bằng USB, nếu PZEM chưa trả lời thì firmware vẫn
gửi trạng thái `state` khoảng 15 giây một lần với `pzem_status` là
`unavailable`. Chỉ bản tin `measurement` mới có số đo. Mẫu có
`is_backfill` là dữ liệu gửi bù từ bộ nhớ.

## Phương án trước đây dùng Mosquitto trong mạng nội bộ

Mở `config.py` và điền đúng:

```python
WIFI_SSID = "ten-hotspot-cua-ban"
WIFI_PASSWORD = "mat-khau-it-nhat-8-ky-tu"
MQTT_HOST = "192.168.137.1"
MQTT_PORT = 1883
```

ESP32 phải kết nối cùng mạng Wi-Fi với máy tính chạy Mosquitto/backend.

### Nạp bằng Thonny khi dùng Mosquitto nội bộ

1. Cài firmware MicroPython cho đúng loại ESP32 một lần trong Thonny.
2. Chọn `Run → Stop/Restart backend` và chọn interpreter `MicroPython (ESP32)`.
3. Mở thư mục này trong Explorer của Thonny.
4. Chép lên ESP32 các file `main.py`, `config.py`, `mqtt_simple.py`,
   `pzem004t.py` và `display.py`.
5. Bấm `Run current script` hoặc reset ESP32.

`main.py` sẽ tự chạy sau khi reset. Cửa sổ Shell của Thonny phải hiện Wi-Fi,
MQTT và các dòng `sample #...`.

## Giao tiếp với backend

Firmware giữ nguyên các topic:

```text
energy/esp32-meter-02/measurement
energy/esp32-meter-02/measurement_ack
energy/esp32-meter-02/state
energy/esp32-meter-02/alert
energy/esp32-meter-02/command
energy/esp32-meter-02/command_ack
```

Nếu chưa nối mạch TFT, có thể đặt `USE_TFT = False` trong `config.py`; việc
đo PZEM, relay, MQTT và dashboard vẫn chạy.

Nếu PZEM báo timeout, kiểm tra UART: PZEM TX nối vào GPIO16 (RX ESP32), PZEM
RX nối vào GPIO17 (TX ESP32), và phải nối chung GND.
