# Báo cáo mô hình AI Isolation Forest của EnergyOS

> Bản báo cáo đầy đủ đã được chuẩn hóa theo thứ tự A–Z tại [AI_ISOLATION_FOREST_REPORT_FULL.md](AI_ISOLATION_FOREST_REPORT_FULL.md). Hãy dùng file đó làm bản chính.

**Dự án:** IoT giám sát điện năng ESP32 + PZEM + MQTT + FastAPI + Web Dashboard  
**Model được phân tích:** `Isolation Forest UCI-235 experiment`  
**Phiên bản:** `uci235-v1`  
**Ngày báo cáo:** 27/11/2026  
**Trạng thái:** Đã huấn luyện, đã lưu, đã nạp lại và đã kiểm thử; **chưa triển khai model UCI cho cảnh báo tải PZEM production**.

## 1. Kết luận ngắn gọn

Model mới là mô hình học máy không giám sát dùng thuật toán **Isolation Forest**. Nó không học các lớp `Normal` và `Anomaly` từ nhãn có sẵn; thay vào đó, nó học phân bố dữ liệu điện hộ gia đình và coi các điểm bị cô lập nhanh trong các cây ngẫu nhiên là bất thường.

Pipeline thực tế được lưu trong file joblib:

```text
Input 4 đặc trưng
  → SimpleImputer(strategy="median")
  → IsolationForest(n_estimators=200, contamination=0.01, random_state=42)
  → decision_function
  → score < 0: Anomaly; score >= 0: Normal
```

## 6. Cấu trúc mô hình – có bao nhiêu lớp?

### 6.1. Không phải neural network

Mô hình này **không có layer theo nghĩa mạng nơ-ron**. Không có lớp Dense, Convolution, trọng số neuron, hàm activation hay backpropagation. Nó cũng không phải classifier supervised có các class được gán nhãn sẵn.

Nếu câu hỏi “bao nhiêu lớp” dùng theo cách gọi của deep learning thì câu trả lời là: **0 lớp neural network**.

### 6.2. Cấu trúc thực tế của Isolation Forest

Pipeline có 2 bước:

1. `SimpleImputer` – tiền xử lý dữ liệu thiếu.
2. `IsolationForest` – bộ rừng gồm **200 cây `ExtraTreeRegressor`**.

Các cây không phải 200 lớp tuần tự. Đây là 200 cây độc lập được xây dựng ngẫu nhiên rồi kết hợp bằng độ dài đường đi trung bình.

| Thành phần | Giá trị thực tế |
|---|---:|
| Số cây `n_estimators` | 200 |
| Loại cây | `ExtraTreeRegressor` |
| Số đặc trưng | 4 |
| Số mẫu mỗi cây sau fit | 256 |
| Độ sâu mỗi cây | 8 |
| Số node/cây nhỏ nhất | 33 |
| Số node/cây lớn nhất | 215 |
| Số node/cây trung bình | 107,09 |
| Số lá/cây nhỏ nhất | 17 |
| Số lá/cây lớn nhất | 108 |

`max_samples="auto"` của scikit-learn được fit thành `min(256, số_mẫu_train) = 256`. Mỗi cây chỉ nhìn một mẫu con 256 dòng khi xây dựng cây.

## 7. Toàn bộ tham số đã dùng

### 7.1. Isolation Forest

```python
IsolationForest(
    n_estimators=200,
    contamination=0.01,
    max_samples="auto",   # sau fit: 256
    max_features=1.0,
    bootstrap=False,
    n_jobs=-1,
    random_state=42,
    verbose=0,
    warm_start=False,
)
```

| Tham số | Giá trị | Tác dụng |
|---|---:|---|
| `n_estimators` | 200 | Số cây trong rừng |
| `contamination` | 0,01 | Tỷ lệ bất thường kỳ vọng để hiệu chỉnh ngưỡng; không phải accuracy |
| `max_samples` | `auto` → 256 | Số mẫu ngẫu nhiên mỗi cây |
| `max_features` | 1,0 | Mỗi cây được phép dùng cả 4 đặc trưng |
| `bootstrap` | `False` | Lấy mẫu không hoàn lại |
| `n_jobs` | -1 | Dùng các CPU khả dụng |
| `random_state` | 42 | Tái lập kết quả |
| `verbose` | 0 | Không in log chi tiết khi fit |
| `warm_start` | `False` | Không nối thêm cây vào model cũ |

### 7.2. Tham số sau khi fit

