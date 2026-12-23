# EnergyOS RevA: bo điều khiển hạ áp riêng

Ngày kiểm tra: 2026-12-03. Dự án mở bằng KiCad 10.0.8. Kích thước đường bao đang là mục tiêu 180 × 120 mm, **chưa phải kích thước cơ khí chốt**. Không có đường AC trên PCB chính. Relay, PZEM và HLK-PM01 nằm ngoài PCB; phần AC, CT, ổ cắm và bảo vệ phải có hồ sơ riêng trước khi đấu lắp.

## Bảng pad đầu nối trên PCB

Đã chọn footprint thư viện KiCad 10 `Connector_JST`: `B3B-XH-A` (J1), `B4B-XH-A` (J2), `B2B-XH-A` (J3), dạng đứng, bước 2,50 mm. Các footprint được sao vào `EnergyOS.pretty`, gán đúng pad 1…n và đặt trên PCB ở vùng mép trái. JST công bố dòng danh định 3 A với dây AWG 22, dải dây AWG 30–22, PCB dày 1,6 mm; **phải kiểm tra mã linh kiện thực mua, housing, chân crimp và hướng cắm** trước khi chốt sản xuất. Dòng 3 A là định mức của họ connector, không phải khả năng cấp nguồn của HLK. Nguồn HLK-PM01 danh định 5 V, 0,6 A, 3 W.

| PCB | Pad | Net KiCad | Dây tới chức năng module ngoài PCB | Trạng thái |
|---|---:|---|---|---|
| J1 | 1 | `5V_ISOLATED` | Relay VCC | Chức năng đã chốt, vị trí cọc trên module chưa xác minh |
| J1 | 2 | `RELAY_CTL_ACTIVE_LOW` | Relay IN; ESP32 GPIO26 | Firmware dùng active-low; ngưỡng IN 3,3 V và trạng thái boot cần đo |
| J1 | 3 | `GND_DC` | Relay GND | Chức năng đã chốt |
| J2 | 1 | `5V_ISOLATED` | PZEM 5V giao tiếp | Chức năng đã chốt |
| J2 | 2 | `GND_DC` | PZEM GND giao tiếp | Chức năng đã chốt |
| J2 | 3 | `PZEM_TX_RAW` | PZEM TX; dự kiến tới GPIO16 RX **sau ghép mức** | Chưa nối điện tới ESP32; mức TX chưa xác minh |
| J2 | 4 | `ESP17_TO_PZEM_RX` | PZEM RX; ESP32 GPIO17 TX | Điện áp HIGH được PZEM nhận chưa xác minh |
| J3 | 1 | `5V_ISOLATED` | HLK-PM01 đầu ra +5 V DC | Không chứa đầu vào AC của HLK |
| J3 | 2 | `GND_DC` | HLK-PM01 đầu ra 0 V DC | Không nối với N của điện lưới |

**Pad PCB khác vị trí chân/cọc trên module.** Không dùng số 1/2/3/4 ở bảng này làm thứ tự cọc của relay, PZEM hay HLK. Phải đối chiếu nhãn thực trên module và đo thông mạch từng dây trước khi cắm.

## Phần đã bố trí/đi dây

- PCB chính có 7 footprint: J1/J2/J3, S1/S2, D1/R1. Không có footprint thân relay, PZEM hoặc HLK.
- Đã đi dây đồng 0,6 mm cho `5V_ISOLATED` giữa pad 1 của J3, J2 và J1. `GND_DC` dùng vùng đồng mặt sau; các nút và LED có đường tín hiệu cục bộ như bản trước.
- Chưa đặt socket ESP32 do chưa đo kích thước bo CP2102 38 chân và chưa xác minh hàng chân vật lý. Chưa đặt TFT và buzzer do chưa chốt cơ khí/nguồn/mạch kích. Vì vậy chưa thể đi dây GPIO26, GPIO16/17 hoặc SPI đến module.
- J2 pad 3 cố ý không nối thẳng tới GPIO16. Cần đo biên độ UART TX PZEM và chọn/kiểm chứng mạch ghép mức trước khi nối. Không dùng đường tắt để làm ERC trông sạch.
- Nhãn chức năng J1/J2/J3 in ở `F.SilkS`; phải kiểm tra cỡ chữ, hướng cắm và vùng che bởi housing trên mẫu PCB thực.

## Kiểm tra thực tế

| Kiểm tra | Kết quả trên file hiện tại |
|---|---|
| KiCad | CLI `10.0.8` |
| Schematic | Generator tạo 13 symbol, 46 dây/nhãn cục bộ |
| PCB | 7 footprint, 11 track, 1 vùng đồng |
| ERC | 9 vấn đề: 7 error, 2 warning. GPIO16 chưa được lái, TFT VDD/BLK và buzzer còn hở, hai nhãn cô lập. Xem `erc_report.txt` |
| DRC + schematic parity | 0 vi phạm hình học, 0 pad chưa nối theo DRC; 3 lỗi thiếu footprint U1, DS1, BZ1. Xem `drc_report.txt`. Số 0 pad chưa nối **không** có nghĩa toàn hệ thống đã nối xong |
| Xuất ảnh | `exports/lv_top.png`, `exports/lv_bottom.png` từ PDF plot KiCad; chỉ là ảnh bo đang phát triển |

## Cần xác nhận trước layout hoàn chỉnh

1. Kích thước bo ESP32 CP2102 thật: số chân mỗi hàng, khoảng cách hai hàng, bước chân, kích thước thân bo, mép USB và anten; ảnh hai mặt. Số GPIO trong firmware **không phải** số pad đầu cắm.
2. TFT ST7735S: thứ tự chân thực, VDD/BLK 3,3 V hay 5 V, kiểu kích đèn nền, kích thước cửa sổ lắp.
3. PZEM: biên độ TX/RX ở đầu giao tiếp, yêu cầu ghép mức với ESP32, thứ tự chân thật trên terminal/harness. J2 TX chưa nối GPIO16 vì điểm này.
4. Relay: mức IN tương thích 3,3 V khi VCC=5 V, phản ứng khi ESP32 reset/boot/chưa cấu hình GPIO26. Cần kiểm tra không đóng tải ngoài ý muốn.
5. Ngân sách dòng 5 V: đo ESP32, PZEM, relay, TFT/BLK, LED, buzzer ở trạng thái xấu nhất; tổng và dòng khởi động phải dưới 0,6 A của HLK, có dự phòng.
6. Kích thước lòng hộp, vị trí lỗ bắt vít, khoảng cách tới module AC, đường đi dây và cách cố định/giảm lực kéo; hiện CHƯA ĐO.
7. Bộ connector JST thật: mã header, housing và terminal crimp; kiểm tra lắp vừa và cỡ dây. Footprint mới được đối chiếu số pad/bước chân trong thư viện KiCad, chưa đối chiếu vật mua.

## Tài liệu đấu AC riêng

`AC_WIRING_HOLD.md` ghi phạm vi cần thiết kế/kiểm tra. Không có sơ đồ nối điện lưới đã xác minh trong PCB này. Không xuất Gerber hoặc drill cho sản xuất ở trạng thái hiện tại.

Nguồn kỹ thuật: [JST XH datasheet](https://www.jst-mfg.com/product/pdf/eng/eXH.pdf), [HLK-PM01 của nhà sản xuất](https://www.hlktech.net/index.php?cateid=730&id=105). KiCad footprint là bản thư viện cài cùng KiCad 10.0.8.
