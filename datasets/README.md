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
