# Ảnh và số đo cần để biến RevA thành bo cắm module thật

Chụp **vuông góc, hai mặt**, đặt thước mm cùng mặt phẳng với PCB module. Ảnh cần rõ chữ in, cạnh bo, đầu nối, lỗ và hướng nhìn. Không cần tháo phần có điện khi đang cấp nguồn; đo khi toàn bộ nguồn đã ngắt. Chỉ cần đo những phần đang chặn footprint, đầu nối và cơ khí dưới đây.

| Linh kiện | Ảnh/số đo tối thiểu | Đang chặn |
|---|---|---|
| ESP32 CP2102 38 chân | Mặt trên và mặt dưới có toàn bộ chữ chân; dài × rộng bo; khoảng cách tâm hai hàng chân; bước hai chân kề; vị trí tâm chân đầu so với cạnh/USB; kích thước vùng anten và đầu USB | Footprint socket 2 hàng, hướng cắm, map GPIO ↔ pad, vùng anten/USB |
| TFT ST7735S | Mặt sau rõ thứ tự 8 chân VDD/GND/SCL/SDA/CS/DC/RST/BLK; mặt trước có cửa hiển thị; dài × rộng bo; tâm 8 lỗ và bước chân; các lỗ bắt vít; chiều cao khi lắp | Footprint 8 chân, nguồn/BLK, cửa màn, cao độ nắp |
| PZEM-004T đúng bo đang có | Hai mặt rõ mã PCB; cận cảnh từng cọc vít và header TTL; dài × rộng/cao; tâm lỗ gá; bước từng đầu nối; nhãn L/N/CT/TX/RX/5V/GND | Chức năng cọc và footprint/đầu nối, phương án dây CT/UART |
| Relay RY-RL5V101 | Cận cảnh chữ VCC/IN1/GND, jumper và ba cọc tiếp điểm; ảnh mặt dưới trace/cọc; dài × rộng/cao; tâm lỗ gá và bước header/cọc | COM/NO/NC, mức kích, footprint và trạng thái mặc định |
| HLK-PM01 | Ảnh đáy đủ bốn chân và chữ in/mã lô; dài × rộng × cao; khoảng cách tâm từng cặp chân và chân so với mép | Footprint nguồn, phân tách AC/DC và bảo vệ |
| CT PZCT-02 | Hai mặt, chữ thông số, đầu dây/giắc; đường kính lỗ luồn dây; khoảng cách lỗ gá nếu có; chiều dài cáp | Cố định CT và tương thích PZEM |
| Ổ SOPOKA T32 | Mặt sau cọc và chữ L/N/PE; mặt trước ba cửa; kích thước thân/cửa lắp, tâm lỗ bắt và chiều cao/độ sâu | Cơ khí, terminal và định mức đường tải |
| Buzzer TMB12A05 | Mặt trên/dưới rõ dấu +/−, thông số; khoảng cách tâm chân; đường kính và cao | Chọn driver, cực tính, footprint |
| Hộp | Dài × rộng × cao **lòng trong**; vị trí/tâm trụ vít; chỗ vào dây, cửa ổ/TFT/nút/LED/buzzer; khoảng cách nắp đến bo; ảnh các mặt trong có thước | Chốt bo 180 × 120 mm, lỗ gá, chiều cao và đường đi dây |

Thêm thông tin điện phải xác nhận từ đúng module: nguồn TFT VDD/BLK; mức UART PZEM TX và ngưỡng RX; mức kích relay IN1/JD_VCC, định mức tiếp điểm; dòng/loại buzzer; cách cấp 5 V khi USB ESP32 đang nối. Các ảnh và số đo có thể gửi từng nhóm, không cần chờ đủ toàn bộ mới tiếp tục phần độc lập.
