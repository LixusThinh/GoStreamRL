# Antigravity · Nhật ký kiểm thử và phản biện

Ghi nối tiếp theo [AGENT.md](../../AGENT.md). Mỗi lượt ghi giờ bắt đầu, thời điểm dừng, file đã sửa, lệnh và kết quả, điểm chưa xong, lỗi tái hiện được và đề nghị review.

## Phiếu giao ban đầu · S01-AG

- Trạng thái lúc giao là `ASSIGNED`. Đây là phiếu do Codex tạo, chưa phải báo cáo thực hiện.
- Đọc [hợp đồng S01](../sessions/S01.md). Phụ trách `tests/test_trace_clock.py`.
- Thiết kế test độc lập trước khi xem code sản phẩm. Nếu code chưa có, ghi `WAITING_IMPL` và để lại lệnh chạy tiếp. Không kết luận đạt khi mới kiểm tra cú pháp.

## Các lượt thực hiện

### S01 · S01-AG · lượt 1 · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T08:48:20+07:00 / 2026-12-20T08:55:41+07:00
- Mục tiêu và phạm vi:
  - Giai đoạn 1: Thiết kế bộ kiểm thử độc lập `tests/test_trace_clock.py` hoàn toàn từ đặc tả [S01](../sessions/S01.md) trước khi đọc `ml/environments/trace_clock.py`, dùng Python 3.11 `unittest` và thư viện chuẩn, sai số tuyệt đối `1e-9` s.
  - Giai đoạn 2: Review logic, đơn vị, sai số floating point, tìm phản ví dụ trên `ml/environments/trace_clock.py`, bổ sung ca hồi quy phản ví dụ vào `tests/test_trace_clock.py` và chạy kiểm chứng.
  - Phạm vi ghi: chỉ `tests/test_trace_clock.py` và `docs/reports/ANTIGRAVITY.md`. Không sửa implementation của OpenCode, không sửa fixture/hợp đồng của Codex, không commit/push.
- File đã tạo hoặc sửa:
  - `tests/test_trace_clock.py` (tạo mới — 39 test độc lập giai đoạn 1 + 4 test phản ví dụ giai đoạn 2 = 43 test)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - Giai đoạn 1 (trước khi đọc `ml/environments/trace_clock.py`): viết 39 test độc lập ngoài fixture Codex bao phủ đầy đủ 12 hạng mục bắt buộc + ca hồi quy mất phần giây lẻ còn lại giữa 2 lượt tải:
    - Fractional time consumption (giữa đoạn, phi nhị phân, qua nhiều đoạn, tốc độ dưới 1 byte/s để bắt lỗi cắt phần nguyên byte).
    - Hồi quy mất phần thời gian còn lại giữa các segment: 5 segment liên tiếp trong cùng 1 giây `[4.0]` và 3 segment qua ranh giới băng thông bất đối xứng `[2.0, 8.0, 1.0]` đối chiếu với lượt tải gộp.
    - Multiple sequential downloads: chuỗi 6 segment DASH quy mô thực tế trên trace 12 giây có mất mạng.
    - Exact interval boundaries: biên đoạn nguyên, biên trước mất mạng (trả thời điểm sớm nhất), biên trước chuỗi 0 cuối trace.
    - One-byte boundary cases: `N-1 / N / N+1` tại ranh giới trước mất mạng, tại cuối trace, ở tốc độ thực tế `100 Mbps` (1 byte = `8e-8` s >> `1e-9` s), gần cuối trace với `start_s = 2 - 1/1024`, và trên trace dài `1000 s` (`250_000_000` byte).
    - Zero bandwidth, temporary network outage (mất mạng nhiều giây, bắt đầu giữa mất mạng, nhiều đoạn mất mạng xen kẽ).
    - Trace exhaustion (`TraceExhausted` kế thừa `RuntimeError`, không quay vòng, `start_s == len(rates)` với `size_bytes = 1`, chỉ còn toàn `0`).
    - Zero-byte download (`start_s = 0`, lẻ, giữa mất mạng, cuối trace, trả đúng `start_s`).
    - Invalid input (`ValueError` cho mọi container sai/rỗng, phần tử âm/NaN/Inf/bool/str/Decimal/complex, kiểm tra toàn bộ trace trước khi xử lý kể cả khi `size_bytes == 0` hoặc tải xong ở giây 0, `start_s` ngoài `[0, len]` hoặc bool/NaN/Inf, `size_bytes` âm/float/bool).
    - Input immutability (kiểm tra list đầu vào không bị sửa ở cả nhánh thành công, 0 byte, `TraceExhausted`, `ValueError`), deterministic behavior (20 lần gọi xen kẽ), split-download equivalence (chia 2 phần, chia 15 đoạn không đều, chia vi mô 100 lần x 1 byte qua ranh giới mất mạng, tương đương `TraceExhausted`) và đối chiếu trace phi nhị phân 300 giây với oracle `Fraction` độc lập.
  - Giai đoạn 2 (sau khi hoàn thành 39 test): đọc và review `ml/environments/trace_clock.py` (111 dòng). Chạy 39 test đầu đạt 39/39; kiểm tra sâu phát hiện 4 lỗi thật ở `ml/environments/trace_clock.py` và bổ sung 4 test phản ví dụ (tổng 43 test).
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `main`, chưa có commit, working tree chỉ có thay đổi trong phạm vi (cùng file của OpenCode và bộ khung ban đầu).
  - `python --version`: `Python 3.11.9`.
  - `python -B -m unittest -v tests.test_trace_clock` (sau Giai đoạn 1, 39 test): `Ran 39 tests in 0.069s — OK`.
  - `python -B scripts/check_s01.py`: `Fixture arithmetic verified: 6 cases`, `PASS` 6/6 fixture Codex.
  - `python -B -m unittest -v tests.test_trace_clock` (sau Giai đoạn 2, bổ sung 4 test phản ví dụ, tổng 43 test): `Ran 43 tests in 0.073s — FAILED (failures=5, errors=1)` (39 pass, 3 subtests fail trong `test_int_and_float_start_s_produce_consistent_results`, 1 fail trong `test_split_download_equivalence_decimal_rate_before_outage`, 1 fail trong `test_strictly_later_start_time_does_not_fabricate_capacity_across_outage`, 1 error `OverflowError` trong `test_trace_exhaustion_with_large_int_size_bytes`).
  - Phần chưa chạy: không có (toàn bộ kiểm tra phạm vi S01-AG đã chạy trên Python 3.11.9).
