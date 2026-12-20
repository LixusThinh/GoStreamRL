"""Convert interval byte counts into complete one-second simulation samples."""

from dataclasses import dataclass
from fractions import Fraction
import re

MAX_JITTER_MS = 20


@dataclass(frozen=True)
class Part:
    start_ms: int
    duration_ms: int
    input_bytes: int
    seconds: tuple[int, ...]
    gap_before_ms: int
    adjusted_ms: int

    @property
    def tail_bytes(self):
        return self.input_bytes - sum(self.seconds)


def _resample(start, gap, intervals, adjustment):
    elapsed = total = emitted = 0
    boundary = 1000
    seconds = []
    for count, duration in intervals:
        while boundary <= elapsed + duration:
            at_boundary = round(total + Fraction(count * (boundary - elapsed), duration))
            seconds.append(at_boundary - emitted)
            emitted = at_boundary
            boundary += 1000
        elapsed += duration
        total += count
    return Part(start, elapsed, total, tuple(seconds), gap, adjustment)


def convert_log(data: bytes) -> tuple[bool, tuple[Part, ...]]:
    """Return reversal flag and contiguous parts. Reject ambiguous timelines."""
    rows = []
    for number, line in enumerate(data.splitlines(), 1):
        fields = line.split()
        if len(fields) != 6 or any(not re.fullmatch(rb"[0-9]+", fields[i]) for i in (1, 4, 5)):
            raise ValueError(f"invalid measurement at line {number}")
        end, count, duration = (int(fields[i]) for i in (1, 4, 5))
        if duration == 0:
            raise ValueError(f"zero duration at line {number}")
        rows.append((end, count, duration))
    if not rows:
        raise ValueError("empty log")
    reverse = rows[0][0] > rows[-1][0]
    if reverse:
        rows.reverse()
    if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("mixed or duplicate timestamps")

    parts = []
    start = previous = rows[0][0] - rows[0][2]
    intervals = []
    gap = adjustment = 0
    for end, count, duration in rows:
        delta = end - previous - duration
        if delta < 0:
            raise ValueError("overlapping intervals")
        if delta > MAX_JITTER_MS:
            parts.append(_resample(start, gap, intervals, adjustment))
            intervals = []
            start, gap, adjustment = end - duration, delta, 0
        else:
            adjustment += delta
            duration += delta
        intervals.append((count, duration))
        previous = end
    parts.append(_resample(start, gap, intervals, adjustment))
    return reverse, tuple(parts)


def csv_bytes(part: Part) -> bytes:
    if not part.seconds:
        raise ValueError("no complete second")
    lines = ["second,rate_mbps"]
    for i, count in enumerate(part.seconds):
        whole, fraction = divmod(count * 8, 1_000_000)
        lines.append(f"{i},{whole}.{fraction:06d}")
    return ("\n".join(lines) + "\n").encode("ascii")
