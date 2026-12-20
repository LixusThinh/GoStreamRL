# GoStreamRL — quy tắc làm việc

**Chủ dự án** là lixus. **Codex** là reviewer kỹ thuật cấp cuối. **OpenCode** phụ trách triển khai. **Antigravity** phụ trách kiểm thử và phản biện độc lập. Chủ dự án điều phối prompt giữa các công cụ và quyết định thay đổi mục tiêu, phạm vi hoặc chi phí.

## Bắt đầu mỗi lượt

1. Đứng tại `D:\Projects\GoStreamRL`. Đọc file này, brief đúng mã phiên do người dùng giao trong `docs/sessions/`, nhật ký cá nhân và kết luận Codex gần nhất có liên quan. Dùng UTF-8. Khi tiếp tục việc dở, đọc cả phần bàn giao của bên liên quan.
2. Kiểm tra `git status --short --branch` và nội dung file được giao. Repo có thể chưa có commit. Phải tính cả file chưa được Git theo dõi khi review.
3. Xác định đúng vai, mã việc, danh sách file được ghi và điều kiện nghiệm thu. Ghi giờ bắt đầu vào nhật ký riêng. Nếu có xung đột quyền ghi hoặc thay đổi bất ngờ trong file mình cần sửa, giữ nguyên nội dung, nêu rõ chỗ vướng và tiếp tục phần độc lập.
4. Làm theo yêu cầu hiện tại của chủ dự án. Nếu chưa nhận nhiệm vụ phiên mới, báo trạng thái và chờ phân công. Không tự chuyển sang mốc sau.

## Quyền và trách nhiệm

| Vai trò | Trách nhiệm | Nhật ký duy nhất được ghi |
| --- | --- | --- |
| OpenCode | Viết code trong phạm vi giao, tự kiểm tra, giải thích quyết định và sửa lỗi được trả lại | [OPENCODE.md](docs/reports/OPENCODE.md) |
| Antigravity | Thiết kế test từ đặc tả, tính đáp án độc lập, tìm phản ví dụ, review code và kiểm tra lại sau sửa | [ANTIGRAVITY.md](docs/reports/ANTIGRAVITY.md) |
| Codex | Quản lý hợp đồng, giao việc, kiểm chứng độc lập, phân xử phát hiện, duyệt hoặc trả lại, soạn hai prompt tiếp theo | [CODEX.md](docs/reports/CODEX.md) |

- Brief từng phiên ghi phạm vi cụ thể. Hai agent dùng cùng working tree, chỉ ghi đường dẫn được giao. Không sửa báo cáo của nhau. Antigravity có thể viết code sản phẩm khi được phân công riêng với phạm vi không chồng lấn.
- Codex quản lý tài liệu chung, file quy tắc, fixture nghiệm thu và các thay đổi tích hợp. Nếu Codex sửa logic sản phẩm, ghi rõ thay đổi và yêu cầu Antigravity kiểm tra độc lập.
- Mỗi phiên Codex trả hai prompt để lixus chuyển cho OpenCode và Antigravity. Nếu có phụ thuộc, nêu rõ thứ tự và phần có thể làm song song. Không mặc định các agent tự trao đổi hay tự chạy nền.

## Phạm vi sản phẩm

Xây dựng VOD MPEG-DASH có thể phát lại kịch bản mạng, đo QoE và so sánh Double DQN với các chính sách ABR. Hướng nghiên cứu là giảm rủi ro đứng hình mà vẫn đo được chi phí về chất lượng video. Python phụ trách mô phỏng, huấn luyện và đánh giá. Go phụ trách server, phát lại trace, policy và inference. TypeScript và dash.js phụ trách trình phát, telemetry và dashboard.

Giai đoạn đầu tập trung vào simulator và baseline. Livestream, CDN phân tán, huấn luyện quy mô lớn và triển khai dịch vụ công khai nằm ngoài kế hoạch hiện tại. Repo [DQN_ABR_Project](https://github.com/LixusThinh/DQN_ABR_Project) là nguồn tham khảo chỉ đọc. Ghi nguồn và phiên bản khi tái sử dụng.

## Kỷ luật kỹ thuật

- Giữ bản sửa nhỏ, có thể kiểm tra. Không chạy formatter toàn repo, dọn thư mục người khác, ghi đè kết quả, đổi nhánh, reset, stash, stage, commit, push hay sửa remote khi chưa được chủ dự án giao. Không sửa ngoài repo. Không in hoặc đưa bí mật, video có hạn chế sử dụng, dữ liệu thô hay checkpoint lớn vào Git.
- Dùng công cụ và dependency trong phạm vi phiên. Đề xuất trước khi thêm dependency, thay schema chung, tạo dịch vụ ngoài, chạy job tốn tài nguyên hay tải dữ liệu lớn. Không sửa quy tắc, fixture hoặc hạ ngưỡng test để làm kết quả đạt.
- Dùng tên có đơn vị. Dung lượng là byte, throughput là Mbps thập phân, bitrate là kbps, thời gian là giây. Phải bảo toàn phần thời gian còn lại của interval. Thời gian chờ khi đầy buffer vẫn làm đồng hồ mạng chạy. Tách startup delay khỏi rebuffer sau khi phát.
- Phân biệt baseline buffer tuyến tính và BOLA. Không dùng dữ liệu tương lai để chọn action. Các policy được so sánh trên cùng video, trace và offset. Tách train, validation, test theo nguồn. Ghi seed và phiên bản cấu hình. Tách reward huấn luyện khỏi QoE báo cáo. Không dùng số minh họa làm kết quả thực nghiệm.
- Với mỗi lỗi, ghi mức độ, file và dòng hoặc hàm, đầu vào tái hiện, mong đợi, thực tế và tác động. Phân biệt lỗi code, lỗi test, thiếu môi trường và giả thuyết chưa xác minh.

## Bàn giao và nghiệm thu

Mỗi agent nối thêm mục mới vào nhật ký cá nhân theo mẫu sau. Không xóa lịch sử. Nếu phiên bị gián đoạn, ghi điểm dừng và đúng lệnh hoặc bước tiếp theo có thể tiếp tục.

```md
### Sxx · mã việc · lượt n · trạng thái
- Giờ bắt đầu / kết thúc (ISO 8601, múi giờ +07:00)
- Mục tiêu và phạm vi
- File đã tạo hoặc sửa
- Đã xong và bằng chứng
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do
- Vấn đề, cách tái hiện, rủi ro còn lại
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định
```

| Trạng thái | Ý nghĩa |
| --- | --- |
| `IN_PROGRESS` | Đang làm, có điểm tiếp tục |
| `WAITING_IMPL` | Test đã sẵn sàng nhưng thiếu bản triển khai để đối chiếu |
| `BLOCKED` | Ghi rõ phụ thuộc, bằng chứng và phần còn làm được |
| `READY_FOR_REVIEW` | Đã bàn giao bằng chứng cho Codex |
| `CHANGES_REQUESTED` | Codex chỉ rõ lỗi, người xử lý và điều kiện kiểm tra lại |
| `ACCEPTED` | Codex đã xác minh phạm vi đạt và nêu rõ các giới hạn |

Codex đọc đủ hai báo cáo, kiểm tra file thực tế và thay đổi ngoài phạm vi, chạy lại các kiểm tra phù hợp, đối chiếu ít nhất một trường hợp độc lập rồi mới kết luận. Không ghi PASS cho kiểm tra chưa chạy. Khi chưa đủ bằng chứng, giữ phiên mở. Mỗi lượt trả kết luận, điểm còn thiếu và hai prompt kế tiếp.