- Vấn đề, cách tái hiện, rủi ro còn lại:
  1. **[HIGH · Lỗi code] Bất nhất giữa `start_s` kiểu `int` và `float` có cùng giá trị toán học, đồng thời lan sai số sang các khoảng sau**
     - Vị trí: `ml/environments/trace_clock.py`, dòng 84 (`start_ulp = math.ulp(start_s) if isinstance(start_s, float) else 0.0`) và dòng 99–104 (`tolerance = min(Fraction(bytes_per_second) * Fraction(start_ulp), Fraction(1, 4))` trong vòng lặp `while`).
     - Đầu vào tái hiện:
       - (a) `finish_time_s([0.3, 0.3], 1, 37_500)` so với `finish_time_s([0.3, 0.3], 1.0, 37_500)`.
       - (b) `rates = [0.0]*1000 + [100.0 - 1e-11, 0.0, 1.0]`, `size_bytes = 12_500_000`, `start_s = 1000` so với `start_s = 1000.0`.
       - (c) `rates = [0.0]*1000 + [1.0, 100.0 - 1e-11, 0.0, 1.0]`, `size_bytes = 12_625_000`, `start_s = 1000` so với `start_s = 1000.0` (lỗi lan sang khoảng `index = 1001` dù khoảng đó không hề bắt đầu ở `start_s`).
     - Mong đợi: `start_s` kiểu `int` và `float` cùng giá trị phải cho kết quả nhất quán (cùng trả về trong sai số `1e-9` s hoặc cùng ném `TraceExhausted`); riêng (b) phải trả `1002.00000000001` s và (c) phải trả `1003.00000000001` s cho cả `int` lẫn `float`.
     - Thực tế:
       - (a) `start_s=1` ném `TraceExhausted`; `start_s=1.0` trả `2.0`.
       - (b) `start_s=1000` trả `1002.00000000001`; `start_s=1000.0` trả `1001.0` (lệch **1.0 giây**).
       - (c) `start_s=1000` trả `1003.00000000001`; `start_s=1000.0` trả `1002.0` (lệch **1.0 giây**).
     - Tác động: Phá vỡ tính tất định toán học theo giá trị đầu vào; chỉ khác kiểu `int`/`float` cho cùng mốc giây mà kết quả đổi từ `TraceExhausted` sang thành công hoặc lệch nguyên 1 giây qua đoạn mất mạng.
  2. **[HIGH · Lỗi code] Phá vỡ tính tương đương khi chia lượt tải (split-download equivalence) lệch 1.0 giây hoặc khác ngoại lệ trên 19/50 tốc độ thập phân phổ biến (`0.3, 0.6, 0.7, 1.2, 1.4, 1.7, 1.9, 2.3, ...` Mbps)**
     - Vị trí: `ml/environments/trace_clock.py`, dòng 84, 91, 95, 99–104 (tương tác giữa `Fraction(rate)` theo giá trị nhị phân IEEE-754 nhỏ hơn giá trị thập phân, `_round_down`, và `tolerance` phụ thuộc `math.ulp(start_s)` bằng `5e-324` tại `0.0` nhưng `1.11e-16` tại `0.5`).
     - Đầu vào tái hiện:
       - (a) `rates = [0.3, 0.0, 1.0]`, `start_s = 0.0`, `total = 37_500` chia thành `18_750 + 18_750`.
       - (b) `rates = [0.3]`, `start_s = 0.0`, `total = 37_500` chia thành `18_750 + 18_750`.
     - Mong đợi: Lượt tải gộp và chuỗi 2 lượt tải chia nhỏ phải nhất quán (cùng trả về trong `1e-9` s, hoặc cùng ném `TraceExhausted`).
     - Thực tế:
       - (a) Tải gộp trả `2.0`; tải chia đôi cho `t_mid = 0.5`, `t_split = 1.0` — lệch **1.0 giây** (`10^9` lần ngưỡng `1e-9` s).
       - (b) Tải gộp ném `TraceExhausted`; tải chia đôi trả `1.0` thành công.
     - Tác động: Vi phạm trực tiếp tính chất bảo toàn thời gian liên tục/tương đương chia lượt của hợp đồng S01 trên các tốc độ thập phân thực tế như `0.3` hoặc `1.2` Mbps.
  3. **[HIGH · Lỗi code] Tự tạo dung lượng ảo vượt qua đoạn mất mạng khi `start_s` thực sự lớn hơn mốc nguyên**
     - Vị trí: `ml/environments/trace_clock.py`, dòng 99–104 (`if remaining - capacity <= tolerance: return _round_down(segment_end)`).
     - Đầu vào tái hiện: `rates = [1.0, 1.0, 0.0, 1.0]`, `start_s = math.nextafter(1.0, math.inf)` (`1.0000000000000002 > 1.0`), `size_bytes = 125_000`.
     - Mong đợi: Thời lượng còn lại trong `[start_s, 2.0)` nhỏ hơn đúng `1.0` s nên dung lượng `< 125_000` byte; phần thiếu bắt buộc vượt qua đoạn mất mạng `[2, 3)` và hoàn thành ở `~3.0` s (`3.0 + 2**-52`).
     - Thực tế: Trả về `2.0` (lệch **1.0 giây** vì `tolerance` hấp thụ hết phần thiếu `125_000 * 2**-52` byte).
     - Tác động: Vi phạm đặc tả vật lý khi có đoạn mất mạng đứng ngay sau mốc biên; tạo dung lượng không tồn tại trong trace.
  4. **[MEDIUM · Lỗi code] Ném `OverflowError` thay vì `TraceExhausted` khi `size_bytes` là `int` hợp lệ rất lớn**
     - Vị trí: `ml/environments/trace_clock.py`, dòng 110 (`f"... {float(remaining)!r} bytes remaining"`).
     - Đầu vào tái hiện: `finish_time_s([1.0], 0.0, 10**400)`.
     - Mong đợi: `size_bytes = 10**400` là `int` không âm hợp lệ theo hợp đồng, trace không đủ dung lượng nên phải ném `TraceExhausted`.
     - Thực tế: Ném `OverflowError: integer division result too large for a float` khi ép `float(remaining)` trong thông báo lỗi.
     - Tác động: Ném sai kiểu ngoại lệ so với hợp đồng (`TraceExhausted`).
  - Rủi ro còn lại / điểm cần làm rõ hợp đồng:
    - `scripts/check_s01.py:16` dùng `Fraction(str(x)) * 125000` (coi `0.3` Mbps là đúng `37_500` B/s), còn `ml/environments/trace_clock.py:91` dùng `Fraction(rate) * 125000` (giá trị nhị phân IEEE-754 `< 37_500` B/s). Cả hai cách hiểu đều **vượt qua toàn bộ 43 test** nếu bỏ cơ chế `tolerance` theo `start_ulp` (vì `_round_down` đã tự xử lý trường hợp `[0, 0, 3, 0, 1]` của OpenCode) và sửa dòng 110 không dùng `float(remaining)`.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Dừng tại S01, trạng thái `READY_FOR_REVIEW` với đề xuất **trả lại OpenCode để sửa 4 lỗi trên** trước khi đóng S01.
  - Việc cần Codex quyết định:
    1. Xác nhận loại bỏ hoàn toàn cơ chế `tolerance` theo `start_ulp` (dòng 84, 99–104) và sửa lỗi `OverflowError` ở dòng 110.
    2. Chốt rõ quy ước chuyển đổi `float` sang `Fraction` tại biên chính xác (`Fraction(rate)` nhị phân IEEE-754 hay `Fraction(str(rate))` thập phân giống `scripts/check_s01.py`) để OpenCode chỉnh sửa nhất quán.
  - Bước tiếp sau khi OpenCode sửa: Antigravity chạy lại `python -B -m unittest -v tests.test_trace_clock` và review lại bản sửa.

### S01 · S01-AG · lượt 2 · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T08:59:48+07:00 / 2026-12-20T09:04:12+07:00
- Mục tiêu và phạm vi:
  - Giai đoạn 1: Khắc phục CX4 từ [CODEX.md](CODEX.md) (S01-CX lượt 1): giữ toàn bộ 43 kiểm tra hiện có, đồng bộ oracle theo quy ước thập phân (`Fraction(int)` giữ nguyên `int`, `Fraction(str(float))` cho `float`), bổ sung mốc đáp án tuyệt đối độc lập thay vì chỉ so sánh hai kết quả bằng nhau, bổ sung 50 trường hợp biên `k = 1..50`, các trường hợp riêng của Codex và phản ví dụ bổ sung.
  - Giai đoạn 2: Đối chiếu SHA-256 và review bản triển khai S01 lượt 2 của OpenCode (`ml/environments/trace_clock.py`), chạy lại toàn bộ `unittest`, fixture và `check_scope`.
  - Phạm vi ghi: chỉ `tests/test_trace_clock.py` và `docs/reports/ANTIGRAVITY.md`. Không sửa code sản phẩm, không sửa fixture/hợp đồng, không commit/push.
