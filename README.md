# GoStreamRL

Đồ án VOD MPEG-DASH nghiên cứu cách giảm đứng hình khi lựa chọn bitrate bằng Double DQN. Go phục vụ video và chạy policy, Python mô phỏng và huấn luyện, TypeScript tích hợp dash.js.

**S01 và S02 đã nghiệm thu** trên `develop`. [PR #1](https://github.com/LixusThinh/GoStreamRL/pull/1) cung cấp đồng hồ mạng. [PR #4](https://github.com/LixusThinh/GoStreamRL/pull/4) bổ sung mô phỏng bộ đệm, khởi động và đứng hình. **S03 đang triển khai** cách tính QoE và reward huấn luyện. Chưa huấn luyện mô hình hoặc triển khai player.

## Điều phối

Đọc [AGENT.md](AGENT.md) trước khi sửa. Lixus giao [hai prompt S03](docs/sessions/S03_PROMPTS.md) theo [hợp đồng S03](docs/sessions/S03.md) trên nhánh `feature/s03-qoe-reward`. Khi nối lượt tải [S01](docs/sessions/S01.md) và mô phỏng [S02](docs/sessions/S02.md), truyền `finish_time_exact_s` dưới dạng `Fraction`. Chỉ dùng `finish_time_s` cho đầu ra dạng float.

| Người thực hiện | Nội dung | Nhật ký |
| --- | --- | --- |
| OpenCode | Triển khai logic mô phỏng | [OPENCODE.md](docs/reports/OPENCODE.md) |
| Antigravity | Kiểm thử độc lập và review | [ANTIGRAVITY.md](docs/reports/ANTIGRAVITY.md) |
| Codex | Nghiệm thu cuối và điều phối phiên sau | [CODEX.md](docs/reports/CODEX.md) |

## Kiểm tra từ thư mục gốc

Dùng Python 3.11 và Git. Kiểm tra hồi quy S01, S02 và dữ liệu mẫu S03 trước khi bắt đầu.

```powershell
python -B scripts/check_s01.py
python -B scripts/check_s02.py
python -B -m unittest tests.test_trace_clock tests.test_playback
python -B scripts/check_s03.py --fixtures-only
python -B scripts/check_s03_scope.py
```

Khi đã có cả implementation và test độc lập, chạy thêm các lệnh sau.

```powershell
python -B scripts/check_s03.py
python -B -m unittest discover -s tests
python -B scripts/check_s03_scope.py
git diff --check
```

Mốc phạm vi S03 là commit đầu tiên thêm đặc tả S03 trên nhánh này. Công cụ so sánh cả file chưa được theo dõi, loại trừ file bị Git ignore. Codex đối chiếu thêm báo cáo và quyền ghi của từng agent.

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
