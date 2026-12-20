# GoStreamRL

Đồ án VOD MPEG-DASH nghiên cứu cách giảm đứng hình khi lựa chọn bitrate bằng Double DQN. Go phục vụ video và chạy policy, Python mô phỏng và huấn luyện, TypeScript tích hợp dash.js.

**Hiện tại** đã có khung dự án, server kiểm tra sức khỏe và hợp đồng S01. Chưa có simulator hoàn chỉnh, mô hình đã huấn luyện hay trình phát video. Chưa có kết quả thực nghiệm mới.

## Điều phối

Đọc [AGENT.md](AGENT.md) trước khi sửa. Lixus giao [hai prompt S01](docs/sessions/S01_PROMPTS.md) cho hai công cụ riêng. [Hợp đồng S01](docs/sessions/S01.md) xác định API, đơn vị và ranh giới file. Không cần Go hoặc Docker cho S01.

| Người thực hiện | Nội dung | Nhật ký |
| --- | --- | --- |
| OpenCode | Triển khai đồng hồ mạng | [OPENCODE.md](docs/reports/OPENCODE.md) |
| Antigravity | Kiểm thử độc lập và review | [ANTIGRAVITY.md](docs/reports/ANTIGRAVITY.md) |
| Codex | Nghiệm thu cuối và điều phối phiên sau | [CODEX.md](docs/reports/CODEX.md) |

## Kiểm tra từ thư mục gốc

Dùng Python 3.11 và Git. Hai lệnh sau kiểm tra đáp án fixture và so sánh phạm vi S01 với mốc bàn giao.

```powershell
python -B scripts/check_s01.py --fixtures-only
python -B scripts/check_scope.py
```

Khi đã có cả implementation và test độc lập, chạy thêm các lệnh sau.

```powershell
python -B scripts/check_s01.py
python -B -m unittest -v tests.test_trace_clock
```

Mốc SHA-256 hỗ trợ phát hiện sửa nhầm trước commit đầu tiên. Nó bỏ qua chính manifest và file bị Git ignore. Codex vẫn phải đọc diff, kiểm tra nhật ký và xác định quyền ghi từng agent.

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
| `tests`, `scripts`, `docs` | Kiểm thử, kiểm chứng và điều phối |

Thứ tự dự kiến là đồng hồ mạng → buffer và QoE → baseline tái lập → DDQN và bộ lọc rủi ro → Go/DASH và đối chiếu trình duyệt. Mỗi mốc chỉ mở sau khi có kết luận của phiên trước.
