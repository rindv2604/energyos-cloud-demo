# EnergyOS — ổ cắm IoT giám sát điện năng

ESP32 đọc PZEM, xử lý ngưỡng và điều khiển relay tại chỗ. FastAPI nhận dữ liệu qua MQTT. Các mô hình phát hiện bất thường cũ chỉ lưu để tham khảo. AI hiện dùng cho nhận diện tải và dự báo điện năng.

## Sáu loại tải bổ sung

Sạc điện thoại, laptop, ấm siêu tốc, máy tính để bàn, nồi cơm điện và tủ lạnh dùng chung ổ ESP32. Khi relay OFF, trong chế độ tự động, chọn loại tải và nhập công suất đầu vào tối đa theo nhãn. Xem trước ngưỡng cộng 50 W rồi nhấn Áp dụng. Thao tác này không bật relay. Lựa chọn áp dụng cho lần bật tiếp theo, hết hạn sau 2 phút nếu chưa bật, kết thúc khi ngắt relay hoặc khởi động lại.

ESP32 lưu trung bình 3 mẫu W, A và PF ổn định vào appliance_samples.json, một mẫu đại diện cho mỗi loại. Mẫu mới cùng loại ghi đè mẫu cũ. Không có dữ liệu huấn luyện sẵn cho sáu loại này. Gợi ý tên không làm tăng ngưỡng, cần chọn lại trước mỗi lần dùng ngưỡng riêng. Nhiều chế độ hoạt động và mức tải tương tự có thể gây nhầm lẫn. Loại tải có trong danh sách không xác nhận ổ chịu được công suất hay dòng khởi động tương ứng.

## Ngưỡng và phân tích

**Tự động theo tải (thử nghiệm)**

- Chọn ổ ESP32 thật, tắt relay, mở khóa điều khiển và nhấn Bật tự động theo tải. Chế độ và ngưỡng thủ công được lưu trên bo. Chuyển về thủ công để dùng lại ngưỡng đã lưu.
- Sau khi tải bắt đầu tiêu thụ, ESP32 xét 3 mẫu liên tiếp có độ chênh tối đa 2 W trong 5 mẫu đầu. Ngưỡng bằng công suất tối đa khai báo cộng 50 W. Đèn dùng 20 + 50 = 70 W. Quạt dùng 47 + 50 = 97 W, với điều kiện 39–49 W, 0,16–0,25 A, PF 0,91–1 và số đo nhất quán. Mới có mẫu quạt thật ở số 1 khoảng 41 W. Vùng gần 47 W là ngoại suy. Đây là nhận diện theo đặc trưng điện, có thể nhầm tải khác.
- Khi chưa nhận diện, ngưỡng tự động là giá trị nhỏ hơn giữa ngưỡng thủ công và 25 W. Không tự nâng ngưỡng lần nữa trong cùng phiên. Tắt relay trước khi đổi tải. Không dùng chế độ này thay bảo vệ phần cứng. Chỉ một ổ vật lý, tên hiển thị thay đổi theo tải, không thay đổi đích MQTT.


- Sau khi cập nhật firmware, chọn ổ thật và lưu ngưỡng nguyên theo W. Chờ trạng thái từ ESP32. Cài đặt lưu trong power_limit.txt. Chỉ thay đổi ngưỡng khi nhận SET_LIMIT hợp lệ. Trước lần lưu đầu tiên ngưỡng trùng trần W của firmware.
- Chu kỳ mục tiêu 5 giây. Đếm 10 mẫu vượt liên tục, khoảng 45 giây giữa mẫu đầu và cuối. Mẫu bằng hoặc thấp hơn, lỗi đọc, gián đoạn, thay ngưỡng hoặc đổi trạng thái relay sẽ xóa bộ đếm. Vượt trần W hoặc A ngắt ngay ở mẫu hợp lệ đầu tiên. Sau khi tự ngắt, kiểm tra nguyên nhân rồi chọn **Điều khiển tải → Đặt lại bảo vệ**. Firmware mới chỉ nhận lệnh cho đúng lần tự ngắt khi relay OFF và PZEM vừa đo 0 W, 0 A. Giữ nguyên ngưỡng và trạng thái OFF. Khóa nằm trong RAM nên khởi động lại cũng xóa khóa. Lịch đã đặt vẫn có hiệu lực.
- Giới hạn phần mềm lấy giá trị thấp hơn giữa cấu hình bo và 2500 W, 10 A tương ứng. Chưa xác minh định mức toàn bộ phần cứng. Việc đọc cảm biến, Wi-Fi và MQTT có thể bị trễ. Không dùng thay bảo vệ điện chuyên dụng.
- Cảnh báo trên web và thông báo trình duyệt cần trang đang chạy, mạng và quyền hệ điều hành. Chưa có máy chủ Web Push khi đóng trang.
- Nhận diện thử nghiệm một tải ổn định. ai/load_centers.json lưu trung vị W, A, PF của 31 mẫu đèn 16–20 W từ lamp-review/cloud.csv (235–278) và 46 mẫu quạt 39–43 W trong 51 mẫu cuối của phiên đo ngày 21/12/2026 UTC (bản sao cục bộ). Ba mẫu phải cùng gần một tâm với khoảng cách Euclid chuẩn hóa theo 3 W, 0,035 A và 0,10 PF không quá 1. Hai tải có đặc trưng giống nhau có thể bị nhầm. Chưa kiểm định độ chính xác độc lập.
- Hồi quy Ridge theo thứ trong tuần dùng chênh lệch công tơ trong ngày giờ Việt Nam. Trong 60 ngày cần 7 ngày có độ phủ ít nhất 23 giờ 55 phút, không mất mẫu trên 15 phút, không giảm bộ đếm và ngày mới nhất cách tối đa 7 ngày. Nhân tổng dự báo tháng tới với đơn giá cố định trên web. SQLite tạm thời sẽ mất lịch sử khi môi trường bị tạo lại.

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
