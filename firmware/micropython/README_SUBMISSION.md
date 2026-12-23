# Nạp ESP32 Meter bằng Thonny

Với bản Flespi dùng TLS, xem các bước trong [README.md](README.md). Dùng hai tệp trong thư mục `thonny` cho chương trình chính. Không nộp `config.py` hay các bản sao chứa mật khẩu hoặc token. Dùng `config.example.py` làm mẫu.

## Nếu dùng Mosquitto nội bộ

Trước khi nạp, sửa `config.py` theo Wi-Fi và địa chỉ IP máy chạy Mosquitto.

Trong Thonny, chọn interpreter MicroPython (ESP32), nạp `main.py`, `config.py`, `mqtt_simple.py`, `pzem004t.py` và `display.py` lên ESP32. Reset bo để `main.py` tự chạy. Xem Shell của Thonny để kiểm tra Wi-Fi, MQTT và dòng `sample #...`.

PZEM TX nối GPIO16, PZEM RX nối GPIO17 và nối chung GND. Relay trong cấu hình mẫu ở GPIO26, kích mức thấp. Xác nhận mức kích trên module thật trước khi dùng tải điện.
