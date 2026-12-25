# S08C–D: Starlink và FCC synthetic

## Starlink (StarNet, US)

- Nguồn: thư mục US trong https://github.com/ConnectedSystemsLab/StarNet (liên kết Google Drive trong README). Tải bằng `gdown` trong venv riêng. Tải xong thư mục US khoảng 5 GB, gồm 16 phiên log. Germany và Canada không tải. License UNKNOWN.
- Chỉ đọc `network_measurements.log` (văn bản). Không mở file pickle `dataset_*.pkl`, `aggregated_dataset_tp_sat.pkl` và `sat_stats.npy`, nên restricted unpickler không cần dùng.
- Log có mẫu `TP: x Mbits/sec` mỗi ~0,1 s (3 chữ số có nghĩa). Mỗi giây đầy đủ = trung bình các mẫu của giây đó; giây có dưới 8 mẫu kết thúc đoạn (khoảng trống log không phải outage). Đoạn ngắn hơn 193 s bị bỏ (1 đoạn, 1 s).
- Kết quả: 18 đoạn, 2,491,250 giây, mean mỗi đoạn 0–217 Mbps (median 75,7). Toàn bộ `ood_test`.
- **Cảnh báo:** 10/18 đoạn có hơn 50% giây bằng 0 (cột `quality_flag=mostly_zero`), một đoạn 22,180 s toàn zero. Log không phân biệt được dish mất mạng với probe không chạy, nên các giây zero này không được báo cáo là outage quan sát được. Báo riêng các đoạn này.
- Thang băng thông (hàng chục đến hàng trăm Mbps) vượt xa ladder lõi 0,3–4,3 Mbps, nên chỉ hợp với ladder cao cho OOD.
- Mã: `ml/environments/starlink_convert.py`, `scripts/build_starlink_manifest.py`, `tests/test_starlink_convert.py`.

## FCC synthetic

- Phân phối thật: `datasets/manifests/fcc_distribution.json`, 99 phân vị của Mbps mỗi test `curr_httpgetmt` (Oct 2018 + Feb 2019), chỉ lấy test trong 0,2–6 Mbps (475,306 test trên 3,602,297). FCC không có biến thiên trong test, nên mức của mỗi trace lấy từ bảng này, còn dao động trong trace là giả định.
- Dao động: AR(1) trên log-rate, phi 0,95 (tự đặt). `calm`: sigma_log bằng cv theo đơn vị đo (0,1184, đo thật giữa các test cách nhau cỡ 1 giờ). `variable`: sigma_log gấp 3 (tự đặt). Mỗi hàng ghi `parameter_origin`.
- 100 trace mỗi biến thể, mỗi trace 200 s, nhãn `synthetic`, split `synthetic` (không dùng để kết luận đánh giá). Mean mỗi trace 0,47–6,65 Mbps, median 2,96.
- Mã: `ml/environments/fcc_synthetic.py`, `scripts/build_fcc_synthetic.py`, `tests/test_fcc_synthetic.py`.
