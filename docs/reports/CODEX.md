# Codex · Nhật ký điều phối và nghiệm thu

Codex ghi kết luận từng lượt tại đây. Chủ dự án quyết định phạm vi. Quy tắc chung nằm trong [AGENT.md](../../AGENT.md).

### S00 · Khởi tạo và bàn giao · 2026-12-20T08:40:55+07:00 đến 2026-12-20T08:45:17+07:00

- Đã khởi tạo Git local trên nhánh main trong thư mục trống D:\Projects\GoStreamRL. Không commit, không cấu hình remote. Khung có Go, ML, web, test, dữ liệu, thí nghiệm, tài liệu và ba nhật ký riêng.
- Tạo server Go tối thiểu, health test và cấu hình Compose. Đã xác minh `docker compose config --quiet` trả 0. Chưa tìm thấy Go SDK trong PATH và các vị trí đã kiểm tra. Docker Engine chưa kết nối được. Chưa build, chạy go test hay gọi HTTP.
- Python 3.11.9. Lệnh `python -B scripts/check_s01.py --fixtures-only` xác minh 6/6 đáp án fixture bằng kiểm tra dung lượng trên khoảng thời gian. Khi chạy không có cờ, mã thoát 2 với WAITING_IMPL đúng dự kiến vì module chưa có.
- Quyết định khởi đầu bằng đồng hồ mạng Python để xử lý lỗi mất phần giây lẻ trước khi tính buffer và QoE. Chưa sửa repo tham khảo, chưa train, chưa benchmark.
- [S01](../sessions/S01.md) đang mở để chủ dự án giao [hai prompt](../sessions/S01_PROMPTS.md). Chưa nhận báo cáo thực hiện của hai agent. Không có tác vụ giám sát nền.

### S01 · Kế hoạch review

1. Đọc [OpenCode](OPENCODE.md) và [Antigravity](ANTIGRAVITY.md), kiểm tra file thật kể cả untracked. Dùng `python -B scripts/check_scope.py` để đối chiếu phạm vi với mốc đầu phiên. Kiểm tra cả bản thân manifest và phần nhật ký có bị ghi đè hay không.
2. Chạy `python -B scripts/check_s01.py`, `python -B -m unittest -v tests.test_trace_clock` và một ca mới tính tay. Kiểm tra các trường hợp biên mất mạng, hết trace và bảo toàn thời gian khi chia nhỏ lượt tải.
3. Kết luận theo bằng chứng, ghi phần chưa xác minh và giao hai prompt mới. Chưa đóng S01 nếu thiếu review độc lập.
