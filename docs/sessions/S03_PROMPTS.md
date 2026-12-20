# S03 · Giao việc lượt 1

Dùng cùng thư mục trên [nhánh S03](https://github.com/LixusThinh/GoStreamRL/tree/feature/s03-qoe-reward). [Hợp đồng S03](S03.md) là nguồn chung. Giao song song phần triển khai và thiết kế test. Phần xác nhận cuối của Antigravity cần hash của hai module OpenCode.

## OpenCode

```text
S03-OC lượt 1 tại D:\Projects\GoStreamRL, nhánh feature/s03-qoe-reward. Đọc AGENT.md, docs/sessions/S03.md, mục S03 trong docs/reports/CODEX.md và nhật ký cá nhân. Chỉ tạo ml/evaluation/qoe.py, ml/training/reward.py và nối docs/reports/OPENCODE.md. Cài score_step, evaluate_qoe, training_reward và hai dataclass theo đặc tả. Dùng chung công thức cho một bước và cả phiên. Giữ QoE thô độc lập với clipping. Tự kiểm tra mốc đầu, đổi lên/xuống, đứng hình 5 s, chờ và đầu vào sai. Chạy các lệnh S03, báo kết quả, phần chưa chạy và SHA-256 từng file sản phẩm ngay khi bản cuối sẵn sàng. Không sửa S01/S02, test, fixture hoặc Git. Dừng tại READY_FOR_REVIEW.
```

## Antigravity

```text
S03-AG lượt 1 tại D:\Projects\GoStreamRL, nhánh feature/s03-qoe-reward. Đọc AGENT.md, docs/sessions/S03.md, mục S03 trong docs/reports/CODEX.md và nhật ký cá nhân. Chỉ tạo tests/test_qoe.py, tests/test_reward.py và nối docs/reports/ANTIGRAVITY.md. Thiết kế unittest độc lập trước khi xem code, dùng mốc tính tay hoặc Decimal, không đọc đáp án từ fixture. Bao phủ các ca biên và bất biến trong hợp đồng. Khi OpenCode bàn giao, khớp SHA-256 cả hai module, review logic, chạy lại các lệnh S03 và báo hash cả code lẫn test. Nếu code chưa đủ hoặc chưa có hash cuối, ghi WAITING_IMPL, tiếp tục đối chiếu khi có bàn giao. Không sửa sản phẩm, S01/S02, fixture hoặc Git.
```

Sau khi cả hai bàn giao, gửi Codex “Review S03 lần 1”.