- File đã tạo hoặc sửa:
  - `tests/test_trace_clock.py` (cập nhật — nâng cấp từ 43 lên 51 phương thức unittest; SHA-256: `3d5ce52286fe50b2d3c6832e49d85269559c49576dc0577dd6a840a6752cf0c6`)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - **Khắc phục CX4 trong `tests/test_trace_clock.py`**:
    - Đồng bộ `_exact_finish_time_s` qua `_to_exact_fraction`: `int` giữ nguyên bằng `Fraction(value)`, `float` đọc theo thập phân bằng `Fraction(str(value))` khớp quyết định của Codex và `scripts/check_s01.py`.
    - Nâng cấp `test_int_and_float_start_s_produce_consistent_results`, `test_split_download_equivalence_decimal_rate_before_outage`, `test_split_download_equivalence_two_parts` và `test_split_download_equivalence_many_chunks_and_micro_splits`: mọi ca đều đối chiếu từng đầu ra (`t_single`, `t_mid`, `t_split`, `int`/`float`) với **mốc thời gian tuyệt đối** tính độc lập và đúng loại ngoại lệ (`TraceExhausted`), không còn khả năng cả hai nhánh cùng sai mà test vẫn xanh.
    - Bổ sung 8 phương thức test mới (tổng **51** phương thức):
      - `test_codex_50_decimal_boundary_cases`: đủ 50 mốc `k = 1..50` (`rate = k/10`, `exact_bytes = 12_500 * k`) trên `[rate, 0, 0, 0, 4]` (gộp `1.0` s cho cả `0` và `0.0`, chia đôi `1.0` s, biên `-1` byte, biên `+1` byte `4.000002` s) và exact trace end `[rate]` (`1.0` s gộp/chia đôi, `+1` byte ném `TraceExhausted`).
      - `test_decimal_1_2_mbps_before_three_second_outage`: `[1.2, 0, 0, 0, 4]`, `150_000` byte (gộp, chia `75_000 + 75_000`, chia `1 + 149_999`, biên `±1` byte, exact end `[1.2]`).
      - `test_decimal_0_3_mbps_split_1_plus_37499_before_outage`: `[0.3, 0, 4]`, chia `1 + 37_499` byte → `1.0` s (bắt lỗi kiểm tra hướng làm tròn bằng `Fraction` nhị phân thay vì thập phân), `37_499 + 1` → `1.0` s, `1 + 37_498`, `1 + 37_500` → `2.000002` s, exact end `[0.3]`.
      - `test_decimal_start_0_1_on_1_0_0_3_trace`: `[1, 0, 0, 3]`, `start_s = 0.1`, `112_500` byte → `1.0` s, biên `±1` byte (`112_499` / `112_501` → `3 + 1/375_000`), chia `1 + 112_499`, `50_000 + 62_500`, `112_499 + 1`, và exact end `[1]`.
      - `test_rounding_direction_consistency_across_splits_and_scales`: phản ví dụ mở rộng cho hướng làm tròn thập phân trên `[0.7, 0, 4]`, `[1.4, 0, 0, 4]`, `[0, 0, 3, 0, 1]` (`125_000 + 250_000`), `[0, 0, 0.3, 0, 4]` (dịch sang `[2, 3)` nơi ULP lớn hơn), chia 3 phần và chia 7 phần trên `[3.0, 0.0, 0.0, 2.0]` kèm biên `+1` byte.
      - `test_exact_large_int_rates_do_not_lose_precision_via_float_or_str`: phản ví dụ `rate = (1 << 54) + 1` (> `2**53`, mất 125_000 byte và lệch 2.0 s nếu bị ép qua `float`) và `rate = 10**5000` (vượt giới hạn 4300 chữ số của `str(int)` trong Python 3.11); kết hợp kiểm tra `size_bytes = 10**400` và `10**5000` ném `TraceExhausted`.
      - `test_nextafter_and_subnormal_start_times`: `nextafter(1.0, +inf)` vượt cuối trace → `ValueError` kể cả 0 byte; `nextafter(1.0, -inf)` tải 1 byte vượt mất mạng → `2.000008` s hoặc `TraceExhausted` trên `[1.0]`; `nextafter(0.0, +inf) = 5e-324` tải `125_000` byte vượt mất mạng → `2.0` s hoặc `TraceExhausted` trên `[1.0]`.
      - `test_scientific_notation_and_decimal_start_boundaries`: tốc độ ký hiệu khoa học `1e-5` từ `start_s = 0.2` (1 B → `1.0` s, 2 B → `2.000008` s) và `start_s = 0.2`, `0.3` trên `[1, 0, 0, 2]` kèm biên `+1` byte.
  - **Review bản triển khai S01-OC lượt 2 (`ml/environments/trace_clock.py`)**:
    - Đối chiếu SHA-256: `5662883a7f788ae3b8baa25441e85099b3febc74df69284f42b8105d3c4259e9` — **khớp chính xác** với báo cáo `S01 · S01-OC · lượt 2` trong `docs/reports/OPENCODE.md`.
    - Kiểm tra logic số học toàn bộ 122 dòng:
      - CX1 đã sửa: `_to_fraction` giữ `int` chính xác (`Fraction(value)`), đọc `float` theo thập phân (`Fraction(str(value))`), không làm tròn cố định.
      - CX2 đã sửa: đã loại bỏ hoàn toàn `start_ulp` và nhánh dung sai; mọi so sánh dung lượng dùng `Fraction` chính xác, không tạo dung lượng ảo khi `start_s` lớn hơn mốc biên (`nextafter`, `5e-324`).
      - CX3 đã sửa: `TraceExhausted` chỉ ghi `sample_count`, không ép `remaining` sang `float` và không định dạng số nguyên lớn; đã xác minh với `10**400` và `10**5000` (độ dài thông báo 54 ký tự).
      - `_to_float_at_or_below`: dùng `while Fraction(str(rounded)) > value: rounded = math.nextafter(rounded, -math.inf)` đồng bộ với quy ước thập phân khi đọc lại; đã stress-test tính đơn điệu (`result >= start_s`), độ lệch (`<= 2 ulp` << `1e-9` s), chuỗi 1000 lượt x 1 byte + 36_500 byte trên `[0.3, 0, 4]` (sai số `1.11e-15` s, `+1` byte vẫn nhảy sang `2.000002` s), và tốc độ cực trị (`sys.float_info.max`, `sys.float_info.min`, `5e-324`).
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `main`, chưa có commit.
  - `ast.parse` + SHA-256 trên `tests/test_trace_clock.py` (`3d5ce522…cf0c6`) và `ml/environments/trace_clock.py` (`5662883a…259e9`): hợp lệ, khớp báo cáo OpenCode.
  - `python -B -m unittest -v tests.test_trace_clock`: **`Ran 51 tests in 0.094s — OK`** (51/51 đạt).
  - `python -B scripts/check_s01.py`: `Fixture arithmetic verified: 6 cases`, **`PASS` 6/6**.
  - `python -B scripts/check_scope.py`: chỉ thấy các file trong phạm vi S01 (`docs/reports/ANTIGRAVITY.md`, `docs/reports/CODEX.md`, `docs/reports/OPENCODE.md`, `ml/environments/trace_clock.py`, `tests/test_trace_clock.py`); `No changes outside S01 scope among compared files.`
  - Stress-test bổ sung qua `python -B -c` (không tạo file phụ): cực trị float (`float_info.max`, `float_info.min`, `5e-324`), đơn điệu `result >= start_s`, bất biến `_to_float_at_or_below`, trace 10.000 mẫu (~44 ms), chuỗi 1000 x 1 byte trên `[0.3, 0, 4]`, chuỗi 10 đoạn qua nhiều tốc độ thập phân `[0.1, 0.2, 0.3, 0.6, 0.7, 0.0, 1.2]` — tất cả đạt.
  - Phần chưa chạy: không có.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - **Không phát hiện lỗi chặn nghiệm thu nào còn tồn tại** trên `ml/environments/trace_clock.py` bản `5662883a…259e9`. Toàn bộ CX1, CX2, CX3 (code) và CX4 (test) đã được xử lý và kiểm chứng độc lập.
  - Ghi nhận nhẹ (không chặn, đúng hợp đồng):
    1. Dòng 100 (`rates = [_to_fraction(rate) for rate in raw_rates]`) chuyển toàn bộ trace sang `Fraction` ngay cả khi lượt tải kết thúc ở giây đầu; chi phí vẫn nhỏ ở quy mô S01 (~44 ms cho 10.000 mẫu), chỉ cần lưu ý tối ưu lười (lazy) nếu sau này gọi dày đặc trong vòng lặp huấn luyện RL.
    2. `finish_time_s([1.0], -0.0, 0)` trả về `-0.0` (bằng `0.0` theo chuẩn IEEE-754, sai số tuyệt đối `0.0`).
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Dừng tại S01, trạng thái `READY_FOR_REVIEW`.
  - Kiến nghị Codex chạy đối chiếu cuối (`python -B scripts/check_s01.py`, `python -B -m unittest -v tests.test_trace_clock`, `python -B scripts/check_scope.py`), xác minh hash `ml/environments/trace_clock.py` (`5662883a…259e9`) và `tests/test_trace_clock.py` (`3d5ce522…cf0c6`), rồi quyết định nghiệm thu `ACCEPTED` để đóng S01.

