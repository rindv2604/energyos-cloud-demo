# Ngân sách nguồn và giao tiếp — RevA

HLK-PM01 là nguồn danh định 5 V / 3 W. Dòng danh định tính từ nhãn: `3 W / 5 V = 0,6 A`. Đây là giới hạn nguồn tham chiếu, **không phải** kết luận hệ thống đủ nguồn. Tổng dòng liên tục/khởi động của các module đang dùng chưa đo. Nhánh HLK lấy AC trước relay theo topology đề xuất; không nối tiếp với tải.

| Tải DC | Nguồn dự kiến | Dòng liên tục | Dòng đỉnh | Trạng thái |
|---|---|---|---|---|
| ESP32 CP2102 DevKit | 5 V vào bo, ổn áp 3,3 V trên bo CẦN XÁC NHẬN | CHƯA ĐO | CHƯA ĐO | Kiểm khả năng cấp 5 V ngoài khi USB đang cắm |
| PZEM giao tiếp TTL | 5 V? CẦN XÁC NHẬN | CHƯA ĐO | CHƯA ĐO | Không coi chân 5V là nguồn ra |
| Relay module | 5 V theo tên module, jumper/JD_VCC CẦN XÁC NHẬN | CHƯA ĐO | CHƯA ĐO | Mức IN1 active-low của firmware chưa được chứng minh trên module |
| TFT ST7735S breakout | VDD/BLK CẦN XÁC NHẬN | CHƯA ĐO | CHƯA ĐO | Không nối 5 V tùy đoán |
| LED + R1 đề xuất | GPIO 3,3 V | ~3,9 mA nếu Vf LED = 2,0 V và R = 330 Ω | CHƯA ĐO | `I=(3,3-2,0)/330`; Vf thực và điện trở chưa chốt |
| Buzzer TMB12A05 | Điện áp/driver CẦN XÁC NHẬN | CHƯA ĐO | CHƯA ĐO | Không nối trực tiếp GPIO25 nếu vượt dòng cho phép |

Điều kiện chốt nguồn: đo/đọc đúng datasheet từng phần, cộng dòng liên tục và dòng khởi động, so với 600 mA và biên dự phòng có căn cứ; kiểm sự tương tác giữa cổng USB và chân 5 V của đúng bo CP2102. [Espressif DevKitC V4](https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32/esp32-devkitc/user_guide.html) ghi ba cách cấp nguồn loại trừ nhau trên **bo chính hãng này**; chưa chứng minh bo CP2102 của người dùng có mạch nguồn giống nó.

UART PZEM ở firmware là 9600 8N1, TX/RX nối chéo. Điện áp mức cao TX của đúng PZEM và ngưỡng RX chưa xác minh; chưa thể chốt bộ chia/ghép mức. SPI màn dùng SCK18, MOSI23, CS5, DC21, RST22; MISO19 chỉ khởi tạo trong mã, chưa có đầu màn. GPIO5 và GPIO2 có thể ảnh hưởng khởi động ESP32 tùy mạch ngoại vi, cần kiểm trên bo thật. Nút 32/33 dùng pull-up nội bộ và nhấn xuống GND theo `main.py`.

Ngưỡng auto-trip firmware 12 A / 2.500 W trong 10 giây không dùng để suy ra định mức relay, ổ cắm, dây hoặc mức bảo vệ phần cứng.
