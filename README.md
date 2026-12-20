# GoStreamRL

Đồ án VOD MPEG-DASH nghiên cứu cách giảm đứng hình khi lựa chọn bitrate bằng Double DQN. Go phục vụ video và chạy policy, Python mô phỏng và huấn luyện, TypeScript tích hợp dash.js.

**S01 đã nghiệm thu** trong [PR #1](https://github.com/LixusThinh/GoStreamRL/pull/1). Đồng hồ mạng dùng `finish_time_exact_s` và truyền trực tiếp `Fraction` khi nối các lượt tải. Chỉ dùng `finish_time_s` cho đầu ra dạng float. **S02** mô phỏng bộ đệm, thời gian khởi động và đứng hình. Chưa huấn luyện mô hình hoặc triển khai player.

## Kiểm tra từ thư mục gốc

Dùng Python 3.11 và thư viện chuẩn.

```powershell
python -B scripts/check_s01.py
python -B scripts/check_s02.py
python -B -m unittest discover -s tests
```

## Khởi động server tối thiểu

Với Go 1.22 trở lên, chạy `go test ./...` rồi `go run ./cmd/server`. Hoặc dùng Docker Engine và `docker compose up server` nếu image đã có hoặc có thể tải. Mở [healthz](http://127.0.0.1:8080/healthz) để kiểm tra phản hồi `ok`. Chỉ endpoint này được khai báo trong phiên khởi tạo.

## Cấu trúc và mốc dự kiến

| Đường dẫn | Vai trò |
| --- | --- |
| `cmd/server`, `cmd/benchmark`, `cmd/wasm` | Server, CLI benchmark và điểm vào WASM |
| [internal/abr](internal/abr/README.md), [internal/inference](internal/inference/README.md) | Policy và suy luận Go |
| `internal/streaming`, `internal/emulator`, `internal/telemetry`, `internal/experiment`, `internal/metrics` | DASH, phát lại mạng, log và đo lường |
| `ml/environments`, `ml/agents`, `ml/training`, `ml/evaluation`, `ml/export` | Môi trường, thuật toán, huấn luyện, đánh giá, xuất trọng số |
| `web/player`, `web/dashboard`, `web/wasm` | Trình phát, dashboard và tài nguyên WASM |
| [datasets](datasets/README.md), [models](models/README.md), [experiments](experiments/README.md) | Quy ước dữ liệu, model và bằng chứng thực nghiệm |
| `tests`, `scripts` | Kiểm thử và kiểm chứng |

Thứ tự dự kiến là đồng hồ mạng → buffer và QoE → baseline tái lập → DDQN và bộ lọc rủi ro → Go/DASH và đối chiếu trình duyệt.
