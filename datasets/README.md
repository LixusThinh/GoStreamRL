# Dữ liệu

Đặt nguồn gốc ở `raw/`, dữ liệu đã xử lý ở `processed/`. Cả hai thư mục đều được Git bỏ qua. Theo dõi manifest riêng có nguồn, giấy phép, đơn vị, hash, quy trình chuyển đổi và nhóm train/validation/test. Fixture nhỏ tự tạo để kiểm thử nằm ở `tests/fixtures/`.

## Phương án dữ liệu

| Nguồn | Vai trò |
| --- | --- |
| [Norway HSDPA](https://skulddata.cs.umass.edu/traces/mmsys/2013/pathbandwidth/) | Huấn luyện, validation và kiểm thử cùng nguồn theo nhóm tuyến riêng |
| [Ghent 4G](https://users.ugent.be/~jvdrhoof/dataset-4g/) | Kiểm thử ngoài nguồn, giữ riêng khi chọn mô hình |
| [Ireland 4G](https://cora.ucc.ie/handle/10468/6400) | Đánh giá độc lập sau khi xử lý timestamp trùng và các lượt đo đồng thời |
| [Big Buck Bunny](https://peach.blender.org/about/) | Video chuẩn cho simulator và trình phát |
| [Sintel](https://durian.blender.org/about/) | Kiểm tra khả năng thích ứng với nội dung khác |
| [Tears of Steel](https://mango.blender.org/about/) | Giữ riêng để đánh giá trên video chưa thấy |
| Trace tự sinh | Kiểm thử mất mạng, biến động và phục hồi, báo cáo riêng |

Chia theo tuyến và phiên gốc trước khi cắt cửa sổ. Chốt tỷ lệ sau khi kiểm tra thời lượng và phân bố các nhóm. Dùng cùng video, trace và offset khi so sánh các policy. Đo kích thước thực và thời lượng của từng segment ở sáu mức bitrate của simulator, với mục tiêu 4 giây mỗi segment.

Ưu tiên mở rộng bằng nhóm Download của [Ireland 5G](https://github.com/uccmisl/5Gdataset). Kiểm tra quyền phân phối trước khi chia sẻ dữ liệu hoặc video.

## Processed network traces

Use UTF-8 CSV (optional BOM) with this exact header and one sample per second.

```csv
second,rate_mbps
0,0.50
1,0
2,2
```

Each index i covers [i, i+1) seconds. Start at 0 and increment by one using unpadded integers. Keep outages as explicit zeros. Missing seconds, duplicate indices, blank rows, extra columns and wrong units are errors. Use unsigned decimal values with digits on both sides of any decimal point, without whitespace or exponents. Fractional rates must retain their decimal value through the simulator's float-to-string conversion.

Save the example locally as `datasets/processed/sample.csv` and run from the repository root.

```python
from ml.environments.trace_csv import load_trace_csv
from ml.evaluation.paired import Scenario, compare_baselines

rates = load_trace_csv("datasets/processed/sample.csv")
video = [([156250] * 6, 1)]
report = compare_baselines([Scenario("sample", rates, video, start_s=0.5)])
print(report.matched_names)  # ('sample',)
```

Convert source units and sampling intervals before import. Document conversion and splits in the manifest. Run `python -B scripts/check_s08.py` for a self-contained synthetic replay.

## Tải và xác minh dữ liệu mạng

Chạy từ thư mục gốc với Python 3.11 và curl trên PATH. Lần tải đầu cần kết nối HTTPS và hệ thống tệp hỗ trợ hard link.

```sh
python -B scripts/network_data.py fetch
python -B scripts/network_data.py verify
python -B scripts/check_s09.py
```

Lệnh `fetch` tải các tệp còn thiếu, giữ nguyên hai ZIP và kiểm tra SHA-256 trước khi đặt tệp vào vị trí đích. Lệnh `verify` kiểm tra ngoại tuyến. Checker dùng dữ liệu giả. [Danh mục SHA-256](sources.sha256) ghi dấu vân tay tính cục bộ từ lần tải đầu qua HTTPS. Các giá trị này phát hiện thay đổi so với bản đã lấy, chưa được nhà cung cấp ký xác nhận.

| Nguồn | Tệp gốc | Đơn vị đầu vào |
| --- | --- | --- |
| [Norway](https://skulddata.cs.umass.edu/traces/mmsys/2013/pathbandwidth/) | 86 log thuộc 11 tuyến | byte và ms ở cột 5 và 6 |
| [Ghent](https://users.ugent.be/~jvdrhoof/dataset-4g/logs/logs_all.zip) | 1 ZIP chứa 40 log | byte và ms ở cột 5 và 6 |
| [Ireland LTE](https://cs1dev.ucc.ie/misl/4G_Dataset/LTE_Dataset.zip) | 1 ZIP chứa 135 CSV | DL_bitrate theo kbit/s |

Mỗi tệp trong `raw/` có bản ghi `.json` đi kèm chứa URL, thời điểm tải UTC, số byte và SHA-256. Nếu thiếu một phần của cặp hoặc checksum sai, kiểm tra và lưu riêng cả cặp trước khi tải lại. Công cụ không tự ghi đè. Quyền phân phối lại ba nguồn chưa được xác nhận. Giữ dữ liệu và bản ghi tải trên máy. Chưa chuyển đổi hay chia tập ở bước này.

## Chuẩn hóa Norway và Ghent

Sau khi xác minh dữ liệu gốc, chạy một lần từ thư mục gốc. Công cụ từ chối ghi đè thư mục kết quả đã tồn tại.

```sh
python -B scripts/preprocess_traces.py
python -B scripts/check_s10.py --snapshot
```

Lệnh thứ hai đọc lại dữ liệu gốc và tính độc lập phần giao của từng khoảng đo với từng giây. Bỏ `--snapshot` để chỉ kiểm tra ví dụ tự tạo.

Phiên bản `datasets/processed/network-v1/` gồm CSV theo đoạn liên tục và `index.json`. Dùng trường `source` để truy ngược log gốc và nhóm các đoạn trước khi chia tập. Không coi từng CSV là một phiên đo độc lập. Kiểm tra các mục `quarantined` trước khi dùng dữ liệu. Ireland được xử lý riêng ở bước sau.

- Cột 2 là mốc cuối tính bằng ms. Cột 5 và 6 là số byte và thời lượng đo tính bằng ms. Bắt đầu tại mốc cuối đầu tiên trừ thời lượng đầu tiên. Bỏ qua tọa độ.
- Đảo thứ tự log giảm nghiêm ngặt. Cách ly log có mốc trùng, thứ tự lẫn lộn, khoảng đo chồng lấn hoặc dòng sai định dạng.
- Với khoảng trống dương tối đa 20 ms, dùng hiệu hai mốc cuối làm thời lượng và ghi tổng điều chỉnh trong `adjusted_ms`. Đây là giả định xử lý sai lệch đồng hồ của phiên bản đầu. Khoảng trống lớn hơn tách thành đoạn mới, ghi `gap_before_ms`. Không điền số 0 vào phần thiếu.
- Giả định tốc độ đều trong từng khoảng đo. Làm tròn số byte tích lũy ở biên giây tới số nguyên gần nhất, chọn số chẵn khi hòa. Lấy hiệu hai biên rồi chia cho 125000 để ra Mbps. Tổng byte trong các giây đầy đủ cộng `tail_bytes` bằng `input_bytes` của đoạn. Phần đuôi dưới một giây chỉ ghi trong manifest. Đoạn không đủ một giây không tạo CSV.

## Ireland 4G LTE và các đoạn đo liên tục

Chạy từ thư mục gốc sau khi xác minh ZIP của UCC. Lệnh đầu chỉ chạy một lần cho mỗi thư mục kết quả mới. Lệnh sau kiểm tra lại ngoại tuyến, không tạo lại dữ liệu.

```sh
python -B scripts/preprocess_ireland.py
python -B scripts/check_s11.py --snapshot
```

Trong `datasets/processed/ireland-v1/`, `index.json` liên kết từng nguồn với các CSV trong `traces.zip`, kèm SHA-256 và thống kê chất lượng. Đọc các mục `parts` theo từng nguồn. Mỗi CSV bắt đầu từ giây 0. Mốc bắt đầu gốc nằm trong manifest. Không ghi tọa độ hoặc mã trạm.

Quy ước phiên bản 1 dựa trên [mô tả phép đo của UCC](https://cora.ucc.ie/handle/10468/6400).

- Mỗi mẫu D đại diện một giây. Chia DL_bitrate từ kbit/s cho 1000 để được Mbps. Giữ D có tốc độ bằng 0. Loại I khỏi chuỗi tải. Giữ cả các lần đổi công nghệ mạng và thống kê NetworkMode trên toàn bộ dòng gốc.
- Mỗi timestamp chỉ đóng góp một mẫu khi các dòng cùng giây khớp cả State và DL_bitrate. Loại cả giây nếu hai trường này có xung đột. Đếm riêng số dòng dư và số giây xung đột. Cách ly toàn bộ file nếu đồng hồ lùi.
- Tách đoạn khi giây kế tiếp không liên tục. Không bù giây thiếu hay nối qua thời gian bị loại. Số giây thiếu chỉ tính timestamp vắng mặt trong khoảng từ đầu đến cuối file.
- Nhóm các khoảng thời gian giao nhau, kể cả hai đầu và giao bắc cầu, theo giờ ghi trong file. Đây là biện pháp phòng rò rỉ dữ liệu, chưa chứng minh các thiết bị cùng chuyến đi. Giữ cả nhóm trong cùng tập khi thiết kế đánh giá.

Với phiên bản này, đoạn dài nhất chỉ đạt 60 giây. Chỉ dùng để kiểm tra dữ liệu và khảo sát đoạn ngắn. Chưa dùng làm tập đánh giá độc lập cho phiên dài. Không xem các đoạn cùng nguồn là các phiên độc lập.

## Chia tập network-v1

Sau khi kiểm tra snapshot S10, chạy `python -B scripts/split_traces.py` một lần để tạo `datasets/processed/splits-v1.json` ở máy local. Kiểm tra lại bằng `python -B scripts/check_s12.py`. Manifest khóa SHA-256 của index, tham chiếu source và từng CSV. Không ghi đè. Mọi thay đổi snapshot cần xem xét lại cách chia.

Phương án v1 cố định theo tuyến trước khi cắt cửa sổ, không dùng seed hay kết quả policy. Trên 100060 giây Norway, bus, car, ferry và tram dùng huấn luyện (71950 s), train theo nghĩa tàu hỏa hai chiều dùng validation (11538 s), metro dùng test (16572 s). Chọn theo thời lượng gần 70/15/15 và tránh tách các nhóm có thể đo đồng thời. Giữ cả đoạn ngắn và tốc độ 0. Một log cách ly được ghi excluded. Ghent giữ riêng external_test (18018 s). Ireland-v1 chỉ dùng kiểm toán vì đoạn dài nhất 60 s.

Kiểm tra giao thời gian Norway dùng phút địa phương trong tên log đến phút đó cộng một phút và mốc kết thúc cuối tính bằng ms. Đây là ước lượng, chưa xác minh đồng bộ đồng hồ. Mỗi tập validation và test Norway chỉ có một tuyến, khác cả phương tiện so với tập huấn luyện. Không suy rộng kết quả sang mọi tuyến hay xem các đoạn cùng log là độc lập.

## Manifest v2 và hai chế độ điền gap

```sh
python -B scripts/build_dataset_manifest.py
```

Lệnh đọc lại Norway và Ghent đã xác minh, từ chối ghi đè `processed/network-v2/`. Kết quả: `datasets/manifests/network_traces.csv` và `splits_v2.csv` (theo dõi bằng Git), cùng CSV một chuỗi liên tục cho `hold_last` và `zero` trong `processed/network-v2/` (không theo dõi). Nhóm split là tuyến và ngày, không tách theo cửa sổ. Ghent là `ood_test`. License mọi nguồn là `UNKNOWN`. Xem [experiments/S08A.md](../experiments/S08A.md).

Ba biến thể nằm cạnh nhau: `hold_last`, `zero` (trải đều khoảng đo dài), `long_zero` (khoảng đo dài coi là mất mạng) và `stress` (copy Norway chèn outage Markov, nhãn riêng, bảng `stress_traces.csv`).
