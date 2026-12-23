# Rà soát đầu vào schematic/PCB ổ cắm IoT — 03-12-2026

**Phạm vi:** chỉ đọc hồ sơ, kiểm tra file/công cụ; **không chỉnh sửa thiết kế PCB**. Đã đọc `kicad-skill/pcb-layout-design-main/SKILL.md` và các mục liên quan trong `references/pcb-layout-design-guidelines.md`, `layout-and-mechanics.md`, `manufacturing-and-kicad.md`. Không dùng trị số ví dụ của skill làm quy tắc dự án.

## Hồ sơ đầu vào thực tìm thấy

Không tìm thấy thư mục tên `inputs` dưới `Lab_Exercises`, `kicad-skill/pcb-layout-design-main` hoặc `final`. Vì thế chưa thể khẳng định đã đọc đủ bộ hồ sơ mà yêu cầu gọi là `inputs`. Nguồn thay thế thực có:

| Tệp | Nội dung đã đọc | Giá trị dùng cho thiết kế |
|---|---|---|
| `doc-final/Danh sách linh kiện.docx` | Danh mục/mã module, mô tả nối dây; 10 ảnh nhúng | BOM khởi đầu; ảnh/chú thích chưa đủ số đo chân và cọc |
| `doc-final/project tham khảo.docx` | Mô tả chức năng và kịch bản; 5 ảnh nhúng | Yêu cầu chức năng; số 245 W/3.200 W và trip 2.500 W/12 A là ví dụ/cấu hình, không phải định mức linh kiện |
| `doc-final/project.txt` | Hai URL sản phẩm tham khảo | Tham khảo tính năng, không phải datasheet linh kiện của mạch |
| `final/firmware/esp32_meter/micropython/config.example.py` | GPIO và ngưỡng firmware | Ánh xạ **GPIO logic**; không xác nhận vị trí chân trên đầu cắm ESP32 |
| `final/hardware/*.kicad_*`, các README và script | Các bản nháp của phiên làm việc trước | Không xem là schematic/footprint đã kiểm chứng |

## BOM theo tên đã cung cấp

| Linh kiện | Số lượng được xác nhận | Tình trạng |
|---|---:|---|
| ESP32 CP2102 DevKit chạy MicroPython | **1** | Người dùng chốt một ESP32; số chân/vị trí đầu cắm cần đối chiếu bo thật |
| PZEM-004T V3.0 – 100 A | 1 theo danh mục | Mã PCB/đầu nối thực CẦN XÁC NHẬN |
| CT PZCT-02 | 1 theo danh mục | Tương thích/đầu dây/chiều lắp CẦN XÁC NHẬN |
| Relay module RY-RL5V101 | 1 theo danh mục | COM/NO/NC, mức kích và định mức module CẦN XÁC NHẬN |
| Hi-Link HLK-PM01 | 1 theo danh mục | Chân vật lý/cấp bảo vệ đầu vào CẦN XÁC NHẬN |
| Ổ cắm SOPOKA T32 ba cửa | 1 theo danh mục | Kích thước, cọc L/N/PE, dòng định mức CẦN XÁC NHẬN |
| TFT ST7735S 1,8 inch | 1 theo danh mục | Thứ tự chân, VDD/BLK, kích thước/lỗ CHƯA ĐO |
| Nút B3F-4055 | **2** (ON, OFF) | Loại/hướng lắp trên nắp CẦN XÁC NHẬN |
| LED đỏ 5 mm | 1 theo danh mục | Điện trở kèm theo có nêu nhưng trị số/kiểu gói CHƯA CHỐT |
| Buzzer TMB12A05 | 1 theo danh mục | Loại chủ động/thụ động, điện áp, mạch kích CẦN XÁC NHẬN |
| Đầu nối dây AC, dây tải, module ↔ PCB | **Số lượng CHƯA XÁC NHẬN** | Chưa có mã, bước chân, định mức hoặc phương án dây |

Không thêm module hoặc nhân đôi ESP32. BOM không có bảng số lượng/footprint chính thức cho tất cả đầu nối; số 1 ở các dòng “theo danh mục” là diễn giải của danh sách một hệ thống, cần xác nhận khi lập BOM sản xuất.

## Thông tin đã xác nhận

| Mục | Chứng cứ | Giới hạn |
|---|---|---|
| Firmware MicroPython dùng GPIO26 relay, RX16/TX17 PZEM, TFT SCK18/MOSI23/CS5/DC21/RST22, ON32/OFF33, LED2, buzzer25 | `config.example.py` và `config.py` | Đây là **số GPIO**, không phải số vị trí chân 1–38 của DevKit hoặc số pad trên PCB |
| Firmware đặt relay active-low | `RELAY_ACTIVE_HIGH=False` | Mức kích của đúng module mua chưa được đo/xác nhận |
| Kích thước bo mục tiêu 180 × 120 mm | Yêu cầu người dùng ở phiên trước; mép bo nháp trong KiCad | Kích thước lòng hộp và vị trí bắt vít CHƯA ĐO |
| Bo dự kiến hai lớp | Thảo luận phiên trước và file PCB có F.Cu/B.Cu | Stackup, đồng dày, nhà chế tạo chưa chọn |

