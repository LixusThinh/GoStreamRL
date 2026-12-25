"""Convert StarNet ``network_measurements.log`` TP samples to 1 s Starlink traces.

The log has a throughput sample (``TP: x Mbits/sec``, 3 significant digits) about every 0.1 s.
Each full 1 s window (relative to the segment start) is the mean of its samples. A window with
fewer than MIN_SAMPLES samples ends the segment, because a logging gap is not an observed outage.
Zero samples are real zeros in the log and are kept. Only text is parsed; no pickle is opened.
"""

from datetime import date

MIN_SAMPLES = 8
_DAYS = {}


def _tenths(line):
    stamp = line[:10]
    day = _DAYS.get(stamp)
    if day is None:
        day = _DAYS[stamp] = date(int(stamp[:4]), int(stamp[5:7]), int(stamp[8:10])).toordinal()
    return (day * 86400 + int(line[11:13]) * 3600 + int(line[14:16]) * 60 + int(line[17:19])) * 10 + int(line[20])


def samples(lines):
    """Yield (decisecond timestamp, micro-Mbps) for each TP line."""
    for line in lines:
        if " TP: " not in line:
            continue
        parts = line.split()
        if parts[2] != "TP:" or parts[4] != "Mbits/sec":
            raise ValueError(f"unexpected TP line: {line!r}")
        yield _tenths(line), round(float(parts[3]) * 1_000_000)


def _mean_micro(total, count):
    return (2 * total + count) // (2 * count)


def segments(sample_iter, min_samples=MIN_SAMPLES):
    """Return [(start_second, [micro-Mbps per second, ...]), ...] on wall-clock whole seconds.

    A second is valid with at least ``min_samples`` samples; consecutive valid seconds form a segment.
    """
    out, run, run_start, expect = [], [], None, None
    sec, total, count = None, 0, 0

    def flush_second():
        nonlocal run, run_start, expect
        if sec is None:
            return
        if count >= min_samples:
            if run and sec == expect:
                run.append(_mean_micro(total, count))
            else:
                if run:
                    out.append((run_start, run))
                run, run_start = [_mean_micro(total, count)], sec
            expect = sec + 1
        else:
            if run:
                out.append((run_start, run))
            run, run_start, expect = [], None, None

    for t, value in sample_iter:
        index = t // 10
        if index != sec:
            flush_second()
            sec, total, count = index, 0, 0
        total += value
        count += 1
    flush_second()
    if run:
        out.append((run_start, run))
    return out


def micro_text(value):
    whole, frac = divmod(value, 1_000_000)
    return f"{whole}.{frac:06d}"


def csv_bytes(seconds):
    if not seconds:
        raise ValueError("no full second")
    return ("second,rate_mbps\n" + "".join(f"{i},{micro_text(v)}\n" for i, v in enumerate(seconds))).encode("ascii")
