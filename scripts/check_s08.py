"""Exercise the processed trace format and replay it without external data."""

from fractions import Fraction
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ml.environments.trace_csv import load_trace_csv
from ml.environments.trace_clock import finish_time_exact_s
from ml.evaluation.paired import Scenario, compare_baselines


def main():
    header = "second,rate_mbps\n"
    with TemporaryDirectory() as root:
        path = Path(root) / "sample.csv"
        path.write_text(header + "0,0.50\n1,0\n2,2\n", encoding="utf-8-sig")
        rates = load_trace_csv(path)
        if rates != (0.5, 0, 2):
            raise AssertionError(rates)
        offset = Fraction(1, 2)
        if finish_time_exact_s(rates, offset, 156250) != Fraction(5, 2):
            raise AssertionError("expected 31250 bytes before outage and 125000 after")
        video = [([156250] * 6, 1)]
        report = compare_baselines([Scenario("sample", rates, video, offset)])
        if len(report.rows) != 4 or any(s.mean_startup_s != 2 for s in report.summaries):
            raise AssertionError(report)
        invalid = ["", "second,kbps\n0,1", header]
        invalid += [header + body for body in (
            "1,1", "0,1\n2,1", "0,1\n0,1", "0,-1", "0,NaN", "0,inf", "0,1,2",
            "0,", "0,1\n\n", "0,1e3", "0,0.10000000000000001", '0,"1',
        )]
        for data in invalid:
            path.write_text(data, encoding="utf-8")
            try:
                load_trace_csv(path)
            except ValueError:
                continue
            raise AssertionError(data)
    print(f"PASS outage, fractional offset, four policies and {len(invalid)} invalid inputs")


if __name__ == "__main__":
    main()
