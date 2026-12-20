# OpenCode · Nhật ký triển khai

Ghi nối tiếp theo [AGENT.md](../../AGENT.md). Mỗi lượt ghi giờ bắt đầu, thời điểm dừng, file đã sửa, lệnh và kết quả, điểm chưa xong, rủi ro và đề nghị review.

## Phiếu giao ban đầu · S01-OC

- Trạng thái lúc giao là `ASSIGNED`. Đây là phiếu do Codex tạo, chưa phải báo cáo thực hiện.
- Đọc [hợp đồng S01](../sessions/S01.md). Phụ trách `ml/environments/trace_clock.py`.
- Kiểm tra bằng `python -B scripts/check_s01.py`. Ghi rõ test của Antigravity đã có hay chưa.

## Các lượt thực hiện

### S01 · S01-OC · lượt 1 · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T08:47:42+07:00 / 2026-12-20T08:52:20+07:00
- Mục tiêu và phạm vi: Triển khai `finish_time_s` và `TraceExhausted` theo hợp đồng S01 trong `ml/environments/trace_clock.py`; chỉ ghi hai file được giao.
- File đã tạo hoặc sửa:
  - `ml/environments/trace_clock.py` (tạo mới)
  - `docs/reports/OPENCODE.md` (mục này)
- Đã xong và bằng chứng:
  - Cài đặt thuần Python 3.11, chỉ dùng thư viện chuẩn (`collections.abc`, `fractions`, `math`); không random, không đồng hồ thật, không trạng thái toàn cục, không I/O.
  - Tích phân chính xác bằng `Fraction`: mỗi mẫu `i` có tốc độ không đổi trên `[i, i+1)`, quy đổi 1 Mbps = 125000 byte/giây. Không bỏ phần giây lẻ khi bắt đầu giữa đoạn hoặc khi nối nhiều lượt tải.
  - Kiểm tra toàn bộ trace (list/tuple không rỗng, từng phần tử int/float hữu hạn không âm không phải bool), `start_s` trong `[0, len(rates)]`, `size_bytes` int không âm không bool trước khi xử lý, kể cả khi `size_bytes == 0`; mọi dữ liệu sai đều ném `ValueError`.
  - `size_bytes == 0` trả về `float(start_s)` kể cả tại cuối trace; tải xong đúng cuối trace là hợp lệ; thiếu dung lượng ném `TraceExhausted` (kế thừa `RuntimeError`).
  - Xử lý mất mạng (`rate == 0`): thời gian trôi nhưng không tích lũy byte; trace kết thúc trong lúc mất mạng hoặc hết trace trước khi đủ byte đều ném `TraceExhausted`.
  - Không thay đổi đầu vào (copy chuỗi trace, không sửa list/tuple của caller).
  - Tự kiểm thử qua Python stdin: 4 ví dụ hợp đồng/fixture, chuỗi nhiều lượt, mất mạng giữa trace, biên 1 byte (kể cả `start_s` lẻ), `start_s` tại cuối trace, trường hợp 0 byte, bất biến đầu vào, 27 trường hợp đầu vào sai, trace 10000 mẫu, và 480 phép kiểm chia một lượt tải thành hai lượt liên tiếp (chênh lệch đo được ≤ 1e-12).
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `main`, chưa có commit, toàn bộ file đang untracked (bao gồm file của các agent khác).
  - `python --version`: Python 3.11.9.
  - `python -B scripts/check_s01.py`: xác minh số học 6 fixture, sau đó PASS 6/6 (`fractional_chain`, `zero_rate_and_exact_end`, `one_byte_short`, `zero_at_end`, `invalid_even_if_empty_download`, `outage`).
  - `python -B -m unittest -v tests.test_trace_clock`: lúc 08:51:34 file test chưa tồn tại; sau khi Antigravity tạo file, đã chạy lại và kết quả `Ran 39 tests in 0.068s — OK` (39/39 pass, gồm nối lượt, mất mạng, biên 1 byte, split download, exhaustion, dữ liệu sai, bất biến đầu vào).
  - Tự kiểm thử bằng `python -B -` (stdin, không tạo file phụ): các lần đầu phát hiện một lỗi độ chính xác thật của bản nháp và một số kỳ vọng tính tay sai trong script tạm; sau khi sửa implementation và tính lại kỳ vọng, lần chạy cuối báo `self-tests passed: 27 invalid cases, 480 chained split checks`.
  - `python -B scripts/check_scope.py`: báo `IN SCOPE ml/environments/trace_clock.py` và `IN SCOPE docs/reports/ANTIGRAVITY.md` (file của Antigravity đang được agent đó ghi, không do OpenCode sửa); không có file ngoài phạm vi S01.
