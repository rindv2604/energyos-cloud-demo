# Báo cáo mô hình AI Isolation Forest

## 0. Phạm vi và kết luận nhanh

**Dự án:** IoT giám sát điện năng dùng ESP32, PZEM, MQTT, FastAPI, SQLite và Web Dashboard  
**Ngày kiểm tra:** 27/11/2026  
**Mô hình được phân tích:** \`isolation_forest_uci235.joblib\`  
**Phiên bản thí nghiệm:** \`uci235-v1\`

Mô hình trong báo cáo này là **Isolation Forest của scikit-learn**, được huấn luyện thử nghiệm trên dữ liệu điện năng hộ gia đình UCI. Đây **không phải mạng nơ-ron**, nên không có lớp Dense, Conv hoặc hidden layer. Cấu trúc thực tế gồm:

1. \`SimpleImputer(strategy="median")\` để xử lý giá trị thiếu.
2. \`IsolationForest\` gồm **200 cây ExtraTreeRegressor ngẫu nhiên** để tính mức độ dễ bị cô lập của mẫu.

Mô hình UCI chỉ dùng cho nghiên cứu và kiểm thử ban đầu. Nó **chưa được đưa vào đường cảnh báo PZEM sản xuất** (\`deployed_to_pzem=false\`) vì UCI là tổng điện hộ gia đình, không phải dữ liệu đã gán nhãn của tải quạt/ổ cắm cụ thể. Relay chỉ được điều khiển bởi logic an toàn/ngưỡng ở firmware; AI chỉ phát cảnh báo.

## 1. Mục tiêu bài toán

Đầu vào là một mẫu đo điện tại một thời điểm, gồm công suất, dòng điện, hệ số công suất và độ thay đổi công suất. Đầu ra gồm:

- \`prediction = 1\`: mẫu được xem là bình thường.
- \`prediction = -1\`: mẫu bị mô hình đánh dấu bất thường.
- \`anomaly_score\`: điểm liên tục; điểm thấp hơn biểu thị mẫu dễ bị cô lập hơn.
- \`status\`: \`Normal\`, \`Anomaly\` hoặc trạng thái lỗi/chưa sẵn sàng.

AI trả lời câu hỏi: **mẫu đo hiện tại có khác vùng hành vi đã học hay không?** Nó không tự suy ra chính xác nguyên nhân hỏng thiết bị và không chứng minh được một thiết bị riêng lẻ hỏng khi chỉ có một PZEM đo trên nhánh tổng.

## 2. Nguồn dataset và giấy phép

### 2.1 Dataset chính thức

Dataset dùng để huấn luyện thử nghiệm là **Individual Household Electric Power Consumption**, UCI Machine Learning Repository, Dataset ID 235.

- Trang chính thức: [UCI Dataset 235](https://archive.ics.uci.edu/dataset/235/individual)
- DOI: \`10.24432/C58K54\`
- Giấy phép: **CC BY 4.0** theo thông tin UCI.
- File tải trực tiếp: \`https://archive.ics.uci.edu/static/public/235/individual+household+electric+power+consumption.zip\`
- File dữ liệu: \`household_power_consumption.txt\`
- SHA-256 ZIP đã lưu:

~~~text
4259c9d7ece5dbee9ab8d53682baac68d791c864f0f64a52b4043cb3b90894b7
~~~

Dataset ghi nhận điện năng hộ gia đình theo khoảng một phút trong giai đoạn 2006–2010. Đây là dữ liệu công khai để nghiên cứu; cần ghi nguồn và giấy phép khi sử dụng trong báo cáo/đồ án.

### 2.2 Vị trí dữ liệu trong project

~~~text
backend/ai/datasets/public/
├── individual_household_electric_power_consumption.zip
└── uci_235/
    └── household_power_consumption.txt

backend/ai/datasets/processed/
└── uci_235_features.csv.gz

backend/ai/datasets/real_pzem/
├── project_db_measurements.csv
└── project_db_measurements.metadata.json
~~~

\`real_pzem/\` hiện là dữ liệu xuất từ SQLite của dự án. Manifest đánh dấu \`hardware_verified=false\` và \`training_eligible=false\`, vì dữ liệu còn trộn mẫu mô phỏng/Wokwi/runtime và chưa đủ chứng cứ đo phần cứng thật để dùng làm ground truth.

## 3. Quy trình tạo model từ A đến Z

### Bước A — Đọc dữ liệu thô

File UCI dùng dấu phân cách \`;\`, giá trị thiếu biểu diễn bằng \`?\`. Các trường gốc gồm ngày, giờ, công suất tác dụng toàn nhà, công suất phản kháng, điện áp, dòng điện và các mạch phụ.

### Bước B — Chuẩn hóa thời gian và tên cột

Ngày và giờ được ghép thành \`timestamp\`. Các cột chính được đổi về tên dùng chung với backend:

| Cột chuẩn | Ý nghĩa | Đơn vị |
|---|---|---|
| \`timestamp\` | thời điểm đo | ISO datetime |
| \`voltage_v\` | điện áp RMS | V |
| \`current_a\` | dòng điện RMS | A |
| \`power_w\` | công suất tác dụng | W |
| \`pf\` | hệ số công suất | không thứ nguyên |
| \`power_delta_w\` | sai phân công suất so với mẫu trước | W |

### Bước C — Quy đổi đơn vị

UCI lưu công suất tác dụng và phản kháng theo kW/kVAR. Project đổi sang W/VAR:

~~~text
power_w = Global_active_power × 1000
reactive_var = Global_reactive_power × 1000
~~~

Dataset UCI không có PF đo trực tiếp. PF được suy ra để tạo feature nghiên cứu:

~~~text
S = sqrt(P² + Q²)
pf = P / S, khi S > 0
~~~

Vì vậy \`pf\` của UCI là **đặc trưng dẫn xuất**, không được mô tả là PF đo trực tiếp từ PZEM.

### Bước D — Làm sạch dữ liệu

Các quy tắc trong \`backend/ai/preprocess.py\`:

- Bỏ dòng không ghép được \`timestamp\`.
- Bỏ mẫu thiếu các đại lượng cần thiết sau khi quy đổi.
- Giữ \`voltage_v\` trong khoảng hợp lệ 80–300 V.
- Giữ \`current_a >= 0\`.
- Giữ \`power_w >= 0\`.
- Giữ \`0 <= pf <= 1.05\` để chấp nhận sai số số học nhỏ.
- Sắp xếp tăng dần theo thời gian.
- Tính \`power_delta_w = power_w.diff()\`; mẫu đầu tiên có sai phân bằng 0.

### Bước E — Chia train/test theo thời gian

Không xáo trộn ngẫu nhiên toàn bộ chuỗi. Dữ liệu được chia theo thứ tự thời gian để hạn chế rò rỉ tương lai:

- Train: 80% mẫu đầu tiên.
- Test: 20% mẫu cuối.
- Mốc bắt đầu test: \`2010-02-05 04:29:00\`.

### Bước F — Đưa pipeline vào model

Pipeline lưu trong joblib:

~~~text
SimpleImputer(strategy="median")
        -> IsolationForest(...)
~~~

Pipeline giúp inference dùng cùng cách xử lý dữ liệu như lúc huấn luyện. Không được tự tay thay đổi thứ tự hoặc đơn vị feature khi dự đoán.

### Bước G — Huấn luyện

Mô hình được fit trên bốn feature:

~~~text
["power_w", "current_a", "pf", "power_delta_w"]
~~~

\`random_state=42\` giúp tái lập kết quả. \`n_jobs=-1\` cho phép dùng các lõi CPU có sẵn.

### Bước H — Đánh giá

Test chỉ được dùng sau khi model đã fit. Vì UCI không cung cấp nhãn lỗi điện phù hợp, kết quả test là **đánh giá mô tả**, không phải độ chính xác có ground truth.

### Bước I — Lưu artifact và metadata

Joblib lưu cả pipeline, danh sách feature, nguồn dataset, phiên bản model, ghi chú PF và trạng thái triển khai. JSON sidecar lưu kết quả evaluation và metadata để backend/dashboard hiển thị.

## 4. Số lượng mẫu và dữ liệu thực tế

| Giai đoạn | Số mẫu |
|---|---:|
| Dữ liệu UCI thô | 2,075,259 |
| Sau tiền xử lý | 2,049,280 |
| Mẫu bị loại | 25,979 |
| Tỷ lệ bị loại | khoảng 1.25% |
| Train theo thời gian | 1,639,424 |
| Test theo thời gian | 409,856 |
| Khoảng thời gian sau xử lý | 2006-12-16 17:24:00 → 2010-11-26 21:02:00 |

Database dự án tại thời điểm kiểm tra có **6,749 measurement**, 3 alert và 1 device. Dải công suất trong database là 0–3319.8 W, nhưng các mẫu chưa được chứng minh là toàn bộ đo từ phần cứng thật. Không dùng con số này để tuyên bố model đã học đúng tải thực tế của người dùng.

## 5. Cấu trúc model: lớp, cây và tham số

### 5.1 Có bao nhiêu lớp?

Nếu gọi “lớp” theo cách của mạng nơ-ron:

~~~text
Số lớp neural network: 0
~~~

Isolation Forest là ensemble cây quyết định ngẫu nhiên, không có trọng số neuron, activation function, epoch hay backpropagation.

Nếu gọi theo các stage xử lý của pipeline:

~~~text
Stage 1: SimpleImputer
Stage 2: IsolationForest
~~~

Nếu gọi theo cấu trúc ensemble:

~~~text
200 cây ExtraTreeRegressor
~~~

### 5.2 Thống kê model đã fit

| Thông số | Giá trị thực tế |
|---|---:|
| Số feature đầu vào | 4 |
| Số cây | 200 |
| Loại cây | \`ExtraTreeRegressor\` |
| \`max_samples_\` thực tế | 256 mẫu/cây |
| Độ sâu min/max/trung bình | 8 / 8 / 8 |
| Số node/cây min | 33 |
| Số node/cây max | 215 |
| Số node/cây trung bình | 107.09 |
| Số lá/cây trung bình | khoảng 54.55 |
| Imputer | median |
| Median \`power_w\` | 594.0 |
| Median \`current_a\` | 2.6 |
| Median \`pf\` | 0.9942551140542337 |
| Median \`power_delta_w\` | 0.0 |
| \`offset_\` | -0.659222212927799 |

\`max_samples="auto"\` với dataset lớn được scikit-learn giới hạn 256 mẫu cho mỗi cây, nên mỗi cây học một tập con ngẫu nhiên nhỏ. Các cây được tạo khác nhau để mẫu khác biệt dễ bị cô lập nhanh hơn.

### 5.3 Toàn bộ tham số Isolation Forest

| Tham số | Giá trị | Ý nghĩa |
|---|---|---|
| \`n_estimators\` | 200 | số cây trong rừng |
| \`max_samples\` | \`auto\` | số mẫu mỗi cây; sau fit là \`max_samples_=256\` |
| \`contamination\` | 0.01 | tỷ lệ bất thường kỳ vọng dùng để đặt ngưỡng decision |
| \`max_features\` | 1.0 | dùng 100% feature cho mỗi cây |
| \`bootstrap\` | \`False\` | lấy mẫu không hoàn lại |
| \`n_jobs\` | -1 | dùng tất cả lõi CPU khi fit/score |
| \`random_state\` | 42 | hạt giống tái lập |
| \`verbose\` | 0 | không in log chi tiết |
| \`warm_start\` | \`False\` | mỗi lần fit tạo lại ensemble |
| \`n_features_in_\` | 4 | số feature sau fit |
| \`offset_\` | -0.659222212927799 | mốc chuyển score thành decision |

### 5.4 Tham số pipeline và artifact

| Thành phần | Giá trị |
|---|---|
| Pipeline step 1 | \`SimpleImputer(strategy="median")\` |
| Pipeline step 2 | \`IsolationForest\` |
| Feature order | \`power_w,current_a,pf,power_delta_w\` |
| Model file | \`backend/ai/models/isolation_forest_uci235.joblib\` |
| Metadata | \`backend/ai/models/isolation_forest_uci235.metadata.json\` |
| Evaluation | \`backend/ai/models/isolation_forest_uci235.evaluation.json\` |
| Format | joblib/pickle-compatible bundle |
| Model version | \`uci235-v1\` |
| Production PZEM | \`deployed_to_pzem=false\` |

## 6. Isolation Forest hoạt động như thế nào?

Với từng cây, thuật toán chọn ngẫu nhiên một feature và một giá trị cắt trong khoảng của feature đó. Nó lặp lại cho đến khi mẫu nằm trong một nút riêng hoặc đạt giới hạn chiều sâu. Mẫu bất thường thường nằm xa vùng đông dữ liệu nên bị tách ra sau ít lần cắt.

Gọi \`h(x)\` là độ dài đường đi của mẫu \`x\` trong một cây và lấy trung bình trên 200 cây:

~~~text
E[h(x)] = trung bình độ dài đường đi trên toàn bộ cây
~~~

Đường đi ngắn hơn thường tương ứng với bất thường hơn. scikit-learn cung cấp:

- \`score_samples(X)\`: điểm nội bộ; điểm càng thấp càng bất thường.
- \`decision_function(X)\`: điểm đã dịch theo \`offset_\`; giá trị âm thường bị phân loại bất thường.
- \`predict(X)\`: trả \`1\` hoặc \`-1\`.

Trong project, \`anomaly_score\` được trả cùng trạng thái để dashboard hiển thị. Không nên so sánh điểm giữa hai model khác phiên bản nếu chưa kiểm tra lại pipeline và ngưỡng.

### Điểm khác nhau giữa contamination và ngưỡng quá tải

\`contamination=0.01\` là tham số đặt ngưỡng phát hiện thống kê; nó không có nghĩa “thiết bị vượt 1% công suất”. Ngưỡng firmware, ví dụ 2,500 W hoặc 12 A liên tục 10 giây, là logic bảo vệ độc lập. Hai cơ chế không được đánh đồng.

## 7. Sơ đồ khối hoạt động (đen trắng, chuẩn kỹ thuật)

Sơ đồ dưới đây chỉ dùng trắng, đen và nét viền đen. Có thể render trực tiếp trong trình xem Markdown hỗ trợ Mermaid.

~~~mermaid
flowchart LR
    A[UCI raw dataset<br/>2,075,259 rows] --> B[Read and parse<br/>date, time, units]
    B --> C[Validate and clean<br/>missing and range rules]
    C --> D[Feature engineering<br/>power_w, current_a, pf, delta_w]
    D --> E[Chronological split<br/>80 percent train / 20 percent test]
    E --> F[Median imputer<br/>fit on train only]
    F --> G[Isolation Forest<br/>200 random trees]
    G --> H[Joblib model + JSON metadata]

    H --> I[Inference sample<br/>from PZEM or simulator]
    I --> J[Same feature order<br/>and same imputer]
    J --> K[score_samples<br/>decision_function]
    K --> L{prediction}
    L -->|1| M[Normal]
    L -->|-1| N[AI anomaly alert]
    N --> O[MQTT / FastAPI / SQLite]
    M --> O
    O --> P[Dashboard history and badge]
    O --> Q[AI does not control relay]

    classDef bw fill:#ffffff,stroke:#000000,color:#000000;
    class A,B,C,D,E,F,G,H,I,J,K,L,M,N,O,P,Q bw;
    linkStyle default stroke:#000000,stroke-width:1.5px;
~~~

### Diễn giải luồng

1. Tải dữ liệu công khai và ghi lại nguồn.
2. Làm sạch và tạo feature theo cùng đơn vị với backend.
3. Chia theo thời gian, fit imputer và Isolation Forest trên phần train.
4. Lưu pipeline để inference không bị khác tiền xử lý.
5. ESP32/PZEM gửi mẫu qua MQTT; backend gọi model khi model tương ứng sẵn sàng.
6. Backend lưu kết quả và dashboard hiển thị Normal/Anomaly.
7. Cảnh báo AI không được gửi lệnh relay. Relay chỉ theo lệnh hợp lệ và cơ chế bảo vệ firmware.

## 8. Kết quả huấn luyện và đánh giá thực tế

### 8.1 Test theo thời gian

| Chỉ số | Kết quả |
|---|---:|
| Tổng test | 409,856 |
| Mẫu dự đoán Normal | 408,286 |
| Mẫu dự đoán Anomaly | 1,570 |
| Tỷ lệ model đánh dấu | 0.3831% |
| Score nhỏ nhất | -0.1103356571 |
| Score lớn nhất | 0.2927311963 |
| Score trung bình | 0.2391987360 |
| Nhãn ground truth | Không có |
| Accuracy/precision/recall | Không báo cáo |

Một số phân vị score trên test:

| Phân vị | Score |
|---|---:|
| 1% | 0.0418233333 |
| 5% | 0.1273578316 |
| 50% | 0.2561933459 |
| 95% | 0.2898275209 |
| 99% | 0.2912421365 |

Kết quả chỉ cho biết model đã cô lập một số mẫu khác biệt trong UCI. Do không có nhãn “lỗi thật”, không được viết rằng model đạt độ chính xác 99% hay phát hiện đúng sự cố.

### 8.2 Test mẫu inference

| Input | Kết quả quan sát |
|---|---|
| \`power_w=245\`, \`current_a=1.1\`, \`pf=0.97\`, \`power_delta_w=0\` | \`prediction=1\`, \`Normal\`, score \`0.2808125441\` |
| \`power_w=3200\`, \`current_a=14\`, \`pf=0.90\`, \`power_delta_w=2955\` | \`prediction=-1\`, \`Anomaly\`, score \`-0.0540834103\` |
| Thiếu \`power_delta_w\` | \`invalid_input\`, không dự đoán âm thầm |

Mẫu 3,200 W là kiểm thử biên phục vụ mô phỏng. Nó không phải bằng chứng mọi tải 3,200 W đều là sự cố trong thực tế.

## 9. Tích hợp với hệ thống IoT hiện tại

### 9.1 Đường dữ liệu

~~~text
ESP32/PZEM
  -> MQTT telemetry
  -> FastAPI MQTT consumer
  -> SQLite measurements
  -> AI inference / alert event
  -> SQLite alerts
  -> Web Dashboard
~~~

Backend có các endpoint:

~~~text
GET /api/ai/info
GET /health
~~~

\`/api/ai/info\` hiển thị tên model, version, feature, dataset, trạng thái sẵn sàng và cờ \`deployed_to_pzem\` để tránh hiểu nhầm mô hình nghiên cứu là model đang điều khiển cảnh báo thực tế.

### 9.2 Phân biệt các loại cảnh báo

| Loại | Nguồn | Có điều khiển relay không? |
|---|---|---:|
| AI anomaly | Isolation Forest/backend | Không |
| Overload/auto-trip | firmware ESP32, ngưỡng và thời gian | Có thể mở relay |
| Command ACK | firmware/MQTT | Chỉ xác nhận lệnh |
| Mất kết nối | MQTT/backend/firmware | Không tự coi là lỗi điện |

AI không được dùng để thay thế bảo vệ quá dòng. Với dự án thật, bảo vệ điện độc lập phải đặt trước lớp AI phần mềm.

## 10. Dataset PZEM thực tế và kế hoạch thay model

Khi muốn dùng AI cho một ổ cắm/tải cụ thể, cần thu thập chuỗi dữ liệu từ đúng PZEM đó. Tối thiểu nên lưu:

~~~text
timestamp, device_id, voltage_v, current_a, power_w, energy_kwh,
pf, frequency_hz, relay_state, command_id, source, quality
~~~

Quy trình đề xuất:

1. Thu dữ liệu bình thường trong nhiều ngày với các chế độ tải đã biết.
2. Ghi lại thời điểm bật/tắt, lịch hẹn giờ và thay đổi tải.
3. Gắn nhãn các sự kiện có xác nhận kỹ thuật: quá tải, mất tải, dây lỏng, điện áp thấp, thiết bị lỗi.
4. Tách train/validation/test theo ngày hoặc phiên vận hành.
5. Huấn luyện model riêng cho thiết bị/nhóm tải.
6. So sánh với ngưỡng kỹ thuật và chạy shadow mode trước khi bật cảnh báo chính thức.
7. Chỉ thay production model sau khi có đánh giá và phê duyệt.

Không được dùng mẫu simulator gán nhãn thủ công rồi gọi đó là lỗi phần cứng thật. Mô phỏng kiểm tra đường ống phần mềm, không thay thế xác nhận điện thực tế.

## 11. Hạn chế và rủi ro diễn giải

- UCI là tổng điện hộ gia đình, khác miền dữ liệu so với quạt hoặc ổ cắm đơn.
- PF trong UCI là giá trị suy ra từ công suất tác dụng/phản kháng.
- Không có ground truth sự cố tương ứng; không thể kết luận accuracy.
- Isolation Forest phát hiện khác biệt thống kê, không chẩn đoán nguyên nhân.
- Một PZEM trên đường tổng không phân biệt được thiết bị nào gây thay đổi.
- Mùa, thời gian trong ngày và lịch sinh hoạt có thể làm mẫu bình thường bị coi là lạ.
- \`contamination\` không phải ngưỡng công suất.
- Cảm biến sai, mất mẫu hoặc sai đơn vị có thể gây cảnh báo giả.
- AI chạy backend cần MQTT, database và dịch vụ còn hoạt động.
- Không đưa điện lưới 220 V vào mô phỏng Wokwi; kiểm tra phần cứng phải có bảo vệ.

## 12. Cách chạy lại trên Windows PowerShell

Mở PowerShell tại thư mục project:

~~~powershell
Set-Location '.'
~~~

Nếu chưa có môi trường ảo:

~~~powershell
py -3 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
~~~

Chạy tiền xử lý UCI:

~~~powershell
& .\.venv\Scripts\python.exe -m backend.ai.preprocess
~~~

Huấn luyện model thí nghiệm:

~~~powershell
& .\.venv\Scripts\python.exe -m backend.ai.train
~~~

Đánh giá theo time split:

~~~powershell
& .\.venv\Scripts\python.exe -m backend.ai.evaluate
~~~

Dự đoán một mẫu:

~~~powershell
& .\.venv\Scripts\python.exe -m backend.ai.predict --model backend\ai\models\isolation_forest_uci235.joblib --power-w 245 --current-a 1.1 --pf 0.97 --power-delta-w 0
~~~

Kiểm thử toàn bộ:

~~~powershell
& .\.venv\Scripts\python.exe -m pytest -q
node --check backend\web\app.js
& .\.venv\Scripts\python.exe -m compileall -q backend
~~~

Chạy broker/backend theo cấu hình project:

~~~powershell
docker compose up -d mqtt
& .\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
~~~

Không chạy đồng thời nhiều simulator có cùng \`device_id\`, vì sẽ tạo dữ liệu trùng nguồn và làm sai kết quả kiểm thử.

## 13. Kết quả kiểm thử project đã thực hiện

| Hạng mục | Kết quả |
|---|---|
| Preprocess UCI | PASS, tạo 2,049,280 dòng processed |
| Train Isolation Forest | PASS, lưu joblib và metadata |
| Load lại model | PASS |
| Predict mẫu bình thường | PASS, trả Normal |
| Predict mẫu 3,200 W | PASS, trả Anomaly |
| Input thiếu feature | PASS, trả \`invalid_input\` |
| Unit test Python | PASS, \`12 passed\` |
| JavaScript syntax check | PASS |
| Python compile check | PASS |
| \`/health\` backend | PASS tại thời điểm kiểm tra |
| \`/api/ai/info\` | PASS, hiển thị \`uci235-v1\` và \`deployed_to_pzem=false\` |
| MQTT live | Chưa đánh dấu PASS nếu broker không chạy liên tục |
| Độ chính xác AI có nhãn lỗi phần cứng | CHƯA KIỂM THỬ |
| Đo PZEM phần cứng thật | CHƯA KIỂM THỬ |

Trong lần chạy simulator, pipeline đã phát sự kiện \`ai_anomaly\` và \`auto_trip\` ở các kịch bản mô phỏng; điều đó chứng minh đường phần mềm, không chứng minh model đúng với phần cứng thật.

## 14. Danh mục file liên quan

~~~text
backend/ai/preprocess.py
backend/ai/train.py
backend/ai/predict.py
backend/ai/evaluate.py
backend/ai/export_pzem.py
backend/ai/README.md
backend/ai/datasets/public/individual_household_electric_power_consumption.zip
backend/ai/datasets/public/uci_235/household_power_consumption.txt
backend/ai/datasets/processed/uci_235_features.csv.gz
backend/ai/datasets/real_pzem/project_db_measurements.csv
backend/ai/datasets/real_pzem/project_db_measurements.metadata.json
backend/ai/models/isolation_forest_uci235.joblib
backend/ai/models/isolation_forest_uci235.metadata.json
backend/ai/models/isolation_forest_uci235.evaluation.json
backend/models/isolation_forest.joblib
backend/models/isolation_forest.joblib.metadata.json
~~~

## 15. Kết luận dùng cho báo cáo đồ án

Mô hình hiện tại là **Isolation Forest không giám sát**, dùng 200 cây ngẫu nhiên và bốn đặc trưng điện năng. Nó không có lớp neural network; pipeline có một bước impute và một bước ensemble. Quy trình đã được tái lập từ tải dataset, tiền xử lý, chia thời gian, huấn luyện, lưu joblib, dự đoán và đánh giá.

Kết quả đủ để trình bày một **prototype nghiên cứu phát hiện mẫu điện bất thường**. Tuy nhiên, để kết luận hệ thống đáng tin cậy cho ổ cắm thật, cần tiếp tục thu dữ liệu PZEM phần cứng của đúng tải, ghi nhãn sự kiện, đánh giá theo thời gian và hiệu chỉnh ngưỡng. Model UCI không được tự động dùng để điều khiển relay và không thay thế cơ chế auto-trip an toàn.

**Trạng thái bàn giao:** đã có report, artifact model, metadata và kết quả kiểm thử phần mềm; dữ liệu lỗi phần cứng có nhãn và kiểm thử điện lưới thực tế vẫn chưa hoàn tất.

