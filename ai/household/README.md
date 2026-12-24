# Nhận diện tải trên ESP32

Dữ liệu gồm 75 tệp [tracebase](https://github.com/areinhardt/tracebase) và 16 tệp nồi cơm [ENERTALK](https://www.nature.com/articles/s41597-019-0212-5). Không lưu nhật ký riêng của người dùng ở đây.

Contains information from the tracebase data set, which is made available at www.tracebase.org under the [Open Database License (ODbL)](https://opendatacommons.org/licenses/odbl/1-0/).

## Tái lập

Tải các URL trong manifest.json vào một thư mục riêng, dùng trường name để đặt tên. Với ENERTALK, lấy member từ ZIP và lưu thêm metadata của từng nhà thành NN.json với hai trường doi và files (mảng có một đối tượng chứa download_url bằng url trong manifest). Kiểm tra SHA-256 trước khi chạy. Không đưa dữ liệu riêng vào thư mục.

Từ gốc dự án chạy `python ai/household/train.py <thu-muc>` rồi `python firmware/micropython/build_esp32.py`. Đã dùng scikit-learn 1.6.1, pandas 2.2.3, numpy 2.2.2, fastparquet 2026.11.0 và mpy-cross 1.29.0.post2. Huấn luyện cập nhật khối RF trong main.py. Nạp cả rf1.bin, energyos.mpy và main.py từ thonny. Đọc từng cây từ flash để dành RAM cho TLS. Mỗi nút 7 byte, nhánh chứa chỉ số, ngưỡng float32 và vị trí 2 nút con. Lá chứa 255 và 6 điểm nguyên.

## Đọc kết quả

Lấy mẫu cuối mỗi khoảng 5 giây, cho phép giữ một khoảng thiếu của tracebase. Chỉ dùng cửa sổ có 5 điểm từ 1 W, làm tròn W. Lấy cách 5 cửa sổ và giới hạn 400 đoạn mỗi nhóm/tải. Random Forest gồm 7 cây sâu tối đa 7. Cân bằng trọng số loại, nhóm và chế độ công suất. Mốc chia chế độ trong mã chỉ để phân tầng dữ liệu.

report.json kiểm tra chéo lần lượt bỏ một nhóm đồng hồ hoặc nhà, 44 nhóm. Ma trận theo thứ tự labels, hàng là nhãn gốc và cột là dự đoán được chấp nhận. all gồm chờ và giữ ấm, active là tập con lọc theo công suất. Điểm 80/100 là mốc bỏ phiếu thử nghiệm, chưa hiệu chuẩn xác suất. Đã dùng các kết quả để chọn cấu hình, chưa có tập kiểm định độc lập trên ổ thật. Có thể nhầm thiết bị chưa gặp, nhiều tải, sạc và PC chờ. Dữ liệu sạc chỉ 2 nhóm, 2–6 W. Không dùng kết quả để xác nhận công suất định mức.

## Hoạt động

Đổi thiết bị khi relay OFF. ESP32 ưu tiên mẫu đã lưu, đèn và quạt theo quy tắc cũ. Với 6 loại mới, thử một lần trên 5 mẫu hợp lệ đầu phiên khi tải tiêu thụ điện. Tự động lấy phân vị 95 của công suất trung bình nhóm đang hoạt động cộng 50 W, giới hạn bởi mức thủ công đã lưu và trần firmware. Với mẫu đã học dùng công suất nhãn đã lưu thay cho phân vị. Khi chưa rõ giữ mức nhỏ hơn giữa 25 W và mức thủ công. Không tăng tiếp giữa phiên. Chế độ thủ công giữ nguyên. Ngưỡng phần mềm không thay thế bảo vệ điện hoặc xác nhận định mức của ổ.