- Vấn đề, cách tái hiện, rủi ro còn lại:
  - Lỗi độ chính xác đã sửa trong bản nháp của chính OpenCode: với `rates = [0, 0, 3, 0, 1]`, `start_s = 0`, tải `375000` byte trong một lượt cho `3.0`; nhưng chia thành `125000` + `250000` byte thì lượt đầu trả `float(7/3)` làm tròn lên, lượt sau thiếu ~6.25e-11 byte nên rơi qua khoảng tốc độ 0 và trả `4.0`. Cách sửa: `_round_down` bảo đảm thời điểm trả về không vượt quá thời điểm chính xác (tối đa 1 ulp), và dung sai hấp thụ phần thiếu dưới 1/4 byte khi caller truyền `start_s` float bị làm tròn lên (bị chặn trên bởi 1/4 byte nên chênh lệch 1 byte tại ranh giới vẫn phân biệt được). Đã kiểm lại biên 1 byte và 480 cặp chia lượt.
  - Rủi ro thấp: kết quả float có thể thấp hơn giá trị làm tròn gần nhất 1 ulp (~1e-16 tương đối), vẫn nằm rất xa ngưỡng sai số tuyệt đối 1e-9; nếu có test so khớp tuyệt đối bằng `==` với một giá trị float làm tròn độc lập thay vì dùng sai số 1e-9 thì có thể lệch 1 ulp. Hợp đồng S01 quy định sai số tuyệt đối 1e-9 nên cần reviewer xác nhận cách hiểu.
  - Test độc lập của Antigravity xuất hiện sau khi báo cáo này được soạn lần đầu; đã chạy đủ 39 test và tất cả đạt, không cần sửa code sản phẩm.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định: Dừng tại S01, chuyển `READY_FOR_REVIEW`. Bước tiếp: Codex đọc báo cáo, chạy `python -B scripts/check_s01.py` và `python -B -m unittest -v tests.test_trace_clock`; xác nhận chấp nhận hướng xử lý làm tròn xuống 1 ulp/dung sai dưới 1/4 byte hoặc yêu cầu điều chỉnh.

### S01 · S01-OC · lượt 2 · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T08:59:35+07:00 / 2026-12-20T09:02:10+07:00
- Mục tiêu và phạm vi: Khắc phục CX1, CX2, CX3 theo quyết định độ chính xác của Codex tại mục `S01 · S01-CX · lượt 1`; chỉ sửa `ml/environments/trace_clock.py` và nối file này. Không thay đổi public API (`finish_time_s`, `TraceExhausted(RuntimeError)`), không sửa test/fixture/tài liệu chung.
- Nguyên nhân gốc:
  - CX1/CX2: code cũ chuyển `float` sang `Fraction` theo giá trị nhị phân IEEE-754 (`Fraction(rate)`, `Fraction(start_s)`), nên `0.3`, `1.2`... nhỏ hơn giá trị thập phân của fixture; đồng thời `start_ulp` và `tolerance` (tối đa 1/4 byte) phụ thuộc kiểu/độ lớn `start_s`, tạo dung lượng ảo vượt qua khoảng mất mạng và làm `int`/`float` cùng giá trị cho kết quả lệch 1 giây hoặc khác ngoại lệ.
  - CX3: thông báo `TraceExhausted` định dạng `float(remaining)`, gây `OverflowError` với `size_bytes = 10**400` hoặc `10**5000` thay vì ném `TraceExhausted`.