### S01 · S01-AG · lượt 3 · WAITING_IMPL
- Giờ bắt đầu / kết thúc: 2026-12-20T09:14:16+07:00 / 2026-12-20T09:17:30+07:00
- Mục tiêu và phạm vi:
  - Giai đoạn 1: Giữ nguyên toàn bộ 51 test hiện có trong `tests/test_trace_clock.py`; thiết kế bộ kiểm thử độc lập bằng `Fraction` chính xác cho `finish_time_exact_s` theo bổ sung kỹ thuật CX5 lượt 3 trong [CODEX.md](CODEX.md) (6 ca bảng Codex, so sánh `Fraction == Fraction` không ép sang `float`, lượt 0 byte trung gian, chia nhiều đoạn, kiểm tra đầu vào `Fraction`, phân biệt `0.8` và `0.1 + 0.7`, và phản ví dụ mới).
  - Giai đoạn 2: Đối chiếu SHA-256 với báo cáo OpenCode lượt 3, kiểm tra dùng chung lõi và không ép `float` trung gian, chạy toàn bộ `unittest`, fixture và `check_scope`. Nếu OpenCode chưa bàn giao xong lượt 3 thì ghi `WAITING_IMPL`.
  - Phạm vi ghi: chỉ `tests/test_trace_clock.py` và `docs/reports/ANTIGRAVITY.md`. Không sửa code sản phẩm, không giảm tiêu chuẩn test, không commit/push.
- File đã tạo hoặc sửa:
  - `tests/test_trace_clock.py` (cập nhật — giữ nguyên 51 test trong `TestTraceClockContract`, bổ sung 10 test trong `TestTraceClockExactContract` = **61** phương thức unittest; SHA-256: `aff20d81f04b43d674f9d8aec7ff6706fcaf33c4828334ba31e22f801c7881aa`)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - **Bộ kiểm thử CX5 trong `tests/test_trace_clock.py`** (tất cả dùng `assertIsInstance(actual, Fraction)` + `assertEqual(actual, expected)`, tuyệt đối không đổi sang `float` hay dùng `assertAlmostEqual`):
    - 6 trường hợp bắt buộc từ bảng CX5 trong `CODEX.md`, gồm cả kiểm tra mốc trung gian chính xác, kết quả gộp/chia và ngoại lệ `TraceExhausted`:
      1. `[0.1 + 0.7, 4, 0, 0, 4]`, `start_s = 0`, `100_000 + 500_000` B → `t1 = 1 + 1/40_000_000_000_000_000` (dù `float(t1) == 1.0`), `t2 = t_single = 4 + 1/40_000_000_000_000_000`.
      2. `[0.1 + 0.7, 4]`, `start_s = 0`, `100_000 + 500_000` B → `t1` chính xác rồi lượt sau và tải gộp đều ném `TraceExhausted`.
      3. `[1, 0, 0, 3]`, `start_s = 0.1 + 0.2`, `50_000 + 37_500` B → `t1 = 7/10 + 4/10**17`, `t2 = t_single = 3 + 1/75_000_000_000_000_000`.
      4. `[1]`, `start_s = 0.1 + 0.2`, `50_000 + 37_500` B → `t1` chính xác rồi lượt sau và tải gộp đều ném `TraceExhausted`.
      5. `[1/3, 2, 2/3, 0, 0, 4]`, `start_s = 0`, `100_000 + 275_000` B → `t1 = 1 + 4666666666666667/20_000_000_000_000_000`, `t2 = t_single = 5 + 1/40_000_000_000_000_000`.
      6. `[0.8, 4, 0, 0, 4]`, `start_s = 0`, `100_000 + 500_000` B → `t1 = Fraction(1)`, `t2 = t_single = Fraction(2)`, đối chiếu trực tiếp sự khác biệt `> 2` s so với `[0.1 + 0.7, 4, 0, 0, 4]`, kèm biên cuối trace `[0.8, 4]` (`600_000` → `Fraction(2)`, `600_001` → `TraceExhausted`).
    - Chèn lượt 0 byte (`test_exact_zero_byte_intermediate_preserves_fraction`): tại `0`, `0.1`, `Fraction(1, 3)`, `1 + 1/4e16`, giữa mất mạng, cuối trace và xen kẽ giữa các lượt tải CX5 — giữ nguyên `Fraction` chính xác.
    - Chia nhiều đoạn (`test_exact_multiple_sequential_and_multi_chunk_splits`): chuỗi 7 đoạn xen 0 byte trên `[0.1 + 0.7, 0.1 + 0.7, 4, 0, 0, 4]` (`700_000` B → `5 + 1/20_000_000_000_000_000`) và chuỗi 7 đoạn từ `Fraction(1, 3)` trên `[3, 3, 0, 0, 3]` (`625_000` B → `Fraction(2)`, `625_001` B → `4 + 1/375_000`).
    - Phản ví dụ mới độc lập (`test_exact_sub_ulp_fraction_start_counterexample`): `Fraction(1, 3)` so với `Fraction(1, 3) + Fraction(1, 10**30)` (có cùng biểu diễn float64) trên `[3, 3, 0, 0, 3]` và `[3, 3]` (`625_000` B → lệch hơn 2 giây hoặc `TraceExhausted` nếu bất kỳ bước nào ép qua `float`), cùng `Fraction(2) - Fraction(1, 10**400)` dưới cuối trace.
    - Kiểm tra đầu vào (`test_exact_validation_and_float_api_still_rejects_fraction`): `Fraction` ngoài `[0, len]` gồm cả `-Fraction(1, 10**400)` và `Fraction(2) + Fraction(1, 10**400)` (tránh bẫy `float()` thành `-0.0`/`2.0`), `Fraction` bị từ chối trong `rates_mbps` và `size_bytes`, kiểm tra đủ trace trước kể cả 0 byte, `finish_time_s` vẫn từ chối `Fraction` ở `start_s`, bất biến đầu vào và `size_bytes = 10**5000` ném `TraceExhausted`.
  - **Review sơ bộ bản `ml/environments/trace_clock.py` đang có trong working tree** (SHA-256 tại thời điểm kiểm tra 09:17:30: `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`; lưu ý trong lúc kiểm tra hash code từng đổi từ `7248339a…` sang `b7877ae3…`, còn `docs/reports/OPENCODE.md` mới dừng ở lượt 2, chưa có mục `S01-OC · lượt 3`):
    - Dùng chung lõi: cả `finish_time_exact_s` và `finish_time_s` dùng chung `_validate_inputs` và `_compute_finish_time` (trả `Fraction`); `finish_time_s` chỉ bọc kết quả cuối bằng `_to_float_at_or_below`.
    - Không ép `float` trung gian: `_to_fraction`, `_validate_inputs`, `_compute_finish_time` và `finish_time_exact_s` giữ hoàn toàn `Fraction` và `int` chính xác (`0 <= start_s <= len(raw_rates)` so sánh phân số chính xác, `index = int(current)` chia nguyên chính xác, không gọi `float()` hay `math.isfinite()` lên `Fraction`/`int`).
    - Docstring của module và cả hai hàm đã nêu rõ dùng `finish_time_exact_s` để nối chuỗi segment và `finish_time_s` cho đầu ra tương thích.
    - Xác minh thêm qua `python -B -c`: `Fraction(1, 10**5000)` hoạt động chính xác; `finish_time_s` với `size_bytes = 0` giữ đúng giá trị round-trip cho các float khó (`5e-324`, `0.1`, `1/3`, `nextafter(1.0, -inf)`) và chuẩn hóa `-0.0` thành `0.0`.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `main`, chưa có commit.
  - `ast.parse` trên `tests/test_trace_clock.py`: hợp lệ.
  - SHA-256 `tests/test_trace_clock.py`: `aff20d81f04b43d674f9d8aec7ff6706fcaf33c4828334ba31e22f801c7881aa`.
  - SHA-256 `ml/environments/trace_clock.py` (đã đọc và chạy test): `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af` (chưa thể đối chiếu chéo vì `docs/reports/OPENCODE.md` chưa có mục lượt 3).
  - `python -B -m unittest -v tests.test_trace_clock`: **`Ran 61 tests in 0.199s — OK`** (51/51 test cũ + 10/10 test mới CX5 đều đạt trên bản `b7877ae3…`).
  - `python -B scripts/check_s01.py`: `Fixture arithmetic verified: 6 cases`, **`PASS` 6/6**.
  - `python -B scripts/check_scope.py`: chỉ có 5 file trong phạm vi S01 (`No changes outside S01 scope among compared files.`).
  - Phần chưa xong và lý do: chưa đối chiếu được SHA-256 với báo cáo bàn giao `S01 · S01-OC · lượt 3` do `docs/reports/OPENCODE.md` chưa được OpenCode cập nhật lượt 3 tại thời điểm kết thúc 09:17:30+07:00.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Trên bản `ml/environments/trace_clock.py` hash `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`: **không phát hiện lỗi logic hay vi phạm hợp đồng nào**.
  - Rủi ro đồng bộ bàn giao: OpenCode đang chạy song song (hash file code đã thay đổi trong phiên từ `7248339a…` sang `b7877ae3…`) và chưa ghi xong mục lượt 3 vào `docs/reports/OPENCODE.md`, nên theo yêu cầu của Codex chưa thể chốt `READY_FOR_REVIEW` cuối cùng khi chưa khớp hash trên báo cáo lượt 3 của OpenCode.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Dừng tại S01 với trạng thái `WAITING_IMPL` (đã bàn giao đủ bộ 61 test và kết quả review trên hash `b7877ae3…`).
  - Bước tiếp: sau khi OpenCode ghi xong mục `S01 · S01-OC · lượt 3` vào `docs/reports/OPENCODE.md`:
    - Nếu SHA-256 OpenCode báo cáo là `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`, Codex có thể đối chiếu trực tiếp với kết quả review 61/61 test ở trên (hoặc yêu cầu Antigravity chốt xác nhận hash).
    - Nếu OpenCode tiếp tục sửa sang hash khác, chạy lại `python -B -m unittest -v tests.test_trace_clock`, `python -B scripts/check_s01.py`, `python -B scripts/check_scope.py` và đối chiếu lại code trước khi đóng S01.

