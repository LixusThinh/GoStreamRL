# Chính sách ABR

Dùng chung logic ra quyết định giữa Go native và WebAssembly. Trạng thái chỉ gồm thông tin người chơi có trước lúc yêu cầu segment. Lịch sử băng thông dùng Mbps, buffer dùng giây, kích thước dùng byte.

| File dự kiến | Trách nhiệm |
| --- | --- |
| `rate_based.go` | Ước lượng thông lượng từ lịch sử tải |
| `buffer_based.go` | Luật tuyến tính dựa trên buffer |
| `bola.go` | BOLA với tham số và nguồn công thức công khai |
| `ddqn.go` | Chọn hành động từ Q-value |
| `risk_aware.go` | Lọc theo rủi ro, xử lý khởi động và trường hợp tập rỗng |

Chỉ thêm file thực thi khi có hợp đồng và test. Không gọi luật buffer tuyến tính là BOLA.