- Phương án sửa:
  - Chuẩn hóa đầu vào theo quy ước thập phân của fixture: `int` giữ nguyên chính xác qua `Fraction(int)` (không qua float/chuỗi); `float` (tốc độ và `start_s`) đọc qua `Fraction(str(value))`, giữ nguyên các mốc như `1.0` và `nextafter(1.0, inf)` là hai giá trị khác nhau.
  - Bỏ hoàn toàn `start_ulp` và nhánh `tolerance`; mọi so sánh dung lượng dùng `Fraction` chính xác, không nới capacity.
  - Đầu ra dùng `_to_float_at_or_below`: đổi `Fraction` sang `float` gần nhất, rồi hạ bằng `math.nextafter(..., -inf)` trong khi `Fraction(str(rounded)) > value`, bảo đảm thời điểm đọc lại theo quy ước thập phân không vượt mốc chính xác nên nối lượt không rơi qua đoạn mất mạng vì 1 ulp. Không dùng trạng thái ẩn.
  - `TraceExhausted` chỉ định dạng `sample_count` (không ép `remaining` sang float/không in số nguyên khổng lồ); mọi phép toán dung lượng vẫn là `Fraction`/`int` tùy độ chính xác.
- File đã tạo hoặc sửa:
  - `ml/environments/trace_clock.py` (sửa)
  - `docs/reports/OPENCODE.md` (mục này)
  - SHA-256 `ml/environments/trace_clock.py`: `5662883a7f788ae3b8baa25441e85099b3febc74df69284f42b8105d3c4259e9`
- Đã xong và bằng chứng (tự kiểm chứng qua `python -B -`, không tạo file phụ):
  - 50 trường hợp biên của Codex `k = 1..50`: `[k/10, 0, 0, 0, 4]`, `start_s = 0.0`, `size = 12500*k` → gộp và chia lượt (đôi, 1 byte, 1/3, `size-1`) đều xác định thời điểm 1.0 s trong sai số tuyệt đối 1e-9; `size-1` xong trước 1 s, `size+1` vượt khoảng mất mạng và xong ở `4 + 1/500000` s; mọi chia lượt đều nhất quán.
  - Trace `[1.2, 0, 0, 0, 4]`, 150000 byte từ 0 → 1.0 s; chia 75000 + 75000 → 0.5 s rồi 1.0 s; biên `650000` → 5.0 s, `650001` → `TraceExhausted`; 150001 byte → `4.000002` s.
  - Trace `[0.3, 0, 4]`, chia 1 + 37499 byte → lượt đầu `1/37500` s, lượt sau về đúng 1.0 s; gộp 37500 byte → 1.0 s; biên `537500` → 3.0 s, `537501` → `TraceExhausted`.
  - Các ca `nextafter`: `[1, 1, 0, 1]` từ `nextafter(1.0, +inf)`, 125000 byte → xấp xỉ `3.0 + 2**-52` s (lớn hơn 2.5 s, không còn trả 2.0 s); `[1, 1]` cùng đầu vào và dung lượng → `TraceExhausted`; `nextafter(2.0, -inf)` trên `[1,1,1]` tải 125 byte → `2.0 + 0.001` s; các ca `int`/`float` cùng giá trị (`1` vs `1.0`, `1000` vs `1000.0`) cho kết quả nhất quán: `[0.3, 0.3]` → 2.0 s; hai ca lây lỗi qua mất mạng của Antigravity → `1002.00000000001` s và `1003.00000000001` s.
  - Ca bàn giao của Codex: `start_s = 0.1` trên `[1, 0, 0, 3]`, 112500 byte → 1.0 s; 112499 byte → `0.1 + 112499/125000` s; 112501 byte → `3 + 1/375000` s.
  - Exact trace exhaustion: `[1, 2]` 375000 byte → 2.0 s, 375001 → `TraceExhausted`; `[0.3, 0, 4]` 537500/537501; `[1.2, 0, 3]` 525000 → 3.0 s, 525001 → `TraceExhausted`; `[1]` từ 0.5, 62500 → 1.0 s, 62501 → `TraceExhausted`.
  - Số nguyên khổng lồ: `finish_time_s([1.0], 0.0, 10**400)` và `10**5000` đều ném `TraceExhausted` (không `OverflowError`), thông báo lỗi ngắn (< 200 ký tự, không chứa số nguyên khổng lồ).
  - Quét mở rộng 1620 phép tương đương chia lượt trên 6 trace thập phân (gồm mất mạng xen kẽ), nhiều `start_s` lẻ, so `int`/`float`, biên ±1 byte và mất mạng ở biên → tất cả đạt sai số 1e-9.
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: nhánh `main`, chưa có commit, các file đang untracked.
  - `python --version`: Python 3.11.9.
  - `python -B scripts/check_s01.py`: 6/6 fixture PASS (`fractional_chain`, `zero_rate_and_exact_end`, `one_byte_short`, `zero_at_end`, `invalid_even_if_empty_download`, `outage`).
  - `python -B -m unittest -v tests.test_trace_clock`: lần đầu `Ran 43 tests in 0.063s — OK` (43/43 pass tại 09:01, gồm 4 test phản ví dụ lượt trước của Antigravity). Sau khi Antigravity bổ sung test lượt 2, chạy lại `python -B -m unittest tests.test_trace_clock` lúc 09:02:04: `Ran 51 tests in 0.081s — OK` (51/51 pass).
  - `python -B scripts/check_scope.py`: chỉ báo `IN SCOPE` cho `ml/environments/trace_clock.py`, `docs/reports/OPENCODE.md` và file của Antigravity/Codex; `No changes outside S01 scope among compared files.`
  - Tự kiểm thử stdin: các script trên đều pass (50 ca biên, ca decimal/outage, nextafter, exact exhaustion, int 10**400/10**5000, 1620 phép chia lượt). Phần chưa chạy: không có; bộ test Antigravity lượt 2 (51 test) đã chạy và đạt.
