# AI Isolation Forest

`models/` là model nghiên cứu UCI-235; `legacy_models/` chứa model cũ và model theo thiết bị nếu đã huấn luyện. `datasets/public/` là dữ liệu công khai, `datasets/processed/` là dữ liệu đã xử lý, `datasets/real_pzem/` chứa bản xuất SQLite hiện tại được đánh dấu **chưa xác minh nguồn phần cứng**. Không ghi đè model hoặc dữ liệu thật khi dọn thư mục.

Chạy từ gốc `final/`:

```powershell
& .\.venv\Scripts\python.exe -m ai.evaluate
& .\.venv\Scripts\python.exe -m ai.predict --json '{"power_w":245,"current_a":1.1,"pf":0.97,"power_delta_w":0}'
& .\.venv\Scripts\python.exe -m ai.export_pzem
```

Chỉ huấn luyện lại khi cần, vì lệnh này ghi model thử nghiệm:

```powershell
& .\.venv\Scripts\python.exe -m ai.train
```

AI chỉ phát cảnh báo. Relay tự ngắt theo ngưỡng tại ESP32. Model UCI không thay cho model được hiệu chỉnh bằng dữ liệu PZEM của từng thiết bị. Xem `docs/AI_ISOLATION_FOREST_REPORT_FULL.md` và `device_profiles.json`.
