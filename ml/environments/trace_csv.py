"""Read processed one-second network samples for simulator replay."""

import csv
from decimal import Decimal
import math
from pathlib import Path
import re


def load_trace_csv(path: str | Path) -> tuple[int | float, ...]:
    """Validate contiguous seconds and preserve the simulator's decimal values."""
    if not isinstance(path, (str, Path)):
        raise ValueError("path must be a str or pathlib.Path")
    rates = []
    with open(path, encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, strict=True)
        try:
            if next(rows, None) != ["second", "rate_mbps"]:
                raise ValueError("expected header second,rate_mbps")
            for row in rows:
                if len(row) != 2 or row[0] != str(len(rates)):
                    raise ValueError(f"line {rows.line_num}: expected second {len(rates)} and rate")
                value = row[1]
                if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
                    raise ValueError(f"line {rows.line_num}: invalid rate_mbps")
                exact = Decimal(value)
                if exact == exact.to_integral_value():
                    rates.append(int(exact))
                else:
                    rate = float(exact)
                    if not math.isfinite(rate) or Decimal(str(rate)) != exact:
                        raise ValueError(f"line {rows.line_num}: rate loses precision")
                    rates.append(rate)
        except csv.Error as error:
            raise ValueError(f"line {rows.line_num}: malformed CSV") from error
    if not rates:
        raise ValueError("trace needs at least one sample")
    return tuple(rates)