- Vấn đề, rủi ro còn lại:
  - Theo quyết định decimal, một số mốc rất sát biên (ví dụ `2 + 2e-16`) được làm tròn xuống `2.0` để đọc lại theo thập phân không vượt mốc chính xác; sai lệch ≤ 1 ulp (~1e-16 tương đối), vẫn kém xa ngưỡng tuyệt đối 1e-9 s và không tạo dung lượng ảo.
  - Không còn phụ thuộc `math.ulp`/tolerance; không dùng random, đồng hồ thật, trạng thái toàn cục, I/O hay package ngoài chuẩn.
  - Bộ test Antigravity lượt 2 (51 test) đã có và đạt 51/51; còn chờ Codex kiểm chứng độc lập và kết luận nghiệm thu.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định: Dừng tại S01, trạng thái `READY_FOR_REVIEW`. Đề nghị Codex kiểm tra hash `5662883a…259e9`, chạy lại `python -B scripts/check_s01.py`, `python -B -m unittest -v tests.test_trace_clock`, `python -B scripts/check_scope.py` và xác nhận đóng S01.

### S01 · S01-OC · lượt 3 · READY_FOR_REVIEW
- Giờ bắt đầu / kết thúc: 2026-12-20T09:14:04+07:00 / 2026-12-20T09:18:51+07:00
- Mục tiêu và phạm vi: Khắc phục CX5 theo mục `S01 · S01-CX · lượt 2` và bổ sung kỹ thuật S01 lượt 3. Giữ nguyên chữ ký, kiểu trả về `float`, quy ước thập phân và validation S01 của `finish_time_s`; bổ sung `finish_time_exact_s(rates_mbps, start_s, size_bytes) -> Fraction`, chấp nhận `Fraction` tại riêng `start_s`, dùng chung lõi tính toán và không ép `Fraction` sang `float` giữa các lượt tải khi dùng API chính xác. Chỉ sửa `ml/environments/trace_clock.py` và nối file này.
- Nguyên nhân gốc:
  - `finish_time_s` trả `float` nên thông tin dưới 1 ulp của thời điểm trung gian bị mất. Với `r = [0.1 + 0.7, 4, 0, 0, 4]`, lượt 100000 byte kết thúc chính xác ở `1 + 1/40000000000000000` s nhưng `float` thành `1.0`; lượt 500000 byte dùng lại `1.0` mất phần lẻ nên quyết định sai khi qua khoảng mất mạng (trả `2.0` s thay vì `4 + 1/40000000000000000` s). Trên `r[:2]`, bản gộp ném `TraceExhausted` nhưng bản chia lượt báo xong. Không thể khôi phục phần đã mất từ một `float` thuần.
