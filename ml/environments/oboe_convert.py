"""Convert an Oboe chunk-bandwidth trace to a 1 s throughput series.

Oboe traces are line pairs ``t_ms kbps`` (chunk start and end, same kbps). Bandwidth between
two chunks is linearly interpolated, as the Oboe README prescribes. Bytes are integrated
exactly (Fraction); each full second keeps its integrated bytes and the sub-second tail is dropped.
The result is policy-induced: it reflects what one ABR session observed, not link capacity.
"""

from fractions import Fraction

CSV_HEADER = "second,rate_mbps\n"


def parse_chunks(text):
    values = [tuple(line.split()) for line in text.splitlines() if line.strip()]
    if not values or len(values) % 2 or any(len(v) != 2 for v in values):
        raise ValueError("oboe trace needs an even number of two-column lines")
    chunks = []
    for first, second in zip(values[0::2], values[1::2]):
        t1, t2, b1, b2 = Fraction(first[0]), Fraction(second[0]), Fraction(first[1]), Fraction(second[1])
        if b1 != b2 or t2 <= t1 or b1 < 0:
            raise ValueError("oboe chunk must have t2 > t1 and equal non-negative kbps")
        if chunks and t1 < chunks[-1][1]:
            raise ValueError("oboe chunks overlap or are out of order")
        chunks.append((t1, t2, b1))
    return chunks


def _segments(chunks):
    """(start_ms, end_ms, rate0, rate1) with rate in bytes per ms (kbps / 8)."""
    out = []
    for i, (t1, t2, b) in enumerate(chunks):
        out.append((t1, t2, b / 8, b / 8))
        if i + 1 < len(chunks) and chunks[i + 1][0] > t2:
            out.append((t2, chunks[i + 1][0], b / 8, chunks[i + 1][2] / 8))
    return out


def _integral(seg, lo, hi):
    start, end, r0, r1 = seg
    lo, hi = max(lo, start), min(hi, end)
    if hi <= lo:
        return Fraction(0)
    slope = (r1 - r0) / (end - start)
    ra, rb = r0 + slope * (lo - start), r0 + slope * (hi - start)
    return (ra + rb) / 2 * (hi - lo)


def one_second_bytes(chunks):
    """Exact bytes per full second after the first chunk starts; the sub-second tail is dropped."""
    segments = _segments(chunks)
    origin, last = segments[0][0], segments[-1][1]
    out = []
    for k in range(int((last - origin) // 1000)):
        lo, hi = origin + 1000 * k, origin + 1000 * (k + 1)
        out.append(sum((_integral(s, lo, hi) for s in segments), Fraction(0)))
    return out


def mbps_text(byte_count):
    scaled = byte_count * 8 / Fraction(1_000_000) * 1_000_000
    micro = int(scaled + Fraction(1, 2))
    whole, frac = divmod(micro, 1_000_000)
    return f"{whole}.{frac:06d}"


def csv_bytes(seconds):
    if not seconds:
        raise ValueError("no full second in trace")
    return (CSV_HEADER + "".join(f"{i},{mbps_text(b)}\n" for i, b in enumerate(seconds))).encode("ascii")


def convert(text):
    chunks = parse_chunks(text)
    seconds = one_second_bytes(chunks)
    input_bytes = sum((t2 - t1) * b / 8 for t1, t2, b in chunks)
    return seconds, csv_bytes(seconds), input_bytes
