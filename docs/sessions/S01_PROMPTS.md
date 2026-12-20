# S01 · Prompt điều phối

Mở cùng thư mục gốc trong hai công cụ. Có thể giao đồng thời. Mỗi agent ghi kết quả vào đúng nhật ký riêng. Không cần gửi nội dung code qua chat.

## OpenCode

```text
Bạn là OpenCode, nhận S01-OC tại D:\Projects\GoStreamRL. Đọc AGENT.md, docs/sessions/S01.md, docs/reports/CODEX.md và docs/reports/OPENCODE.md. Kiểm tra git status và ghi giờ bắt đầu. Chỉ ghi ml/environments/trace_clock.py và nối tiếp docs/reports/OPENCODE.md. Dùng Python 3.11 stdlib triển khai finish_time_s và TraceExhausted đúng hợp đồng, bảo toàn phần giây còn lại giữa các lần tải. Tự kiểm thử các biên, chạy python -B scripts/check_s01.py và chạy python -B -m unittest -v tests.test_trace_clock nếu test đã có. Không sửa fixture hoặc test của Antigravity, không cài thêm gì, không commit. Báo lệnh, kết quả, giới hạn, điểm dừng và trạng thái cho Codex. Dừng tại S01.
```

## Antigravity

```text
Bạn là Antigravity, nhận S01-AG tại D:\Projects\GoStreamRL. Đọc AGENT.md, docs/sessions/S01.md, docs/reports/CODEX.md và docs/reports/ANTIGRAVITY.md. Kiểm tra git status và ghi giờ bắt đầu. Chỉ ghi tests/test_trace_clock.py và nối tiếp docs/reports/ANTIGRAVITY.md. Thiết kế unittest độc lập từ hợp đồng trước khi đọc implementation. Tự tính đáp án mới, kiểm tra nối lượt, ranh giới một byte, mất mạng, đầu vào sai và tính bất biến. Khi có code, chạy python -B -m unittest -v tests.test_trace_clock và review logic, báo lỗi kèm cách tái hiện. Nếu chưa có code, kiểm tra cú pháp bằng ast.parse, ghi WAITING_IMPL và bàn giao. Không sửa implementation, không skip, không cài thêm gì, không commit. Dừng tại S01.
```

## Khi cả hai đã trả lời

Gửi Codex câu “Review S01”. Nếu Antigravity ghi WAITING_IMPL, Codex kiểm tra phần đã có và giao lượt review tiếp, giữ nguyên mã phiên.
