# EnergyOS · Ổ cắm IoT giám sát điện năng

ESP32 chạy MicroPython, đọc PZEM và trao đổi dữ liệu với FastAPI qua MQTT. Dashboard hiển thị số đo, lịch điều khiển và cảnh báo. Mô hình One-Class SVM của đèn đang ở giai đoạn thử nghiệm. Không dùng kết quả AI làm cơ chế bảo vệ điện.

| Thư mục | Nội dung |
| --- | --- |
| [frontend](frontend) | Dashboard, trợ lý, giọng nói và giao diện di động |
| [backend](backend) | FastAPI, MQTT, SQLite, lịch, mô phỏng, kiểm thử và công cụ vận hành |
| [firmware](firmware/micropython) | Mã MicroPython, TFT, PZEM và công cụ biên dịch cho Thonny |
| [ai](ai) | Dữ liệu mẫu, huấn luyện, đánh giá và model |
| [hardware](hardware/revA) | KiCad Rev A, schematic, PCB, thư viện, BOM và báo cáo kiểm tra |

## Chạy thử trên máy

Dùng Python theo [.python-version](.python-version). Ví dụ với PowerShell từ thư mục gốc, trên bản sao mới.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
~~~

Mở http://127.0.0.1:8000/. Dùng npm ci và npm run build để dựng frontend cho Vercel. Kiểm tra đích API trong [vercel.json](vercel.json) trước khi triển khai bản riêng. Cấu hình Render nằm trong [render.yaml](render.yaml).

Giữ WEB_CONTROL_ENABLED=false khi thử giao diện. Tạo cấu hình riêng cho MQTT, mã điều khiển và các dịch vụ AI. Không commit .env hay firmware/micropython/config.py. Xem [hướng dẫn firmware](firmware/micropython/README.md) và [cấu hình mẫu](firmware/micropython/config.example.py). Có thể tạo lại energyos.mpy bằng build_esp32.py.

## Các phiên bản và dữ liệu

Thư mục gốc dùng mã triển khai cloud. [local-overrides](local-overrides) chứa các tệp khác biệt của bản chạy nội bộ. Để phục hồi bản nội bộ, chép nội dung thư mục này đè vào một bản sao riêng của dự án và xem [LOCAL.md](LOCAL.md). Chỉ dùng bản nội bộ trong môi trường thử nghiệm riêng.

Dữ liệu đèn đã bỏ thời gian, định danh phiên gốc và thông tin vận hành riêng. Mẫu lamp-review chỉ phục vụ thử nghiệm ngoại tuyến. Dữ liệu quạt tham khảo được tính theo từng giây từ [BidyutPi](https://doi.org/10.17632/5jp4r7nnpw.1) của Suvam Ghosh, Pallav Dutta, Rumpa Saha và Sourin Bhattacharya, theo [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Nguồn dữ liệu UCI và quy trình xử lý nằm trong [ai](ai/README.md). Không kèm kho dữ liệu thô bên thứ ba hay cơ sở dữ liệu đang vận hành.

PCB là bản thiết kế đang xác minh. Xem [các hạng mục cần kiểm tra](hardware/revA/reports) trước khi sử dụng.
