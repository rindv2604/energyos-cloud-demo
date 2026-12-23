# Kiểm tra hoàn thiện phần điều khiển hạ áp — RevA

Ngày 2026-12-03. File làm việc vẫn là `EnergyOS_IoT_RevA.kicad_sch` và `.kicad_pcb`; kiến trúc J1/J2/J3 và GPIO firmware không đổi. **Chưa đủ điều kiện làm PCB sản xuất.** Bản `*_concept.kicad_pcb` cũ không dùng làm thiết kế hiện tại.

## 1. Footprint và dữ liệu cơ khí

| Vị trí | Kết quả tra cứu | Trạng thái trên PCB |
|---|---|---|
| U1 ESP32 CP2102 38 chân | Espressif công bố DevKitC V4 và sơ đồ chân của **bo chính hãng**, nhưng CP2102 38 chân trong dự án chưa có mã nhà sản xuất/ảnh hai mặt/số đo. Không suy ra khoảng cách hàng, bước chân, thứ tự chân, mép USB hoặc vùng anten từ bo khác. | **CHƯA XÁC NHẬN, chưa gán footprint.** GPIO là chức năng, không phải số pad trên đầu cắm. |
| DS1 ST7735S 1,8 inch | ST7735S là IC điều khiển màn, không định nghĩa footprint của mọi breakout. Các breakout công khai khác nhau về thứ tự 8 chân, VDD, BLK, lỗ gá và kích thước. | **CHƯA XÁC NHẬN, chưa gán footprint.** VDD và BLK vẫn hở trong ERC. |
| BZ1 TMB12A05 | Tài liệu có tên TMB12A05 ghi danh định 5 V, hoạt động 3–7 V, tối đa 30 mA, thân Ø12 mm × cao 9,5 mm. Tài liệu/mã khác cùng tên còn có dải 4–8 V; phải kiểm vật mua. Footprint KiCad `Buzzer_12x9.5RM7.6` khớp **kích thước tài liệu** và khoảng cách chân 7,6 mm. | Đã đặt **ứng viên** `EnergyOS:Buzzer_12x9.5RM7.6` tại vùng bên phải. Pin 1/2 mang net TBD, không nối nguồn hoặc GPIO. Chưa xác minh cực tính, part thực và mạch kích nên không coi là footprint sản xuất. |

