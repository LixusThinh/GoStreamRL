# S04 · Bàn giao lượt 1

Giao song song tại [nhánh S04](https://github.com/LixusThinh/GoStreamRL/tree/feature/s04-abr-environment) trong cùng working tree local. [Hợp đồng](S04.md) quy định API và phạm vi ghi. Codex đã viết bản tích hợp đầu. OpenCode tiếp quản module. Antigravity thiết kế test độc lập và chốt sau khi OpenCode bàn giao hash cuối.

## OpenCode

```text
S04-OC lượt 1 tại D:\Projects\GoStreamRL, nhánh feature/s04-abr-environment. Đọc AGENT.md, docs/sessions/S04.md, mục S04 trong docs/reports/CODEX.md và nhật ký riêng. Kiểm tra git status và hash bản tích hợp của Codex trước khi tiếp quản ml/environments/abr.py. Chỉ sửa module này khi tái hiện được lỗi theo hợp đồng và nối docs/reports/OPENCODE.md. Tự kiểm tra đủ sáu action, tính nhân quả, Fraction, bước lỗi không thay đổi lịch sử, reset và đối chiếu S02–S03. Chạy lệnh trong brief. Ghi rõ kết quả, phần chưa chạy và SHA-256 cuối của module kể cả khi không sửa. Không sửa test, fixture, checker, S01–S03 hay Git. Dừng ở READY_FOR_REVIEW.
```

## Antigravity

```text
S04-AG lượt 1 tại D:\Projects\GoStreamRL, nhánh feature/s04-abr-environment. Đọc AGENT.md, docs/sessions/S04.md và nhật ký riêng. Chỉ tạo tests/test_abr.py và nối docs/reports/ANTIGRAVITY.md. Thiết kế unittest từ brief trước khi xem code và phần đáp án trong báo cáo Codex. Tự tính timeline, bitrate, throughput và điểm cho ca mới. Không lấy expected từ checker, fixture hoặc sản phẩm. Thử thay đổi hậu tố trace, ô chưa chọn, chờ, stall, lỗi S01/S03, reset, terminal, kiểu và bất biến. Sau đó đọc phần bàn giao S04 của Codex và OpenCode, review độc lập logic Codex đã viết cùng mọi thay đổi. Chạy các lệnh nghiệm thu, báo SHA-256 cả code và test. Nếu thiếu hash cuối của OpenCode, ghi WAITING_IMPL và xác nhận lại khi có hash. Không sửa sản phẩm hay Git.
```

Sau hai bàn giao, Codex kiểm tra file thật, phạm vi và hash, chạy lại hồi quy cùng một ca độc lập mới trước khi kết luận S04.