```text
offset_ = -0.659222212927799
n_features_in_ = 4
max_samples_ = 256
```

Trong scikit-learn, `decision_function` đã trừ `offset_`. Với model này, luật runtime là:

```text
decision_function(x) < 0  → Anomaly (-1)
decision_function(x) >= 0 → Normal (+1)
```

## 8. Isolation Forest hoạt động như thế nào?

### 8.1. Ý tưởng cốt lõi

Điểm bất thường thường nằm xa vùng đông dữ liệu. Khi cây liên tục chọn một đặc trưng và một ngưỡng ngẫu nhiên, điểm bất thường bị tách khỏi các điểm còn lại sau ít lần chia. Điểm bình thường nằm trong vùng đông sẽ cần nhiều lần chia hơn mới bị cô lập.

```text
Đường đi ngắn  → dễ cô lập → bất thường
Đường đi dài   → khó cô lập → bình thường
```

### 8.2. Khi train

Với mỗi trong 200 cây:

1. Chọn 256 dòng từ phần train.
2. Chọn ngẫu nhiên đặc trưng và điểm chia trong quá trình xây cây.
3. Chia lặp cho đến khi mẫu bị cô lập hoặc đạt độ sâu tối đa 8.
4. Lưu cây vào forest.

Không có bước đưa nhãn bất thường vào học. `contamination=0.01` chỉ định tỷ lệ bất thường kỳ vọng để hiệu chỉnh offset/ngưỡng.

### 8.3. Khi inference

Với một mẫu mới:

1. Chuẩn hóa đúng 4 trường và đúng đơn vị.
2. Đưa mẫu qua imputer nếu cần.
3. Đưa mẫu qua 200 cây.
4. Tính độ dài đường đi trung bình.
5. Chuyển thành `decision_function`.
6. So sánh với 0.
7. Trả về `Normal` hoặc `Anomaly` và score.

### 8.4. Ý nghĩa anomaly score

Score là điểm tương đối của Isolation Forest, không phải phần trăm xác suất lỗi và không phải công suất. Score càng thấp thì mẫu càng giống một điểm bị cô lập sớm. Không được diễn giải `-0.05` thành “5% nguy hiểm”.

## 9. Sơ đồ khối hoạt động – trắng đen

Sơ đồ dưới đây chỉ dùng nền trắng, chữ đen, đường nối đen và hình thoi quyết định; có thể render trực tiếp trong Markdown hỗ trợ Mermaid.

```mermaid
flowchart TB
    A[UCI raw dataset<br/>Date Time V A P Q] --> B[Đọc theo chunk<br/>Chuẩn hóa kiểu dữ liệu]
    B --> C[Tiền xử lý<br/>kW → W<br/>Tính PF dẫn xuất<br/>Tính power_delta_w]
    C --> D[Lọc mẫu thiếu / sai miền<br/>Giữ 2.049.280 mẫu]
    D --> E[Tách theo thời gian<br/>80% train / 20% test]
    E --> F[SimpleImputer<br/>median trên train]
    F --> G[Isolation Forest<br/>200 ExtraTreeRegressor<br/>max_samples=256<br/>max_depth=8]
    G --> H[Lưu joblib bundle<br/>model + pipeline + metadata]

    I[MQTT measurement<br/>voltage current power pf delta] --> J[BackendIngestor]
    J --> K[Kiểm tra relay_on<br/>bỏ qua OFF / startup]
    K --> L[SimpleImputer +<br/>Isolation Forest]
    L --> M[decision_function score]
    M --> N{score < 0?}
    N -->|Không| O[Normal<br/>Lưu ai_score]
    N -->|Có| P[Anomaly<br/>Lưu ai_score + tạo ai_anomaly]
    O --> Q[SQLite measurements]
    P --> Q
    P --> R[SQLite alerts]
    Q --> S[Web Dashboard<br/>score / Normal / Anomaly]
    R --> S
    P -. AI không điều khiển relay .-> T[Relay protection vẫn do<br/>ngưỡng và auto-trip trên ESP32]

    classDef bw fill:#ffffff,stroke:#000000,color:#000000,stroke-width:1px;
    class A,B,C,D,E,F,G,H,I,J,K,L,M,O,P,Q,R,S,T bw;
    linkStyle default stroke:#000000,stroke-width:1px;
```

### Diễn giải sơ đồ