- Phương án sửa:
  - Tách lõi tích phân chính xác `_compute_finish_time(raw_rates, start: Fraction, size_bytes: int) -> Fraction`; cả `finish_time_exact_s` và `finish_time_s` đều gọi lõi này sau khi validation (kể cả `size_bytes == 0`).
  - `_validate_inputs(..., allow_fraction_start)`: chỉ `finish_time_exact_s` chấp nhận `Fraction` ở `start_s`; `finish_time_s` cũ vẫn từ chối `Fraction`. Giữ validation toàn trace trước khi xử lý, `float` đọc theo `Fraction(str(x))`, `int` giữ chính xác, không nhận bool/NaN/Inf/số âm/ngoài `[0, len]`.
  - `finish_time_exact_s` trả trực tiếp `Fraction` của lõi (0 byte trả đúng `Fraction` đầu vào), không qua `float`; người dùng chuyển kết quả đó trực tiếp vào `start_s` của lượt kế tiếp. `finish_time_s` chỉ đổi kết quả cuối bằng `_to_float_at_or_below` để tương thích đầu ra.
  - Không dùng epsilon/dung sai, trạng thái ẩn, lớp con `float` hay random/đồng hồ/I/O; `__all__` gồm `TraceExhausted`, `finish_time_exact_s`, `finish_time_s`. Cập nhật docstring nêu rõ API chính xác cho chuỗi segment, API `float` cho đầu ra tương thích.
- File đã tạo hoặc sửa:
  - `ml/environments/trace_clock.py` (sửa)
  - `docs/reports/OPENCODE.md` (mục này)
  - SHA-256 `ml/environments/trace_clock.py`: `b7877ae3f725d3ed52e1c9b28e4c5217b97863fc53b31ee4e21dbe595bc496af`
- Đã xong và bằng chứng:
  - Tự kiểm chứng 6 ca CX5 bằng `Fraction`, so khớp chính xác tuyệt đối (không qua `float`), qua `python -B -`:
    1. `[0.1 + 0.7, 4, 0, 0, 4]`, `start_s = 0`, `600000` byte: gộp trả `4 + 1/40000000000000000`; chia `100000` rồi `500000` cho mốc giữa `1 + 1/40000000000000000` và kết quả cuối `4 + 1/40000000000000000`.
    2. `[0.1 + 0.7, 4]`, `start_s = 0`, `600000` byte: cả gộp và chia `100000 + 500000` đều ném `TraceExhausted`.
    3. `[1, 0, 0, 3]`, `start_s = 0.1 + 0.2`, `87500` byte: gộp ra `3 + 1/75000000000000000`; chia `50000` rồi `37500` cho mốc giữa `Fraction(str(0.1 + 0.2)) + 50000/125000` rồi về `3 + 1/75000000000000000`.
    4. `[1]`, `start_s = 0.1 + 0.2`, `87500` byte: cả gộp và chia `50000 + 37500` đều ném `TraceExhausted`.
    5. `[1/3, 2, 2/3, 0, 0, 4]`, `start_s = 0`, `375000` byte: gộp và chia `100000 + 275000` đều trả đúng `5 + 1/40000000000000000`.
    6. `[0.8, 4, 0, 0, 4]`, `start_s = 0`, `600000` byte: gộp và chia `100000 + 500000` đều trả đúng `2` (đối chứng với `0.1 + 0.7`).
  - Kiểm tra bổ sung bằng stdin: đầu vào `Fraction` lẻ giữ nguyên khi 0 byte (`is` cùng đối tượng) và khi nối lượt; mốc trung gian `Fraction(1, 3)` trên `[0.3, 0.3]` nối 37500 byte ra `Fraction(4, 3)`; chèn lượt 0 byte giữa hai đoạn không đổi kết quả; 16 trường hợp đầu vào sai của API chính xác (bao gồm `Fraction` sai phạm vi, rate `Fraction`/`Decimal`/bool/âm/NaN, `start_s` sai kiểu, `size_bytes` bool/âm/float) đều ném `ValueError`; API cũ từ chối `Fraction` ở `start_s`; hết trace với `[1]` và `size_bytes = 10**400`, `10**5000` đều ném `TraceExhausted` với thông báo ngắn; bất biến trace đầu vào; tương thích `finish_time_s` cũ (`[1, 2]` 31250 byte → 0.25 s, các mốc decimal 1.2/0.3 vẫn đúng).
