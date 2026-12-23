# Kiểm tra thiết kế RevA — 2026-12-03

## Nguồn đầu vào

- `doc-final/Danh sách linh kiện.docx` đã đọc trực tiếp: đúng 1 ESP32 CP2102, PZEM V3.0 100A, CT PZCT-02, relay RY-RL5V101, HLK-PM01, ST7735S, 2 B3F-4055, LED 5mm, TMB12A05, SOPOKA T32.
- `doc-final/project tham khảo.docx` là yêu cầu chức năng, không phải datasheet định mức.
- `config.py`, `config.example.py`, `main.py`, `display.py` của MicroPython đã đối chiếu. Relay GPIO26 active-low; PZEM RX16/TX17 UART 9600 8N1; TFT SCK18/MOSI23/CS5/DC21/RST22; nút 32/33 kéo lên; LED2; buzzer25. `display.py` khởi tạo MISO19 nhưng không có chân màn tương ứng. GPIO không phải số chân vật lý của module.
- `final/hardware/reports/INPUT_AUDIT_2026-12-03.md` và `kicad-skill/pcb-layout-design-main/SKILL.md` đã đọc. Bản nháp cũ giữ nguyên.

## Phép kiểm tra đã chạy trên tệp KiCad

| Tệp | Lệnh/công cụ | Kết quả | Giới hạn |
|---|---|---|---|
| `EnergyOS_IoT_RevA.kicad_sch` | KiCad CLI 10.0.8 `sch export netlist` và `sch export pdf` | Thành công; 12 symbol điện, 49 dây | Các symbol module có chân logic, chưa phải số cọc vật lý |
| `EnergyOS_IoT_RevA.kicad_sch` | KiCad CLI `sch erc` | 13 mục: 10 lỗi, 3 cảnh báo | Nguồn TFT/buzzer, nguồn AC, PE, PZEM sense còn chưa chốt |
| `EnergyOS_IoT_RevA.kicad_pcb` | KiCad CLI `pcb drc --schematic-parity --refill-zones` | 0 vi phạm hình học; 0 pad hở trong 4 footprint hiện có; 8 thiếu footprint khi so schematic | Không phải PCB toàn hệ thống |
| `EnergyOS_IoT_RevA_concept.kicad_pcb` | KiCad CLI `pcb drc --refill-zones` | 0 vi phạm hình học, **12 kết nối chưa đi dây**; 12 footprint nhưng 8 là khung giả định | Concept khác tên schematic nên parity không chạy; pin module chưa đo |
| `EnergyOS_IoT_RevA_concept.kicad_pcb` | KiCad CLI `pcb export pdf` | Xuất ảnh top thành công | Không chứng minh cơ khí hoặc 3D |

Kiểm kê bằng `pcbnew` trên concept: 12 footprint, 63 pad kể cả nút/LED/điện trở, 39 đoạn track; 23 net code gồm net rỗng, tức 22 net có tên. Có 13 tên net xuất hiện trên track; điều này **không** đồng nghĩa 13 net đã nối hoàn toàn, vì GND vẫn còn các nhánh hở. Báo cáo DRC là nguồn để kiểm 12 cặp kết nối đang thiếu.

Các báo cáo gốc: `../erc_report.txt`, `../drc_report.txt`, `../concept_drc_report.txt`. Không tắt kiểm tra để làm sạch DRC. Zero hình học chỉ áp dụng cho đối tượng hiện có; 12 kết nối thiếu và 8 footprint giả định chặn hoàn thành.

## Kiểm tra kiến trúc và quy tắc

- Bo 180 × 120 mm, hai lớp là **mục tiêu**, chưa chứng minh vừa hộp. Không có vị trí lỗ gá, vùng anten và cửa lắp được xác nhận.
- `EnergyOS_IoT_RevA_concept.kicad_pcb` chỉ dùng pad chức năng và kích thước ước lượng; các đường đã nối là tín hiệu hạ áp theo firmware. Tọa độ nằm ở `../concept_logical_pad_coordinates.csv`.
- Chưa có đường AC. HLK cấp nguồn nhánh song song trước relay trong sơ đồ chức năng, không mắc nối tiếp tải. Chưa chốt cọc COM/NO/NC, cọc PZEM, PE, bảo vệ AC, định mức toàn đường tải, cách ly, hãng PCB hay stackup. Default track/clearance trong project không được xem là quy tắc đã duyệt.
- 3D/cơ khí: **CHƯA KIỂM THỬ** cho module/hộp thật; model và kích thước đúng module chưa có. Không kết luận lắp vừa hay an toàn từ concept.
- Không xuất Gerber/drill để đặt sản xuất.

## Trạng thái các giai đoạn

| Giai đoạn | Trạng thái | Tệp | Việc chặn |
|---|---|---|---|
| BOM/GPIO | HOÀN THÀNH ở mức chức năng | `../BOM_SYSTEM.csv`, `GPIO_PIN_MAPPING.csv` | Chân header vật lý chưa xác nhận |
| Datasheet | ĐANG THỰC HIỆN | `DATASHEET_REGISTER.csv`, `../datasheets/` | Nhiều module không có tài liệu đúng bo/lô |
| Schematic | ĐANG THỰC HIỆN | `../EnergyOS_IoT_RevA.kicad_sch` | ERC 13, AC/nguồn/buzzer chưa chốt |
| Footprint | CHỜ DỮ LIỆU | `FOOTPRINT_VERIFICATION.csv` | 8 module concept chưa có footprint thật |
| PCB placement | ĐANG THỰC HIỆN | `../EnergyOS_IoT_RevA_concept.kicad_pcb` | Hộp và lỗ gá chưa đo |
| Routing | CHƯA ĐẠT | Concept PCB | 12 kết nối chưa đi dây, AC không đi dây |
| ERC/DRC | CHƯA ĐẠT | Báo cáo gốc | ERC lỗi, parity 8 footprint, concept 12 hở |
| 3D/Mechanical | CHỜ DỮ LIỆU | `MEASUREMENT_REQUEST.md` | Thiếu mô hình/kích thước thực |
| Manufacturing | CHƯA ĐẠT | Không xuất Gerber/drill | Chưa đủ điện, cơ khí, quy tắc và review an toàn |