- Nhánh trên là **offline training**: raw dataset → tiền xử lý → train → lưu joblib.
- Nhánh dưới là **online inference**: MQTT → backend → score → SQLite/dashboard.
- Nhánh `Anomaly` chỉ tạo cảnh báo AI.
- Relay chỉ được bảo vệ bởi logic ngưỡng/auto-trip của firmware; AI không phát lệnh relay.

## 10. Kết quả evaluate thực tế

File kết quả: `backend/ai/models/isolation_forest_uci235.evaluation.json`.

| Chỉ số test | Giá trị |
|---|---:|
| Số mẫu test | 409.856 |
| Normal dự đoán | 408.286 |
| Anomaly dự đoán | 1.570 |
| Tỷ lệ anomaly dự đoán | 0,3831% |
| Score nhỏ nhất | -0,1103356571 |
| Score lớn nhất | 0,2927311963 |
| Score trung bình | 0,2391987359 |
| Quantile 1% | 0,0418233333 |
| Median | 0,2561933459 |
| Quantile 99% | 0,2912421365 |

### Vì sao không có accuracy?

UCI không có ground truth cho “mẫu này là lỗi/bất thường”. Vì vậy evaluate chỉ đưa số mẫu test, số điểm bị đánh dấu và phân bố score. Không được gọi các số liệu trên là accuracy, precision, recall hoặc F1-score.

## 11. Kiểm thử lưu/nạp và kiểm thử mẫu

### Mẫu 245 W

```json
{
  "power_w": 245,
  "current_a": 1.1,
  "pf": 0.97,
  "power_delta_w": 0
}
```

Kết quả thực tế:

```text
prediction: 1
status: Normal
anomaly_score: 0.2808125441
```

### Mẫu 3.200 W

```json
{
  "power_w": 3200,
  "current_a": 14.0,
  "pf": 0.90,
  "power_delta_w": 2955
}
```

Kết quả thực tế:

```text
prediction: -1
status: Anomaly
anomaly_score: -0.0540834103
```

### Dữ liệu thiếu

Nếu thiếu `power_delta_w`, CLI không tự điền số 0 để che lỗi mà trả `status: invalid_input` cùng danh sách trường thiếu.

## 12. Tích hợp vào project hiện tại

### Runtime production hiện có

```text
ESP32/PZEM
  → MQTT energy/{device_id}/measurement
  → PahoBackendBridge
  → BackendIngestor.measurement()
  → backend/app/ai.py
  → SQLite measurements.ai_score
  → nếu score bất thường: alerts.alert_type = ai_anomaly
  → Web Dashboard
```

Model AI chỉ tạo `ai_score` và cảnh báo `ai_anomaly`. Nó không gửi command relay.

### Model UCI mới

Model UCI được lưu riêng, có metadata, evaluate và API hiển thị trên Dashboard, nhưng chưa được dùng cho cảnh báo PZEM vì khác miền dữ liệu. Đây là quyết định kỹ thuật bắt buộc: tổng điện hộ gia đình có hành vi khác một tải đơn như quạt.

### Dữ liệu PZEM hiện có

Backend SQLite có 6.749 mẫu. Đã export tại `backend/ai/datasets/real_pzem/project_db_measurements.csv`. Manifest đánh dấu `hardware_verified=false` và `training_eligible=false` vì dữ liệu còn trộn Simulator/Wokwi/runtime, chưa phải dataset PZEM vật lý đã xác thực.

## 13. Cách chạy lại từ đầu trên Windows PowerShell

```powershell
Set-Location '.'

# Huấn luyện / tái tạo processed dataset nếu chưa có
& .\.venv\Scripts\python.exe -m backend.ai.train

# Evaluate 20% cuối theo thời gian
& .\.venv\Scripts\python.exe -m backend.ai.evaluate

# Kiểm tra mẫu bình thường
& .\.venv\Scripts\python.exe -m backend.ai.predict --json '{"power_w":245,"current_a":1.1,"pf":0.97,"power_delta_w":0}'

# Kiểm tra mẫu bất thường
& .\.venv\Scripts\python.exe -m backend.ai.predict --json '{"power_w":3200,"current_a":14.0,"pf":0.90,"power_delta_w":2955}'

# Export database PZEM để audit, không ghi đè export đã có
& .\.venv\Scripts\python.exe -m backend.ai.export_pzem

# Test backend/simulator
& .\.venv\Scripts\python.exe -m simulator.run_demo
& .\.venv\Scripts\python.exe -m pytest -q
```

Kết quả test code gần nhất: **12 passed**. `simulator.run_demo` đã tạo được cảnh báo AI và auto-trip riêng; AI không điều khiển relay.