- Lệnh đã chạy, kết quả, số test, phần chưa chạy và lý do:
  - `git status --short --branch`: đầu lượt nhánh `main` chưa có commit, file untracked; cuối lượt cây làm việc đã chuyển sang nhánh `feature/s01-trace-clock` với `M docs/reports/ANTIGRAVITY.md`, `M docs/reports/CODEX.md`, `M docs/reports/OPENCODE.md` và `?? ml/environments/trace_clock.py`, `?? tests/test_trace_clock.py`. Đây là thay đổi Git ngoài thao tác OpenCode; OpenCode không stage/commit/push.
  - `python --version`: Python 3.11.9.
  - `python -B scripts/check_s01.py`: 6/6 fixture PASS (`fractional_chain`, `zero_rate_and_exact_end`, `one_byte_short`, `zero_at_end`, `invalid_even_if_empty_download`, `outage`).
  - `python -B -m unittest -v tests.test_trace_clock`: `Ran 61 tests in 0.180s — OK` (61/61 pass, gồm 51 test cũ của `TestTraceClockContract` và 10 test mới `TestTraceClockExactContract` cho CX5; SHA-256 `tests/test_trace_clock.py` lúc chạy `aff20d81f04b43d674f9d8aec7ff6706fcaf33c4828334ba31e22f801c7881aa`). OpenCode không sửa test/fixture.
  - `python -B scripts/check_scope.py`: chỉ `IN SCOPE` cho `docs/reports/ANTIGRAVITY.md`, `docs/reports/CODEX.md`, `docs/reports/OPENCODE.md`, `ml/environments/trace_clock.py`, `tests/test_trace_clock.py`; `No changes outside S01 scope among compared files.`
  - Tự kiểm thử stdin: lần chạy cuối pass toàn bộ 6 ca CX5 bắt buộc, validation/nối lượt/hết trace/tương thích API cũ. Không có phần bắt buộc nào chưa chạy; chưa commit/push/triển khai S02 theo đúng phạm vi.
- Vấn đề, rủi ro còn lại:
  - `finish_time_s` vẫn là API `float` và có thể mất phần dưới 1 ulp ở mốc trung gian như CX5; đây là giới hạn đã biết, cần dùng `finish_time_exact_s` khi nối lượt. Không có epsilon hay trạng thái ẩn được thêm để che giới hạn này.
  - Phân số chính xác có thể có tử/mẫu lớn nếu caller truyền `Fraction` phức tạp hoặc số byte khổng lồ; mọi phép toán đều chính xác, không ép `float`, và các ca `size_bytes = 10**400/10**5000` hết trace đã ném `TraceExhausted` bình thường.
  - Antigravity có thể còn cập nhật báo cáo/test; Codex cần kiểm tra lại hash `b7877ae3…96af`, chạy lại bộ test và đối chiếu 6 ca CX5 độc lập.
- Đang dừng ở đâu, bước tiếp và việc cần Codex quyết định: Dừng tại S01, trạng thái `READY_FOR_REVIEW`. Đề nghị Codex xác minh hash `b7877ae3…96af` của `ml/environments/trace_clock.py`, chạy lại `python -B scripts/check_s01.py`, `python -B -m unittest -v tests.test_trace_clock`, `python -B scripts/check_scope.py`, kiểm tra `finish_time_exact_s` không qua `float` và quyết định nghiệm thu hay trả lại.
