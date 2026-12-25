"""Stitch contiguous trace parts across measurement gaps into one timeline."""

from __future__ import annotations

from dataclasses import dataclass

from ml.environments.trace_preprocess import Part

__all__ = ["GAP_MODES", "Stitched", "stitch", "stitched_csv_bytes"]

GAP_MODES: tuple[str, str] = ("hold_last", "zero")


@dataclass(frozen=True)
class Stitched:
    """Continuous per-second byte series stitched from ``Part`` segments.

    Attributes:
        seconds: Byte count for each contiguous one-second bin.
        fills: Ordered, non-overlapping, non-adjacent ``(start_index, length)``
            spans identifying synthesized fill seconds (each ``length >= 1``).
        measured_bytes: Sum of bytes emitted from measured ``Part.seconds``.
        fill_bytes: Total synthesized bytes inserted across all fill spans
            (always ``0`` for ``"zero"`` mode).
        dropped_tail_bytes: Sum of ``Part.tail_bytes`` across all input parts,
            including empty parts whose entire ``input_bytes`` are dropped.
        leading_ms_dropped: Wall-clock milliseconds dropped before the first
            data-bearing part begins (see ``stitch`` for boundary semantics).
    """

    seconds: tuple[int, ...]
    fills: tuple[tuple[int, int], ...]
    measured_bytes: int
    fill_bytes: int
    dropped_tail_bytes: int
    leading_ms_dropped: int


def _validate_non_negative_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an int, not bool")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def _validate_parts(parts: object) -> tuple[Part, ...]:
    if not isinstance(parts, (tuple, list)) or len(parts) == 0:
        raise ValueError("parts must be a non-empty tuple or list of Part")
    validated: list[Part] = []
    for index, part in enumerate(parts):
        if not isinstance(part, Part):
            raise ValueError(f"parts[{index}] must be a Part instance")
        _validate_non_negative_int(part.duration_ms, f"parts[{index}].duration_ms")
        _validate_non_negative_int(part.input_bytes, f"parts[{index}].input_bytes")
        _validate_non_negative_int(part.gap_before_ms, f"parts[{index}].gap_before_ms")
        if not isinstance(part.seconds, tuple):
            raise ValueError(f"parts[{index}].seconds must be a tuple of ints")
        measured = 0
        for sec_index, count in enumerate(part.seconds):
            measured += _validate_non_negative_int(
                count, f"parts[{index}].seconds[{sec_index}]"
            )
        if measured > part.input_bytes:
            raise ValueError(
                f"parts[{index}] measured bytes ({measured}) exceed input_bytes ({part.input_bytes})"
            )
        validated.append(part)
    return tuple(validated)


