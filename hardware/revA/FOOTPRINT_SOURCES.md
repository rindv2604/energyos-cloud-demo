# Nguồn footprint RevA

Ba footprint trong `EnergyOS.pretty/` là bản sao **chưa chỉnh sửa** từ thư viện KiCad 10.0.8 đi kèm bản cài tại `D:\Program Files\KiCad\10.0\share\kicad\footprints`:

- `Button_Switch_THT.pretty/SW_SPST_Omron_B3F-40xx.kicad_mod` → S1, S2. Dòng B3F-4055 có trong [datasheet Omron B3F](https://components.omron.com/us-en/datasheet_pdf/A070-E1.pdf); chưa kiểm tra bộ nút thực với footprint in tỷ lệ 1:1.
- `LED_THT.pretty/LED_D5.0mm.kicad_mod` → D1. Generic, bước chân LED thực CHƯA ĐO.
- `Resistor_THT.pretty/R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal.kicad_mod` → R1. Trị số 330 Ω là lựa chọn tạm, thân điện trở thực CHƯA ĐO.

Giữ tên gốc để truy xuất nguồn; `EnergyOS.pretty` và `fp-lib-table` giúp mở project độc lập với đường dẫn thư viện tuyệt đối của máy này. Bản quyền và giấy phép thư viện gốc theo KiCad Library; khi phân phối cần kèm thông tin giấy phép tương ứng.