## 14. Hạn chế và hướng triển khai đúng cho PZEM

1. Không dùng model UCI trực tiếp cho một quạt nếu chưa có dữ liệu cùng miền.
2. Thu thập các phiên PZEM vật lý có device, tải, relay, timestamp và trạng thái vận hành rõ ràng.
3. Xác định các phiên bình thường trước; không gán nhãn giả rồi gọi là ground truth.
4. Tách train/test theo phiên hoặc theo thời gian, không shuffle các mẫu liền kề.
5. Huấn luyện model candidate riêng cho từng loại tải hoặc nhóm tải tương đồng.
6. So sánh AI với ngưỡng an toàn: AI chỉ cảnh báo; ngưỡng và auto-trip mới bảo vệ relay.
7. Chỉ thay `MODEL_PATH` sau khi đã kiểm thử false positive/false negative trên dữ liệu PZEM thật.
8. Khi cần accuracy, phải xây dựng bộ test có nhãn do người vận hành xác nhận; không suy ra accuracy từ `contamination`.

## 15. Danh mục artifact

```text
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
backend/models/isolation_forest.joblib.metadata.json
```

Model này dùng dataset UCI về **tổng điện năng của một hộ gia đình**, không phải dữ liệu của riêng một quạt hoặc một ổ cắm. Vì vậy nó được lưu ở khu vực model nghiên cứu, không thay thế `backend/models/isolation_forest.joblib` đang được backend production dùng.

## 2. Phân biệt model production và model nghiên cứu

| Thành phần | Model production hiện tại | Model được huấn luyện lại |
|---|---|---|
| File | `backend/models/isolation_forest.joblib` | `backend/ai/models/isolation_forest_uci235.joblib` |
| Phiên bản | `legacy-project-v1` | `uci235-v1` |
| Dataset | Baseline mô phỏng tải ổn định của project | UCI Individual Household Electric Power Consumption |
| Số đặc trưng | 4 | 4 |
| Backend đang dùng | Có | Không |
| Điều khiển relay | Không; chỉ tạo điểm/cảnh báo | Không được triển khai |
| Mục đích | Chạy tương thích dashboard/MQTT hiện tại | Nghiên cứu pipeline và đánh giá ban đầu |

Backend đã có API `/api/ai/info` để Dashboard hiển thị đồng thời hai bản ghi này. Cờ `deployed_to_pzem` của model UCI là `false` có chủ ý.

## 3. Dataset nguồn

### 3.1. Nguồn và giấy phép