def stitch(parts: tuple[Part, ...] | list[Part], mode: str) -> Stitched:
    """Stitch ``convert_log`` parts into a single continuous per-second series.

    A part is *data-bearing* when ``len(part.seconds) > 0`` and *empty*
    otherwise. Between two consecutive data-bearing parts ``A`` and ``B``, the
    unemitted wait duration is::

        wait_ms = (A.duration_ms % 1000)
                  + sum(e.gap_before_ms + e.duration_ms for e in middle_empty)
                  + B.gap_before_ms

    The number of synthesized fill seconds is computed with exact integer
    half-up rounding ``(2 * wait_ms + 1000) // 2000`` (never Python's
    banker-rounding ``round()``). When ``fill_count == 0``, nothing is
    inserted and no span is recorded in ``fills``. When ``fill_count > 0``:

    - ``"hold_last"`` repeats ``A.seconds[-1]`` (the last measured second of
      the preceding data-bearing part ``A``) ``fill_count`` times. Even if
      ``A.seconds[-1] == 0``, the span is still recorded in ``fills``.
    - ``"zero"`` inserts ``0`` ``fill_count`` times (``fill_bytes`` stays 0)
      and records the span in ``fills``.

    Boundary decisions (documented explicitly):
    - ``leading_ms_dropped`` includes ``gap_before_ms + duration_ms`` of every
      leading empty part **and** ``first_data.gap_before_ms`` of the first
      data-bearing part. For any output of ``convert_log`` (where
      ``parts[0].gap_before_ms == 0``), this equals the exact wall-clock offset
      ``first_data.start_ms - parts[0].start_ms`` before stitched second 0, and
      is ``0`` when ``parts[0]`` is already data-bearing.
    - If all input parts are empty (no part has ``len(seconds) > 0``), ``stitch``
      returns an empty ``Stitched`` with ``seconds=()``, ``fills=()``,
      ``measured_bytes=0``, ``fill_bytes=0``, ``dropped_tail_bytes`` equal to
      total ``input_bytes``, and ``leading_ms_dropped`` equal to the sum of
      ``gap_before_ms + duration_ms`` across all parts.
    - Empty parts after the last data-bearing part never trigger trailing fills
      and do not contribute to ``leading_ms_dropped``, but their ``tail_bytes``
      are included in ``dropped_tail_bytes`` to preserve byte conservation.

    Args:
        parts: Non-empty tuple or list of ``Part`` instances from ``convert_log``.
        mode: Fill mode, either ``"hold_last"`` or ``"zero"``.

    Returns:
        Frozen ``Stitched`` result preserving
        ``sum(p.input_bytes for p in parts) == measured_bytes + dropped_tail_bytes``
        and ``measured_bytes == sum(stitched.seconds) - fill_bytes``.

    Raises:
        ValueError: If ``mode`` is invalid, ``parts`` is empty, or any part is
            malformed.
    """
    if not isinstance(mode, str) or mode not in GAP_MODES:
        raise ValueError(f"mode must be one of {GAP_MODES!r}, got {mode!r}")
    part_list = _validate_parts(parts)

    out_seconds: list[int] = []
    fills: list[tuple[int, int]] = []
    measured_bytes = 0
    fill_bytes = 0
    dropped_tail_bytes = 0
    leading_ms_dropped = 0

    prev_data_part: Part | None = None
    pending_empty_ms = 0

    for part in part_list:
        dropped_tail_bytes += part.tail_bytes
        if not part.seconds:
            if prev_data_part is None:
                leading_ms_dropped += part.gap_before_ms + part.duration_ms
            else:
                pending_empty_ms += part.gap_before_ms + part.duration_ms
            continue

        if prev_data_part is None:
            leading_ms_dropped += part.gap_before_ms
        else:
            wait_ms = (
                (prev_data_part.duration_ms % 1000)
                + pending_empty_ms
                + part.gap_before_ms
            )
            fill_count = (2 * wait_ms + 1000) // 2000
            if fill_count > 0:
                fill_value = prev_data_part.seconds[-1] if mode == "hold_last" else 0
                fills.append((len(out_seconds), fill_count))
                out_seconds.extend([fill_value] * fill_count)
                fill_bytes += fill_value * fill_count
            pending_empty_ms = 0

        out_seconds.extend(part.seconds)
        measured_bytes += sum(part.seconds)
        prev_data_part = part

    return Stitched(
        seconds=tuple(out_seconds),
        fills=tuple(fills),
        measured_bytes=measured_bytes,
        fill_bytes=fill_bytes,
        dropped_tail_bytes=dropped_tail_bytes,
        leading_ms_dropped=leading_ms_dropped,
    )


def stitched_csv_bytes(s: Stitched) -> bytes:
    """Serialize a non-empty ``Stitched`` trace to exact 6-decimal CSV bytes.

    Uses exact integer arithmetic (``divmod(n * 8, 1_000_000)``) without floats,
    matching ``ml.environments.trace_preprocess.csv_bytes`` so the output round-trips
    through ``ml.environments.trace_csv.load_trace_csv``.

    Raises:
        ValueError: If ``s`` is not a ``Stitched`` instance, has no seconds, or
            contains invalid byte counts.
    """
    if not isinstance(s, Stitched):
        raise ValueError("expected a Stitched instance")
    if not isinstance(s.seconds, tuple) or not s.seconds:
        raise ValueError("cannot serialize empty Stitched trace")

    lines = ["second,rate_mbps"]
    for index, count in enumerate(s.seconds):
        byte_count = _validate_non_negative_int(count, f"seconds[{index}]")
        whole, frac = divmod(byte_count * 8, 1_000_000)
        lines.append(f"{index},{whole}.{frac:06d}")
    return ("\n".join(lines) + "\n").encode("ascii")