### S01 · S01-AG · lượt 4 (FINAL SIGN-OFF) · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T09:25:52+07:00 / 2026-12-20T09:26:01+07:00
- Mục tiêu và phạm vi: Xác nhận bàn giao cuối (`FINAL SIGN-OFF`) cho S01 sau khi OpenCode hoàn tất báo cáo lượt 3 và Codex hoàn tất kiểm tra kỹ thuật lượt 3. Đối chiếu SHA-256 code và test hiện tại với báo cáo OpenCode lượt 3, Codex lượt 3 và Antigravity lượt 3; chạy lại `check_s01.py`, `unittest`, `check_scope.py`. Chỉ sửa `docs/reports/ANTIGRAVITY.md`; không sửa code, không sửa test, không commit/push, không mở S02.
- File đã tạo hoặc sửa:
  - `docs/reports/ANTIGRAVITY.md` (nối mục xác nhận này)
- Đã xong và bằng chứng:
  - **Đối chiếu SHA-256 khớp tuyệt đối** giữa cây làm việc hiện tại (`feature/s01-trace-clock`), báo cáo OpenCode lượt 3 (`S01 · S01-OC · lượt 3`), báo cáo Codex lượt 3 (`S01 · S01-CX · lượt 3`) và bản đã được Antigravity review ở lượt 3:
    - `ml/environments/trace_clock.py`: `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`
    - `tests/test_trace_clock.py`: `aff20d81f04b43d674f9d8aec7ff6706fcaf33c4828334ba31e22f801c7881aa`
  - Vì SHA-256 không thay đổi so với phiên bản đã đọc và review toàn bộ 195 dòng ở lượt 3 (hai API dùng chung lõi `_validate_inputs` và `_compute_finish_time`, không ép `float` trung gian, toàn bộ CX1–CX5 đã xử lý), xác nhận kết quả review hợp lệ trên bản nộp cuối.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `feature/s01-trace-clock...origin/feature/s01-trace-clock`, trước khi ghi file chỉ có `M docs/reports/CODEX.md`; không có thay đổi ngoài phạm vi.
  - `python -B scripts/check_s01.py`: `Fixture arithmetic verified: 6 cases`, **`PASS` 6/6** (`fractional_chain`, `zero_rate_and_exact_end`, `one_byte_short`, `zero_at_end`, `invalid_even_if_empty_download`, `outage`).
  - `python -B -m unittest -v tests.test_trace_clock`: **`Ran 61 tests in 0.064s — OK`** (51/51 test `TestTraceClockContract` + 10/10 test `TestTraceClockExactContract`).
  - `python -B scripts/check_scope.py`: chỉ báo `IN SCOPE` cho 5 file S01; `No changes outside S01 scope among compared files.`
  - Phần chưa chạy: không có.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Không có lỗi chặn nào còn tồn tại trên bản `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`.
  - Lưu ý sử dụng cho các phiên sau (đã chốt trong Codex lượt 3): simulator nối chuỗi segment phải dùng `finish_time_exact_s` và truyền trực tiếp `Fraction`; `finish_time_s` chỉ dành cho đầu ra tương thích dạng `float`.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Chuyển trạng thái sang `READY_FOR_REVIEW` (`FINAL SIGN-OFF` hoàn tất). Dừng tại S01 và bàn giao để Codex nghiệm thu `ACCEPTED` và đóng S01.

### S02 · S02-AG · lượt 1 · WAITING_IMPL
- Giờ bắt đầu / kết thúc: 2026-12-20T09:35:45+07:00 / 2026-12-20T09:38:55+07:00
- Mục tiêu và phạm vi:
  - Giai đoạn 1: Thiết kế bộ kiểm thử độc lập `tests/test_playback.py` hoàn toàn từ đặc tả [S02](../sessions/S02.md) trước khi đọc `ml/environments/playback.py` và không đọc fixture Codex; đối chiếu chính xác bằng `fractions.Fraction` cho đủ 17 hạng mục bắt buộc và 7 nhóm phản ví dụ trọng tâm.
  - Giai đoạn 2: Review logic, bất biến, việc sử dụng `finish_time_exact_s`, kiểm tra không ép `float` trung gian, đối chiếu SHA-256 với báo cáo OpenCode và chạy toàn bộ bộ lệnh nghiệm thu S01 + S02. Ghi `WAITING_IMPL` nếu chưa có báo cáo bàn giao cuối S02 từ OpenCode.
  - Phạm vi ghi: chỉ `tests/test_playback.py` và `docs/reports/ANTIGRAVITY.md` trên nhánh `feature/s02-playback-buffer`. Không sửa code sản phẩm, không sửa S01/fixture/hợp đồng, không đổi nhánh, không commit/push.