## Mâu thuẫn hoặc cần kiểm tra

| Mục | Quan sát | Trạng thái/tác động |
|---|---|---|
| Mô tả “Hi-Link → PZEM → tải + relay” trong BOM | Cách viết như mắc nối tiếp, nhưng HLK là nhánh cấp nguồn 5 V cho điều khiển; không được suy ra đấu nối tiếp với tải | **CẦN XÁC NHẬN** sơ đồ điện AC, điểm lấy mẫu điện áp PZEM, đường L/N/PE và bảo vệ |
| PZEM BOM V3.0 – 100 A, ảnh minh họa PCB từng ghi V1.0 | Mã phiên bản PCB và chức năng cọc không suy được từ phiên bản thương mại | **CẦN XÁC NHẬN** trên bo thật |
| Ngưỡng firmware 12 A/2.500 W sau 10 giây; ảnh relay trước đây có chữ 10 A | Có nguy cơ ngưỡng lớn hơn định mức tiếp điểm/module; ảnh chưa thay datasheet đúng lô | **CẦN XÁC NHẬN** định mức toàn đường tải, bảo vệ phần cứng và ngưỡng phù hợp; không coi auto-trip phần mềm là bảo vệ duy nhất |
| Bản nháp ESP32 hai hàng socket cách 25,4 mm | Do script trước đặt tạm, không phải kích thước đo của bo CP2102 đang dùng | **CHƯA ĐO**; footprint hiện có không được chốt |
| `EnergyOS_Preliminary.kicad_sch` | Có hình/ghi chú nhưng **0 symbol điện** | Chưa có schematic nguyên lý để ERC/netlist đối chiếu |
| `EnergyOS_Module_Trial.kicad_pcb` | Có một số net/nét đi dây cục bộ, nhiều chân module chưa gán net | Chưa đồng bộ với schematic hoàn chỉnh |

## Thiếu dữ liệu ảnh hưởng schematic

| Dữ liệu cần | Trạng thái | Vì sao cần |
|---|---|---|
| Sơ đồ AC đầu vào, L/N/PE, bảo vệ, tiếp điểm relay, điểm đo áp PZEM, CT ôm dây nào | **CẦN XÁC NHẬN** | Xác lập topology đúng; Hi-Link không mắc nối tiếp với tải |
| Pinout chức năng và thứ tự cọc của relay RY-RL5V101/PZEM V3.0 đang có | **CẦN XÁC NHẬN** | Không tự gán COM/NO/NC hoặc bốn cọc PZEM |
| Mức TTL PZEM TX/RX, ngưỡng IN của relay, điện áp TFT VDD/BLK | **CẦN XÁC NHẬN** | Quyết định ghép mức/driver; GPIO ESP32 3,3 V |
| Loại buzzer, dòng LED, R1, nguồn 5 V tổng và mạch kích | **CẦN XÁC NHẬN** | Quyết định linh kiện phụ và công suất nguồn |
| Định mức ổ cắm/relay/dây/cầu đấu và bảo vệ phần cứng | **CẦN XÁC NHẬN** | Không thể xác nhận đường công suất từ ngưỡng firmware |
| Bảng GPIO ↔ vị trí chân vật lý trên đúng ESP32 CP2102 | **CẦN XÁC NHẬN** | Tránh đảo hai hàng đầu cắm; giữ nguyên GPIO firmware |

## Thiếu dữ liệu ảnh hưởng footprint/cơ khí

| Dữ liệu cần | Trạng thái |
|---|---|
| Ảnh vuông góc hai mặt từng bo thật, thước mm cùng mặt phẳng | **CHƯA CÓ** |
| Dài/rộng/cao module; tâm/lỗ vít; bước và đường kính chân; vị trí cọc, USB, màn, jumper; hướng cắm/tháo | **CHƯA ĐO** |
| Lòng hộp L×W×H, trụ vít, cửa ổ cắm/TFT/nút/LED/buzzer, dây vào, giới hạn chiều cao và bán kính uốn dây | **CHƯA ĐO** |
| Footprint tùy biến được đối chiếu với mẫu thật/print 1:1 | **CHƯA CÓ** |
| Nhà sản xuất PCB, vật liệu, đồng dày, khoan/lỗ, yêu cầu cách điện và lắp ráp | **CẦN XÁC NHẬN** |

## Tệp KiCad và khả năng công cụ đã kiểm tra