- Tên: **Individual Household Electric Power Consumption**.
- Nhà cung cấp: [UCI Machine Learning Repository – Dataset 235](https://archive.ics.uci.edu/dataset/235/individual).
- DOI: `10.24432/C58K54`.
- Giấy phép: **Creative Commons Attribution 4.0 (CC BY 4.0)**.
- File tải trực tiếp: `https://archive.ics.uci.edu/static/public/235/individual+household+electric+power+consumption.zip`.
- SHA-256 file raw đã tải: `4259c9d7ece5dbee9ab8d53682baac68d791c864f0f64a52b4043cb3b90894b7`.

Theo mô tả chính thức của UCI, dataset có 2.075.259 bản ghi đo theo phút trong một hộ gia đình tại Sceaux, Pháp, trong gần bốn năm. Dataset có giá trị thiếu và không cung cấp nhãn `anomaly` đáng tin cậy để tính accuracy cho bài toán phát hiện bất thường.

### 3.2. File được lưu trong project

```text
backend/ai/datasets/public/
├── individual_household_electric_power_consumption.zip
└── uci_235/
    └── household_power_consumption.txt

backend/ai/datasets/processed/
└── uci_235_features.csv.gz
```

| File | Kích thước thực tế |
|---|---:|
| ZIP UCI | 20.640.916 bytes |
| Raw TXT | 132.960.755 bytes |
| Processed CSV.GZ | 29.844.135 bytes |

### 3.3. Các cột gốc của UCI

| Cột UCI | Ý nghĩa | Đơn vị |
|---|---|---|
| `Date`, `Time` | Thời điểm đo | ngày, giờ |
| `Global_active_power` | Công suất tác dụng trung bình | kW |
| `Global_reactive_power` | Công suất phản kháng trung bình | kW |
| `Voltage` | Điện áp trung bình | V |
| `Global_intensity` | Dòng điện trung bình | A |
| `Sub_metering_1` | Nhánh bếp | Wh/phút |
| `Sub_metering_2` | Nhánh phòng giặt | Wh/phút |
| `Sub_metering_3` | Nhánh bình nước nóng/điều hòa | Wh/phút |

Model hiện tại chỉ dùng các trường điện tổng cần thiết; không đưa ba sub-metering vào vector AI.

## 4. Tiền xử lý dữ liệu từ A đến Z

Mã nguồn: `backend/ai/preprocess.py`.

### Bước 1 – Đọc raw file

File được đọc theo dấu phân cách `;`, giá trị `?` được coi là thiếu. Dữ liệu được đọc theo từng chunk 200.000 dòng để không phải nạp toàn bộ file raw vào RAM cùng lúc.

### Bước 2 – Chuẩn hóa kiểu dữ liệu

Các cột điện được chuyển sang số bằng `to_numeric(errors="coerce")`. Cột ngày/giờ được ghép thành timestamp theo định dạng `%d/%m/%Y %H:%M:%S`.

### Bước 3 – Đổi đơn vị công suất

```text
power_w = Global_active_power × 1000
```

Ví dụ `0.245 kW` trở thành `245 W`.

### Bước 4 – Tính hệ số công suất dẫn xuất

UCI **không đo PF trực tiếp**. Pipeline chỉ suy ra PF để có đặc trưng tương thích với dữ liệu PZEM:

```text
P = Global_active_power × 1000
Q = Global_reactive_power × 1000
S = sqrt(P² + Q²)
pf = P / S
```

Nếu `S = 0`, PF được đặt là `0` trong bước tiền xử lý. Vì vậy không được mô tả PF của UCI là phép đo PZEM.

### Bước 5 – Tạo độ biến thiên công suất

```text
power_delta_w[t] = power_w[t] - power_w[t - 1]
```

Mẫu đầu tiên của chuỗi có `power_delta_w = 0`. Giá trị này được tính liên tục giữa các chunk.

### Bước 6 – Lọc mẫu không hợp lệ

Một dòng được giữ lại khi thỏa tất cả điều kiện:

```text
timestamp hợp lệ
80 <= voltage_v <= 300
current_a >= 0
power_w >= 0
0 <= pf <= 1.05
không thiếu các trường đầu vào
```

Kết quả thực tế:

| Chỉ số | Số mẫu |
|---|---:|
| Raw ban đầu | 2.075.259 |
| Giữ lại | 2.049.280 |
| Bị loại | 25.979 |
| Tỷ lệ bị loại | khoảng 1,25% |
| Thời điểm đầu sau xử lý | `2006-12-16 17:24:00` |
| Thời điểm cuối sau xử lý | `2010-11-26 21:02:00` |

### Bước 7 – Các cột sau xử lý

File `uci_235_features.csv.gz` có các cột:

```text
timestamp, voltage_v, current_a, power_w, pf, power_delta_w
```

### Bước 8 – Tách train/test theo thời gian

Không shuffle dữ liệu. 80% phần đầu dùng để train, 20% phần cuối dùng để test:

| Tập | Số mẫu | Quy tắc |
|---|---:|---|
| Train | 1.639.424 | Phần đầu theo thời gian |
| Test | 409.856 | Phần cuối theo thời gian |
| Mốc bắt đầu test | — | `2010-02-05 04:29:00` |

Việc tách theo thời gian tránh để các điểm gần nhau của cùng một chuỗi rơi ngẫu nhiên vào cả train và test.

## 5. Đặc trưng đầu vào của AI

Vector đầu vào chính xác của model:

```text
X = [power_w, current_a, pf, power_delta_w]
```

| Vị trí | Tên | Đơn vị | Ý nghĩa |
|---:|---|---|---|
| 1 | `power_w` | W | Công suất tác dụng |
| 2 | `current_a` | A | Dòng điện |
| 3 | `pf` | không thứ nguyên | PF dẫn xuất trong UCI; PZEM có thể cung cấp PF đo/ước lượng của nó |
| 4 | `power_delta_w` | W | Mức thay đổi công suất so với mẫu trước |

Pipeline có `SimpleImputer(strategy="median")` được lưu cùng model. Dataset sau lọc không còn thiếu, nhưng imputer giúp xử lý an toàn hơn nếu inference gặp thiếu dữ liệu. Median đã học trên tập train:

```text
power_w        = 594.0 W
current_a      = 2.6 A
pf             = 0.9942551141
power_delta_w  = 0.0 W
```