- File đã tạo hoặc sửa:
  - `tests/test_playback.py` (tạo mới — **22 phương thức** unittest độc lập; SHA-256: `fb37a56ab416e2b40e766a5f7e14b54b8b7515bf9785f22bc15cad9ee687e657`)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - **Giai đoạn 1 — Bộ kiểm thử độc lập `tests/test_playback.py`** (so sánh `Fraction` chính xác qua `assertExactFraction` và kiểm tra đủ mọi bất biến từng bước + toàn phiên qua `assertPlaybackInvariants`):
    - Dataclass `frozen=True`, thứ tự trường cố định của `PlaybackStep`/`PlaybackResult`, chữ ký keyword-only (`start_s=0`, `capacity_s=30`) và kiểu dữ liệu trả về (`Fraction`, `tuple`, `int` không phải `bool`).
    - Tách startup delay khỏi rebuffer và `stall_count` (mất mạng 3 s đầu chỉ tính `startup_s = 4`, `rebuffer_s = 0`, `stall_count = 0`; kết hợp startup + nhiều lần đứng hình thật).
    - Cạn buffer đúng lúc segment về (`d == b` → `stall_s = 0`, `stall_count = 0`, cả trước và sau chủ động chờ; thêm `+1` byte → `stall_s = 1/125_000`, `stall_count = 1`).
    - Chủ động chờ & không cộng trùng `wait_s` vào `end_s` (`end_s - start_s == startup_s + sum(D) + rebuffer_s`), bảo vệ tràn buffer khi `D == C` (không làm rơi video).
    - Đồng hồ mạng tiến trong lúc chờ ở cả hai chiều: chờ bỏ qua đoạn mất mạng `[1, 4)` và chờ đẩy mốc yêu cầu rơi vào đoạn mất mạng `[3, 5)`.
    - Thời lượng segment biến đổi (`int`, `float` thập phân `1.5`/`0.3`, `Fraction(7, 3)`) với `start_s = 0.2`, `capacity_s = 4.5`.
    - Segment 0 byte ở đầu (trong mất mạng), ở giữa, tại đúng cuối trace (kể cả sau khi chờ đủ `D == C`), và phát nốt buffer dài vượt cuối trace (trace 1 s tải segment 10 s → `end_s = 11`).
    - 3 phản ví dụ bảo toàn `Fraction` cực sát biên dưới 1 ulp: (a) CX5 `[0.8, 4, 0, 0, 4]` so với `[0.1 + 0.7, 4, 0, 0, 4]` làm đổi `stall_count` từ 0 sang 1 và `rebuffer_s` từ 0 sang 2 s; (b) `duration_0 = 1 - 1/10**30` làm đổi `stall_count` từ 0 sang 1 với `stall_s = 1/10**30`; (c) `capacity_s = 4 - 1/10**30` kích hoạt chờ `1/10**30` s đẩy lượt 2 qua mất mạng `[2, 4)` gây stall `1 + 1/10**30` s.
    - Hết trace (`TraceExhausted`): ở segment đầu, segment sau, ca CX5 `[0.1 + 0.7, 4]`, chờ vượt cuối trace với cả `size > 0` và `size == 0` (kể cả vượt `1/10**30` s — phải là `TraceExhausted`, không được ném `ValueError`), tải dương đúng cuối trace, và `size_bytes = 10**5000`.
    - Validation toàn bộ đầu vào trước khi tải (`ValueError` cho mọi container/kiểu/biên sai ở `rates_mbps`, `start_s`, `capacity_s`, `segments`, kể cả segment cuối lỗi khi segment đầu sẽ gây `TraceExhausted`), bất biến đầu vào (list lồng list không bị sửa ở cả nhánh thành công lẫn lỗi) và tính tất định qua 20 lần gọi xen kẽ.
  - **Giai đoạn 2 — Review sơ bộ `ml/environments/playback.py` đang có trong working tree** (SHA-256: `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf`; chưa thể đối chiếu chéo hash vì `docs/reports/OPENCODE.md` mới dừng ở S01 lượt 3, chưa có báo cáo bàn giao S02):
    - Đọc toàn bộ 202 dòng `ml/environments/playback.py`:
      - Hai dataclass `@dataclass(frozen=True)` đúng tên và thứ tự trường; tất cả trường `_s` là `Fraction`, `steps` là `tuple`, `stall_count` là `int`.
      - Sử dụng đúng `finish_time_exact_s` của S01 (dòng 15, 138, 163), tuyệt đối không dùng `finish_time_s` và không có bất kỳ phép ép `float` trung gian hay epsilon nào.
      - Kiểm tra toàn bộ đầu vào (`rates_mbps`, `start_s`, `capacity_s`, toàn bộ `segments`) trước khi vào vòng lặp tải; phân biệt đúng `start_s` ban đầu ngoài biên (`ValueError`) với `request_s > trace_end_s` sau khi chờ (`TraceExhausted`, dòng 159–162).
      - Chuyển trạng thái `w = max(0, B + D - C)`, `b = B - w`, `req = t + w`, `d = f - req`, tách `startup_s` ở bước 0 khỏi `stall_s = max(0, d - b)` ở bước sau, cập nhật `B = max(0, b - d) + D`, và `end_s = time_s + buffer_s` thỏa mọi bất biến S02.
      - Stress-test bổ sung qua `python -B -c`: `capacity_s = duration_s = 10**5000` chạy chính xác không tràn `str`/`float`; 100 segment trên trace 1000 s mất ~47.3 ms và bảo toàn thời gian chính xác.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `feature/s02-playback-buffer...origin/feature/s02-playback-buffer`.
  - `ast.parse` trên `tests/test_playback.py`: hợp lệ.
  - SHA-256 `tests/test_playback.py`: `fb37a56ab416e2b40e766a5f7e14b54b8b7515bf9785f22bc15cad9ee687e657`.
  - SHA-256 `ml/environments/playback.py` (bản đang có trong working tree): `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf`.
  - `python -B scripts/check_s01.py`: **`PASS` 6/6** fixture S01.
  - `python -B -m unittest -v tests.test_trace_clock`: **`Ran 61 tests in 0.068s — OK`**.
  - `python -B scripts/check_s02.py`: `Verified 12 S02 fixture timelines`, **`PASS` 12/12** fixture S02.
  - `python -B -m unittest -v tests.test_playback`: **`Ran 22 tests in 0.015s — OK`** (22/22 test độc lập đạt).
  - `python -B -m unittest discover -s tests`: **`Ran 83 tests in 0.075s — OK`** (61 S01 + 22 S02).
  - `python -B scripts/check_s02_scope.py`: `S02 scope OK` (chỉ có `docs/reports/ANTIGRAVITY.md`, `ml/environments/playback.py`, `tests/test_playback.py`).
  - `git diff --check`: thoát 0, không có lỗi khoảng trắng/xung đột.
  - Phần chưa xong và lý do: chưa thể đối chiếu SHA-256 `ml/environments/playback.py` với báo cáo bàn giao cuối của OpenCode vì `docs/reports/OPENCODE.md` chưa có mục `S02 · S02-OC · lượt 1` tại thời điểm 09:38:55+07:00.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Trên bản `ml/environments/playback.py` hash `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf`: **không phát hiện lỗi logic, sai đơn vị hay vi phạm bất biến nào**.
  - Ghi nhận nhẹ (không chặn, đúng hợp đồng): vòng lặp gọi `finish_time_exact_s(rates, ...)` lặp lại bước validate toàn bộ `rates` ở mỗi segment (`O(M * N)` nhẹ, thực đo 47 ms cho 100 segment / 1000 s trace).
  - Rủi ro đồng bộ bàn giao: OpenCode chưa ghi mục báo cáo cuối S02 vào `docs/reports/OPENCODE.md`, nên trạng thái ghi `WAITING_IMPL` theo đúng quy tắc để tránh chốt trước khi đối chiếu hash bản cuối.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Dừng tại S02 với trạng thái `WAITING_IMPL` (đã bàn giao đủ bộ 22 test độc lập và kết quả review sơ bộ trên hash `23559e45…8d3a4bf`).
  - Bước tiếp: sau khi OpenCode hoàn tất mục `S02 · S02-OC · lượt 1` trong `docs/reports/OPENCODE.md`, đối chiếu SHA-256: nếu khớp `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf` thì xác nhận chốt `READY_FOR_REVIEW`; nếu hash thay đổi thì review phần sửa và chạy lại toàn bộ bộ lệnh S01 + S02 trước khi Codex nghiệm thu.

### S02 · S02-AG · lượt 2 (FINAL SIGN-OFF) · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T09:56:32+07:00 / 2026-12-20T09:56:45+07:00
- Mục tiêu và phạm vi: Xác nhận bàn giao cuối (`FINAL SIGN-OFF`) cho S02 trên nhánh `feature/s02-playback-buffer` sau khi OpenCode hoàn tất mục `S02 · S02-OC · lượt 1` và Codex kết luận kỹ thuật `ACCEPTED` (`S02 · S02-CX · lượt 1`). Đối chiếu SHA-256 code và test hiện tại với báo cáo OpenCode, Codex và bản đã review ở `S02-AG · lượt 1`. Chỉ sửa `docs/reports/ANTIGRAVITY.md`; không sửa code hay test, không commit/push, không mở S03.
- File đã tạo hoặc sửa:
  - `docs/reports/ANTIGRAVITY.md` (nối mục xác nhận này)
- Đã xong và bằng chứng:
  - **Đối chiếu SHA-256 khớp tuyệt đối** lúc `2026-12-20T09:56:32+07:00` giữa cây làm việc hiện tại, báo cáo `S02 · S02-OC · lượt 1`, báo cáo `S02 · S02-CX · lượt 1` và phiên bản đã được Antigravity review toàn bộ 202 dòng ở `S02 · S02-AG · lượt 1`:
    - `ml/environments/playback.py`: `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf`
    - `tests/test_playback.py`: `fb37a56ab416e2b40e766a5f7e14b54b8b7515bf9785f22bc15cad9ee687e657`
  - Vì cả hai hash hoàn toàn không đổi, xác nhận toàn bộ kết quả review logic và kết quả chạy bộ lệnh nghiệm thu ở `S02 · S02-AG · lượt 1` vẫn hợp lệ cho bản nộp cuối:
    - `python -B scripts/check_s01.py`: 6/6 PASS
    - `python -B -m unittest -v tests.test_trace_clock`: 61/61 OK
    - `python -B scripts/check_s02.py`: 12/12 PASS
    - `python -B -m unittest -v tests.test_playback`: 22/22 OK
    - `python -B -m unittest discover -s tests`: 83/83 OK
    - `python -B scripts/check_s02_scope.py` và `git diff --check`: sạch, đúng phạm vi S02.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `feature/s02-playback-buffer...origin/feature/s02-playback-buffer` (`M docs/reports/ANTIGRAVITY.md`, `M docs/reports/CODEX.md`, `M docs/reports/OPENCODE.md`, `?? ml/environments/playback.py`, `?? tests/test_playback.py`).
  - Đối chiếu SHA-256 bằng Python `hashlib.sha256` trên `ml/environments/playback.py` (`23559e45…8d3a4bf`) và `tests/test_playback.py` (`fb37a56a…687e657`): khớp 100%.
  - `python -B scripts/check_s02_scope.py` và `git diff --check`: đạt, không có thay đổi ngoài phạm vi S02 hay lỗi khoảng trắng.
  - Phần chưa chạy: không cần chạy lại bộ test vì hai SHA-256 trùng khớp nguyên vẹn bản đã chạy 83/83 test và 18/18 fixture ở lượt 1 (và được Codex xác minh lại ở `S02-CX · lượt 1`).
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Không có lỗi chặn nào còn tồn tại trên bản `23559e457c94698ceea06008f7b0e66b1ee4510362700816137a699c38d3a4bf`.
  - Ghi nhận nhẹ (không chặn, đã đồng thuận với Codex): chưa tối ưu việc kiểm tra lại trace trong các lượt gọi `finish_time_exact_s` ở S02; để dành đánh giá trước khi huấn luyện nhiều episode.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Chuyển trạng thái sang `READY_FOR_REVIEW` (`FINAL SIGN-OFF` hoàn tất). Dừng tại S02 để Codex chốt đóng phiên và điều phối bước tích hợp Git / phiên kế tiếp.

