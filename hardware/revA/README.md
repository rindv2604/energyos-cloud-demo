# PCB điều khiển hạ áp EnergyOS RevA

`EnergyOS_IoT_RevA.kicad_pro`, `.kicad_sch` và `.kicad_pcb` là thiết kế KiCad hiện tại. Relay, PZEM và Hi-Link lắp ngoài bo qua J1/J2/J3. Không có đường AC trên PCB điều khiển. Bản này **chưa đủ điều kiện đặt sản xuất**: footprint ESP32/TFT, mức UART, nguồn và cơ khí chưa xác nhận.

`EnergyOS.pretty`, `EnergyOS.kicad_sym`, `fp-lib-table`, `sym-lib-table` là thư viện đi cùng project. `generate_schematic.py` và `generate_pcb.py` tạo lại thiết kế từ nguồn; không chạy lại khi đang có chỉnh sửa chưa lưu trong KiCad. Báo cáo mới nhất: `reports/LOW_VOLTAGE_COMPLETION_2026-12-03.md`. Ảnh hai mặt: `exports/lv_top.png`, `exports/lv_bottom.png`.

Các bản nháp/concept trước RevA đã được chuyển ra khỏi project chạy. `erc_report.txt` và `drc_report.txt` là kết quả kiểm tra tại lần tạo file cuối, không thay cho kiểm tra sau khi sửa tiếp.