| Kiểm tra | Kết quả thực tế |
|---|---|
| `D:\Program Files\KiCad\10.0\bin\kicad-cli.exe version` | Chạy thành công: **10.0.8** |
| Python của KiCad `import pcbnew; pcbnew.Version()` | Chạy thành công: **10.0.8**; đọc được bốn file `.kicad_pcb` hiện có |
| KiCad IPC Python (`kicad_ipc`, `kipy`) trong Python đi kèm | `find_spec` trả **False**; **chưa xác minh IPC với phiên editor đang mở**, không tuyên bố hỗ trợ chỉnh sửa live |
| `EnergyOS_Preliminary.kicad_sch` | 1 file; 0 symbol điện, 16 text item; không có netlist nguyên lý |
| `EnergyOS_Preliminary.kicad_pcb` | 0 footprint, 0 track; khung/vùng bố trí minh họa |
| `EnergyOS_Interface_DRAFT.kicad_pcb` | 8 footprint đầu nối, 0 track, 18 net kể cả net 0; không phải bo cắm nguyên module |
| `EnergyOS_Module_Seat_DRAFT.kicad_pcb` | 8 footprint, 0 track; socket ESP32/TFT và linh kiện nhỏ; module AC chỉ là khung ghi chú |
| `EnergyOS_Module_Trial.kicad_pcb` | 8 footprint, 9 track, 6 net kể cả net 0; không có footprint PZEM/relay/HLK thực |
| ERC trên schematic nháp bằng `kicad-cli sch erc` | Chạy: 0 vi phạm, **vì 0 symbol điện**; báo cáo tạm `%TEMP%/energyos_audit_erc.txt` |
| DRC trên PCB trial bằng `kicad-cli pcb drc` | Chạy: 0 vi phạm, 0 unconnected **trong các net đã gán**; báo cáo tạm `%TEMP%/energyos_audit_drc.txt`; nhiều chân chưa gán net nên không xác nhận toàn mạch |
| Project/rules | Có `EnergyOS_Module_Trial.kicad_pro`, không thấy `.kicad_dru`; `track_widths=[]`, netclass Default 0,2 mm là trạng thái hiện có, **không phải quy tắc đã chốt** |

KiCad PCB hiện có không phải project schematic ↔ PCB đồng bộ hoàn chỉnh. Không có Gerber sản xuất được xác nhận.

KiCad 10 có [tài liệu về `pcbnew` Python và scripting console](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html) và [tùy chọn bật IPC API](https://docs.kicad.org/10.0/en/kicad/kicad.pdf). Đây là khả năng của phần mềm theo tài liệu; phiên này mới **thử API `pcbnew` ngoại tuyến**, chưa thử điều khiển phiên editor qua IPC. [Tài liệu DRC KiCad](https://docs.kicad.org/10.0/en/pcbnew/pcbnew.html) nêu kiểm tra theo quy tắc và netlist/schematic; các chân chưa có net hoặc sơ đồ chưa có symbol không thể được xác nhận chỉ bằng kết quả 0 lỗi.

## Phương án hệ thống bo đế

**Khuyến nghị giai đoạn chuẩn bị:** bo điều khiển **chỉ hạ áp** đặt ESP32 CP2102, TFT, hai nút, LED/điện trở, buzzer/driver và đầu nối tín hiệu phù hợp. HLK-PM01, PZEM/CT, relay và ổ cắm là cụm điện lưới/đo tải riêng trong hộp, nối theo sơ đồ AC được xác nhận; nguồn **5 V cách ly** và UART/relay control đi tới bo điều khiển. Cần xác nhận cách ly/mức giao tiếp và độ an toàn của từng module thực, không suy từ tên module.

Nếu người dùng muốn **cắm cả HLK, PZEM và relay lên cùng bo đế**, bo đó không còn là “PCB chỉ hạ áp”: có thành phần điện lưới và tiếp điểm AC nằm trên/áp sát PCB dù đường AC dùng dây. Phải thiết kế miền AC, khoảng cách cách điện, khe/rào, cố định cơ khí, đầu nối và bảo vệ theo điều kiện sản phẩm; chưa đủ dữ liệu để chốt layout đó.

## Thứ tự công việc đề xuất

1. Gom đúng hồ sơ `inputs` (nếu có ở nơi khác), chụp/đo module và hộp; lập BOM có số lượng, mã phiên bản và datasheet đúng lô.
2. Chốt topology AC và bảo vệ bằng sơ đồ nguyên lý; chốt mức điện áp giao tiếp và nguồn; đối chiếu ngưỡng trip với định mức phần cứng.
3. Lập sơ đồ KiCad có symbol thật, **một ESP32**, GPIO đúng firmware; tách chức năng GPIO và vị trí chân module; chạy ERC có ý nghĩa.
4. Tạo/chọn footprint đúng linh kiện thật; in 1:1 đối chiếu chân/lỗ, đo chiều cao, hướng cắm; khóa vị trí nắp/cửa/lỗ theo số đo.
5. Chốt PCB hạ áp riêng hay bo có miền AC; chọn nhà sản xuất/stackup/quy tắc hiệu lực; mới bắt đầu đặt linh kiện và đi dây.
6. Đồng bộ schematic–PCB, chạy DRC/unconnected/3D và rà lại lắp ráp, bảo vệ; chỉ xuất Gerber khi dữ liệu điện/cơ và các phép kiểm tra đạt.

**Việc làm ngay được:** chuẩn hóa BOM, vẽ schematic chức năng có đánh dấu chân chưa rõ, và lập bảng đo/ảnh cần thu. **Chưa thể chốt:** chân vật lý, footprint module, đường AC, bố trí cơ khí và PCB đặt sản xuất.