### S03 · S03-AG · lượt 1 · WAITING_IMPL
- Giờ bắt đầu / kết thúc: 2026-12-20T10:17:03+07:00 / 2026-12-20T10:20:01+07:00
- Mục tiêu và phạm vi:
  - Giai đoạn 1: Thiết kế độc lập `tests/test_qoe.py` và `tests/test_reward.py` hoàn toàn từ đặc tả [S03](../sessions/S03.md) trước khi đọc code triển khai của OpenCode và không đọc fixture/checker; tự tính expected bằng tay, `Decimal` 70 chữ số và `Fraction` chính xác.
  - Giai đoạn 2: Đối chiếu SHA-256 hai module `ml/evaluation/qoe.py` và `ml/training/reward.py` với báo cáo OpenCode, review logic, chạy toàn bộ bộ lệnh S01 + S02 + S03. Ghi `WAITING_IMPL` nếu OpenCode chưa bàn giao báo cáo và hash cuối.
  - Phạm vi ghi: chỉ `tests/test_qoe.py`, `tests/test_reward.py` và nối `docs/reports/ANTIGRAVITY.md` trên nhánh `feature/s03-qoe-reward`. Không sửa code sản phẩm, S01/S02, fixture hay thao tác Git.
- File đã tạo hoặc sửa:
  - `tests/test_qoe.py` (tạo mới — **14 phương thức** unittest; SHA-256: `bb38acafa1486dee36e27946ae26775848b18bb011602371df2d34e3b88c1631`)
  - `tests/test_reward.py` (tạo mới — **7 phương thức** unittest; SHA-256: `672f3812524d04a20082a2dd75ec209da77e4d998bb57fb2b329f1f77eade9dd`)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - **Bộ kiểm thử độc lập `tests/test_qoe.py` (14 test) và `tests/test_reward.py` (7 test)**:
    - Schema & cách ly module: `QoEStep`/`QoEResult` `@dataclass(frozen=True)` đúng thứ tự trường, chữ ký keyword-only (`previous_kbps=None`, `clip_abs=None`), kiểm tra AST xác nhận `ml.evaluation.qoe` không import `ml.training`.
    - Đủ 6 mức bitrate `(300, 750, 1200, 1850, 2850, 4300)`, toàn bộ 36 cặp chuyển mức lên/xuống/giữ nguyên, mốc chuẩn luôn là `300` kể cả khi `300` không xuất hiện, bước đầu không phạt chuyển mức nhưng `score_step` vẫn phạt nếu `stall_s > 0`.
    - Tách startup và wait khỏi rebuffer; kiểm tra `rebuffer_ratio` dạng `Fraction` chính xác trên ví dụ `5/8` (không phải `5/9`) và trên ca có offset `start_s = Fraction(3, 2)` + chờ chủ động + đứng hình + thời lượng biến đổi (`Fraction(7, 19)`, bắt lỗi quên trừ `steps[0].request_s` hoặc trừ nhầm `wait_s`).
    - Stall cực nhỏ `Fraction(1, 10**30)` trên cả 6 mức khi `previous_kbps = 300` (triệt tiêu hai log bằng nhau vẫn giữ đúng `-2.66e-30`) và đầu-cuối qua S02 với `rebuffer_ratio = Fraction(1, 3 * 10**30)`; nhân phạt thập phân chính xác (`Fraction(133, 50) * S_exact`).
    - Tổng `math.fsum` reward thô từng bước từ `score_step` khớp chính xác `evaluate_qoe(...).total_qoe`; clipping hai chiều (`clip_abs = 10`, `2.5`, `1e-30`, `1e300`), mặc định không clip ngầm, và QoE báo cáo hoàn toàn không bị ảnh hưởng hay đột biến bởi clipping.
    - Bất biến dữ liệu đầu vào (list/tuple), tất định qua 20 lần gọi xen kẽ, validation đầu vào sai và tràn `float` (kể cả `10**400`, `sys.float_info.max`, `math.fsum` tràn ở `evaluate_qoe`, và 16 ca `PlaybackResult` giả mạo/không nhất quán) đều ném `ValueError`.
    - Lưu ý chỉnh sửa lỗi phía test trong lượt: lần chạy đầu phát hiện 2 lỗi tự tạo trong `tests/test_qoe.py` (đưa `None` vào danh sách `previous_kbps` sai dù `None` hợp lệ, và kích thước segment 1 để segment 2 xong trước mất mạng); đã sửa đúng đặc tả, giữ nguyên tiêu chuẩn kiểm tra, đạt 21/21.
  - **Review sơ bộ hai module đang có trong working tree** (chưa đối chiếu chéo được hash cuối vì `docs/reports/OPENCODE.md` mới dừng ở S02 lượt 1):
    - `ml/evaluation/qoe.py` (265 dòng; SHA-256: `1f1545710ce84bd76a171e195b8fcfb194b1930d587ee0ea609b2c9abc45b53b`): đúng công thức, dùng `Fraction(133, 50) * stall_exact`, đánh giá `(quality - switch_penalty) - stall_penalty` giữ phạt stall rất nhỏ, gọi `score_step` từ `evaluate_qoe`, kiểm tra đủ các trường S02 sử dụng và chặn tràn `float`/`math.fsum` thành `ValueError`, không import `ml.training`.
    - `ml/training/reward.py` (54 dòng; SHA-256: `53aabb419bd138c577f3cb5cd7f5b181ad0ae18b8176e4da6690fe80a41c51d0`): hàm thuần không clip ngầm, kiểm tra hữu hạn/loại `bool`/`str`/`Fraction`/`Decimal`/`10**400`, clip đối xứng `[-c, c]` khi `clip_abs > 0`.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `feature/s03-qoe-reward...origin/feature/s03-qoe-reward`.
  - `python -B scripts/check_s01.py`: **`PASS` 6/6** fixture S01.
  - `python -B scripts/check_s02.py`: **`PASS` 12/12** fixture S02.
  - `python -B -m unittest tests.test_trace_clock tests.test_playback`: **`Ran 83 tests in 0.106s — OK`**.
  - `python -B scripts/check_s03.py --fixtures-only`: `Verified 14 S03 references`.
  - `python -B scripts/check_s03.py`: **`PASS` 14/14** fixture S03.
  - `python -B -m unittest -v tests.test_qoe tests.test_reward`: **`Ran 21 tests in 0.018s — OK`** (14 `test_qoe` + 7 `test_reward`).
  - `python -B -m unittest discover -s tests`: **`Ran 104 tests in 0.102s — OK`** (61 S01 + 22 S02 + 21 S03).
  - `python -B scripts/check_s03_scope.py`: `S03 scope OK` (chỉ có 5 file trong phạm vi S03).
  - `git diff --check`: thoát 0, không lỗi khoảng trắng.
  - `Get-FileHash -Algorithm SHA256` (lúc 10:20:01+07:00):
    - `ml/evaluation/qoe.py`: `1f1545710ce84bd76a171e195b8fcfb194b1930d587ee0ea609b2c9abc45b53b`
    - `ml/training/reward.py`: `53aabb419bd138c577f3cb5cd7f5b181ad0ae18b8176e4da6690fe80a41c51d0`
    - `tests/test_qoe.py`: `bb38acafa1486dee36e27946ae26775848b18bb011602371df2d34e3b88c1631`
    - `tests/test_reward.py`: `672f3812524d04a20082a2dd75ec209da77e4d998bb57fb2b329f1f77eade9dd`
  - Phần chưa xong và lý do: chưa đối chiếu được SHA-256 hai module sản phẩm với báo cáo bàn giao cuối S03 của OpenCode vì `docs/reports/OPENCODE.md` chưa có mục `S03 · S03-OC · lượt 1` tại thời điểm 10:20:01+07:00.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Trên hai bản hiện tại (`qoe.py` `1f154571…`, `reward.py` `53aabb41…`): **không phát hiện lỗi logic, sai công thức hay vi phạm hợp đồng S03 nào**.
  - Rủi ro đồng bộ bàn giao: ghi trạng thái `WAITING_IMPL` do OpenCode chưa ghi mục báo cáo và SHA-256 cuối vào `docs/reports/OPENCODE.md`.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Dừng tại S03 với trạng thái `WAITING_IMPL` (đã bàn giao đủ 21 test độc lập S03 và kết quả review sơ bộ trên hai hash hiện tại).
  - Bước tiếp: sau khi OpenCode hoàn tất mục `S03 · S03-OC · lượt 1` trong `docs/reports/OPENCODE.md`, đối chiếu SHA-256 hai module: nếu khớp `1f154571…` và `53aabb41…` thì xác nhận chuyển `READY_FOR_REVIEW`; nếu hash thay đổi thì review phần sửa và chạy lại toàn bộ lệnh S03 trước khi Codex nghiệm thu.

