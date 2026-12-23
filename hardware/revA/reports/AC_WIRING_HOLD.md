# AC/CT/ổ cắm: phạm vi tách khỏi PCB điều khiển

PCB `EnergyOS_IoT_RevA.kicad_pcb` chỉ nhận 5 V DC cách ly từ đầu ra Hi-Link qua J3. Không có đầu vào AC, tiếp điểm relay, đường tải, đầu PZEM đo điện áp hay dây CT trên bo này.

HLK-PM01, relay RY-RL5V101, PZEM-004T V3.0 100A, CT và ổ cắm được lắp thành cụm riêng trong hộp. HLK lấy nguồn từ nhánh AC riêng; **không mắc nối tiếp HLK với tải**. Phần dây AC riêng phải xác nhận cực L/N/PE, bảo vệ đầu vào, điểm lấy áp PZEM, vị trí CT chỉ quanh dây L tải, cọc COM/NO/NC thật, tiết diện dây, đầu nối, khoảng cách cách điện, vật liệu hộp và cách giảm lực kéo. Các chi tiết này CHƯA XÁC NHẬN; tài liệu này không phải hướng dẫn đấu điện lưới.

Trước khi thử AC hay đặt PCB, người đủ năng lực cần kiểm tra bằng tài liệu đúng mã linh kiện và phép đo trực tiếp trên module đã mua.