Nguồn: [Espressif DevKitC V4](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/hw-reference/esp32/get-started-devkitc.html), [bản vẽ TMB12A05](https://cdck-file-uploads-global.s3.dualstack.us-west-2.amazonaws.com/digikey/original/3X/0/6/06ce1a41fadf8ce314498ca1cd3938833cb5a855.pdf), [dòng TMB-12A05 khác](https://ruelectronics.com/files/HCM1206X-57c707fc16151ac2c396b25f24680688.pdf). Không gộp hai datasheet thành thông số bảo đảm của buzzer đang có.

## 2. Nguồn 5 V và ngân sách dòng

HLK-PM01 là **5 V, 3 W, 0,6 A**. ESP32-WROOM-32 cần nguồn 3,3 V có khả năng cấp ít nhất 500 mA theo [hướng dẫn thiết kế Espressif](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32/schematic-checklist.html). Đây là **khả năng nguồn cần dự phòng**, không phải dòng ESP32 đang tiêu thụ liên tục. Bo DevKit CP2102 cụ thể có LDO và tiêu thụ khác; chưa thể quy đổi chính xác về đầu 5 V.

| Nhánh | Dòng làm việc dùng trong tính toán | Dòng đỉnh | Nguồn/giới hạn |
|---|---:|---:|---|
| ESP32 CP2102 DevKit | CHƯA ĐO | Chưa đo; dành năng lực ≥500 mA ở 3,3 V cho lõi ESP32 | 5 V vào **đúng** header bo CP2102 còn phải xác nhận; không đồng thời cấp USB nếu chưa chứng minh cách ly |
| PZEM TTL | CHƯA ĐO | CHƯA ĐO | [Manual PZEM V3](https://www.nikom.biz/pic_info/A310236/PZEM-004T-V3.0.pdf) yêu cầu cấp 5 V riêng cho giao tiếp TTL; không nêu dòng đủ dùng cho ngân sách |
| Relay RY-RL5V101 | CHƯA ĐO | CHƯA ĐO | Nếu đúng lõi JQC-3FF-S-Z 5 V loại 0,36 W thì riêng cuộn dây khoảng **72 mA**, chưa gồm LED/opto/driver; [nguồn lõi relay](https://en.tonglingrelay.com/product/JQC-3FF-S-Z-5VDC-15A-5V-Relay-1065.html). Chưa chứng minh bo relay đang dùng đúng lõi này |
| TFT VDD + BLK | CHƯA ĐO | CHƯA ĐO | Không suy ra dòng hoặc nguồn breakout từ datasheet IC ST7735S |
| LED + R1 330 Ω | Khoảng 3,9 mA **nếu** Vf LED=2,0 V và GPIO 3,3 V | CHƯA ĐO | `I=(3,3−2,0)/330`; R1 còn là giá trị đề xuất |
| Buzzer TMB12A05 | CHƯA ĐO | ≤30 mA **chỉ nếu đúng biến thể trong tài liệu trên** | Chưa xác nhận buzzer vật lý/driver |
| Mạch phụ trợ | CHƯA ĐO | CHƯA ĐO | Chưa thêm linh kiện ghép mức/driver |

**Không thể tính tổng dòng thực hoặc biên dự phòng bằng số** khi bốn nhánh chính chưa có dòng đo. Phép kiểm hoạch định bảo thủ: nếu cho riêng phần ESP32 khả năng 500 mA trên rail 3,3 V và dùng xấp xỉ 72 mA cuộn relay + 30 mA buzzer + 4 mA LED thì đã là khoảng **606 mA năng lực cần dành**, còn thiếu PZEM, TFT, CP2102 và tổn hao điều áp. Con số này **không phải dòng hoạt động đo được** và không chứng minh chắc chắn quá tải, nhưng chỉ ra HLK 0,6 A chưa có biên dự phòng để chốt. Cần đo dòng liên tục và đỉnh khi Wi-Fi phát, TFT sáng tối đa, relay đóng, buzzer kêu; sau đó chọn nguồn 5 V có công suất và chứng nhận phù hợp nếu tổng vượt ngưỡng với dự phòng. Không tự thay HLK trong schematic.

Nguồn 3,3 V cho TFT: nếu đúng breakout nhận 3,3 V và rail 3V3 của bo ESP32 còn đủ dòng, có thể cân nhắc lấy từ rail đó; nếu không, cần ổn áp 3,3 V riêng từ 5 V. **Chưa nối VDD/BLK** vì hai điều kiện này chưa xác nhận. [DevKitC chính hãng](https://docs.espressif.com/projects/esp-idf/en/v4.4.7/esp32/hw-reference/esp32/get-started-devkitc.html) nêu USB, 5V-header, 3V3-header là ba cách cấp nguồn loại trừ nhau; không khẳng định bo CP2102 người dùng có mạch y hệt.

## 3. UART và relay

- Firmware giữ PZEM TX → GPIO16 (RX), GPIO17 (TX) → PZEM RX. J2 pad 3 là `PZEM_TX_RAW`; **chưa nối** tới `PZEM_TX_TO_ESP16`. PZEM V3 cần 5 V ở cổng giao tiếp nhưng manual chỉ gọi “TTL”, không đưa biên độ TX HIGH/LOW và ngưỡng RX đủ để chứng minh ghép trực tiếp 3,3 V. Đo TX lúc idle khi cấp 5 V, kiểm ngưỡng RX và sơ đồ opto trên đúng bo, rồi mới chọn mạch ghép mức và sửa cả schematic/PCB.
- Firmware `RELAY_ACTIVE_HIGH=False`, GPIO26 HIGH=OFF, LOW=ON sau khi chương trình khởi tạo. Điều này **không** xác minh trạng thái trong khoảng reset/boot trước `main.py`. Chưa tìm được datasheet chính xác cho cả board RY-RL5V101, nên không khẳng định ngưỡng IN hoặc cấu hình jumper. Đo IN khi ESP32 chưa chạy và thử trạng thái tiếp điểm trên tải DC thử nghiệm; chỉ thêm pull-up/driver sau khi biết điện áp rail và mạch đầu vào. Không kéo GPIO26 lên 5 V trực tiếp.
- GPIO2/5 là chân strap ESP32; LED/TFT ngoại vi có thể ảnh hưởng boot. Kiểm tra khởi động với module thực trước khi chốt.

## 4. ERC/DRC và phạm vi đi dây

Đã đọc 9 vấn đề ERC cũ: GPIO16 chưa có output lái (1); TFT VDD và BLK hở cùng lỗi power-not-driven (4); hai chân buzzer hở (2); hai nhãn cô lập GPIO16 và buzzer-control (2). Không dùng No Connect hoặc ERC exclusion. Đã thêm footprint buzzer và đặt hai net `BZ1_PIN1_TBD`, `BZ1_PIN2_TBD` để thể hiện rõ hai đầu cần thiết kế driver; đây không phải mạch hoàn tất. Kết quả ERC/DRC mới trong file `erc_report.txt` / `drc_report.txt` của cùng thư mục. Những lỗi còn lại tương ứng dữ liệu chưa xác nhận và không thể sửa đúng bằng cách nối tùy tiện.

PCB hiện 8 footprint: J1/J2/J3, S1/S2, R1/D1, BZ1 ứng viên. U1 và DS1 chưa có footprint; do đó chưa thể đi dây từ các đường nguồn/nút/SPI/UART tới ESP32/TFT. `0 unconnected` trong DRC không chứng minh PCB hoàn chỉnh khi các symbol này còn thiếu footprint. J1/J2/J3 vẫn là đầu nối của module ngoài PCB, không có copper AC hoặc thân module trên bo. Ảnh `exports/lv_top.png` / `exports/lv_bottom.png` là bản phát triển mới.

## 5. Bảng đo ngắn để hoàn tất

| Cần đo trên linh kiện đã mua | Cách ghi kết quả |
|---|---|
| ESP32: tâm-tâm 19 chân mỗi hàng, tâm-tâm hai hàng, L×W, mép USB đến tâm hàng chân, vùng anten, ảnh 2 mặt rõ chữ chân | mm; đánh dấu pin 1, bên trái/phải khi nhìn từ trên, USB hướng nào; đo thêm 5V-header so với USB VBUS khi cấp riêng từng nguồn |
| TFT: nhãn và thứ tự từng chân, bước chân, L×W bo, tâm lỗ gá, cao độ màn, nguồn VDD/BLK | Ảnh mặt sau có thước; đo điện áp chân VDD/BLK trong bộ đang chạy; không đo bằng cách chập que giữa chân |
| Buzzer: Ø, cao, tâm-tâm hai chân, dấu cực, mã in, dòng tại 5 V | mm/mA; xác nhận active/passive và phản ứng khi cấp DC đúng cực |
| PZEM: mã PCB, TX HIGH/LOW khi TTL được cấp 5 V; đáp ứng RX với mức 3,3 V, dòng TTL | V/mA; dùng đồng hồ/oscilloscope cách ly phù hợp, không đo phần AC bằng thiết bị không phù hợp |
| Relay: mã bo/lõi, VCC và jumper, IN HIGH/LOW khi GPIO reset và ON/OFF, dòng coil/module | V/mA; kiểm tiếp điểm bằng tải DC thử nghiệm, không suy ra COM/NO/NC từ vị trí cọc |
| Tổng nguồn: dòng 5 V ở idle, Wi-Fi publish, relay ON, TFT sáng, buzzer ON; điện áp 5 V thấp nhất | mA/V; ghi dòng đỉnh và giá trị ở từng nhánh |
| Hộp: lòng trong, cao độ trụ/vít, cửa TFT/USB, khoảng hở từ bo tới cụm AC | mm; ảnh thước ở cùng mặt phẳng |

Không xuất Gerber cho đến khi U1/DS1, nguồn, ghép mức UART, relay và cơ khí được xác nhận.