### S03 · S03-AG · lượt 2 (FINAL SIGN-OFF) · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T10:39:32+07:00 / 2026-12-20T10:40:30+07:00
- Mục tiêu và phạm vi:
  - Xử lý CX-01, CX-02 và CX-03 từ kết luận `S03 · S03-CX · kết luận lần 1` trong [CODEX.md](CODEX.md).
  - Review phần thay đổi của OpenCode lượt 2 (`ml/evaluation/qoe.py`), đối chiếu SHA-256 cả 4 file code và test, chạy lại toàn bộ lệnh nghiệm thu S01 + S02 + S03 và chốt `FINAL SIGN-OFF`.
  - Phạm vi ghi: chỉ `tests/test_qoe.py` và nối `docs/reports/ANTIGRAVITY.md` (giữ nguyên lịch sử lượt 1). Không sửa code sản phẩm, `tests/test_reward.py`, S01/S02, fixture, checker hay Git.
- File đã tạo hoặc sửa:
  - `tests/test_qoe.py` (cập nhật — từ 14 lên **15 phương thức** unittest; SHA-256: `19b8de4e254eaf1d1948c48e05ea84de6f44675cbf4dc5b0c2cc7a18d6fc6957`)
  - `docs/reports/ANTIGRAVITY.md` (mục này)
- Đã xong và bằng chứng:
  - **Xử lý CX-01 trong `tests/test_qoe.py`**: bổ sung `test_stall_penalty_underflow_cx01_score_step_and_s02_playback` kiểm tra cả `score_step` và phiên `simulate_playback` S02 thực tế (`[1, 1]`, `[(125_000, 1 - s), (125_000, 1)]`, `[300, 1200]`):
    - `s = 0` (`0`, `0.0`, `Fraction(0)`): hợp lệ, `stall_penalty == 0.0`, `raw_reward == 0.0`.
    - `s = Fraction(1, 10**324)`: phạt subnormal `5e-324` khác `0.0`, `raw_reward == -5e-324`, `total_qoe == -5e-324`, `mean_qoe == -5e-324 / 2.0`, `rebuffer_ratio == Fraction(1, 2 * 10**324)`.
    - `s = Fraction(1, 10**325)`: stall dương bị underflow phạt về `0.0` → ném `ValueError` qua cả `score_step` và `evaluate_qoe`.
  - **Xử lý CX-02 trong `tests/test_qoe.py`**:
    - Mở rộng `test_qoe_module_does_not_import_training_module` để kiểm tra cả `alias.name` trong `ast.ImportFrom` (bắt được `from ml import training`, `from .. import training as tr`, `from ..training import reward`, `import ml.training`, ...) và tự kiểm chứng hàm phát hiện trên 6 đoạn nguồn tổng hợp trước khi kiểm tra `ml.evaluation.qoe`.
    - Bổ sung `stall_s = 0.7` vào `test_decimal_float_stall_uses_exact_fraction_multiplication`, khẳng định `2.66 * 0.7 != float(Fraction(931, 500))` và so khớp đẳng thức chính xác `stall_penalty == float(Fraction(931, 500))` (`1.862`) cùng `raw_reward == -float(Fraction(931, 500))`.
  - **Xử lý CX-03**:
    - Sửa chú thích trong `test_stepwise_raw_sum_matches_total_qoe_and_is_unaffected_by_clipping` cho đúng thực tế trace (`2 s startup, 0 s wait, 5 s stall` trên bước chỉ số 2, `raw_reward ~= -15.5513`), giữ nguyên dữ liệu test.
    - **Đính chính báo cáo lượt 1** (không sửa lịch sử): danh sách `malformed_playbacks` trong `tests/test_qoe.py` gồm **17** phần tử (không phải 16 như đã ghi ở lượt 1).
  - **Review bản sửa OpenCode S03 lượt 2 (`ml/evaluation/qoe.py`) và đối chiếu SHA-256**:
    - SHA-256 khớp tuyệt đối giữa đĩa và báo cáo `S03 · S03-OC · lượt 2` (`docs/reports/OPENCODE.md`):
      - `ml/evaluation/qoe.py`: `f0e1da60b8b7dc4108f924ff1662343f8fd2581aca89b0bddb4480a2d94fa624`
      - `ml/training/reward.py`: `53aabb419bd138c577f3cb5cd7f5b181ad0ae18b8176e4da6690fe80a41c51d0` (không đổi)
      - `tests/test_qoe.py`: `19b8de4e254eaf1d1948c48e05ea84de6f44675cbf4dc5b0c2cc7a18d6fc6957`
      - `tests/test_reward.py`: `672f3812524d04a20082a2dd75ec209da77e4d998bb57fb2b329f1f77eade9dd` (không đổi)
    - Review thay đổi ở `ml/evaluation/qoe.py` dòng 118–141: thêm kiểm tra `if stall_exact > 0 and stall_penalty == 0.0: raise ValueError(...)` ngay sau chuyển đổi float; không dùng epsilon, không clamp sang `5e-324`, không đổi `mean_qoe`, công thức QoE hay `ml/training/reward.py`.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `python -B scripts/check_s01.py`: **`PASS` 6/6** fixture S01.
  - `python -B scripts/check_s02.py`: **`PASS` 12/12** fixture S02.
  - `python -B -m unittest tests.test_trace_clock tests.test_playback`: **`Ran 83 tests in 0.084s — OK`**.
  - `python -B scripts/check_s03.py --fixtures-only`: `Verified 14 S03 references`.
  - `python -B scripts/check_s03.py`: **`PASS` 14/14** fixture S03.
  - `python -B -m unittest -v tests.test_qoe tests.test_reward`: **`Ran 22 tests in 0.016s — OK`** (15 `test_qoe` + 7 `test_reward`).
  - `python -B -m unittest discover -s tests`: **`Ran 105 tests in 0.160s — OK`** (61 S01 + 22 S02 + 22 S03).
  - `python -B scripts/check_s03_scope.py`: `S03 scope OK` (chỉ có 7 file trong phạm vi S03).
  - `git diff --check`: thoát 0, sạch.
  - Phần chưa chạy: không có.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Không phát hiện lỗi chặn nào còn tồn tại trên bản cuối (`qoe.py` `f0e1da60…`, `reward.py` `53aabb41…`). Toàn bộ CX-01, CX-02 và CX-03 đã được xử lý và kiểm chứng.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định:
  - Chuyển trạng thái sang **`READY_FOR_REVIEW`** và chốt **`FINAL SIGN-OFF`** cho S03. Dừng tại S03 để Codex đối chiếu 4 hash cuối và quyết định nghiệm thu `ACCEPTED`.
