"""Independent specification tests for normalized CSV trace loading."""

from decimal import (
    Clamped,
    Decimal,
    Inexact,
    Overflow,
    ROUND_DOWN,
    Rounded,
    Underflow,
    getcontext,
    setcontext,
)
from fractions import Fraction
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from ml.agents.baselines import FixedPolicy, LinearBufferPolicy, ThroughputPolicy
from ml.agents.bola import NominalBolaPolicy
from ml.environments.abr import ABREnvironment
from ml.environments.trace_clock import TraceExhausted, finish_time_exact_s, finish_time_s
from ml.environments.trace_csv import load_trace_csv
from ml.evaluation.paired import Scenario, compare_baselines
from ml.evaluation.rollout import run_policy


class TestLoadTraceCsv(unittest.TestCase):
    def _write_bytes(self, directory: Path, filename: str, payload: bytes) -> Path:
        path = directory / filename
        path.write_bytes(payload)
        return path

    def test_valid_utf8_bom_line_endings_quoted_fields_and_path_types(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            variants = [
                (
                    "lf_no_bom.csv",
                    b"second,rate_mbps\n0,0\n1,2.00\n2,0.30\n3,1.2500\n",
                ),
                (
                    "crlf_with_bom.csv",
                    b"\xef\xbb\xbfsecond,rate_mbps\r\n0,0.00\r\n1,002.0\r\n2,00.300\r\n3,1.25\r\n",
                ),
                (
                    "no_trailing_newline.csv",
                    b"second,rate_mbps\n0,00\n1,2\n2,0.3\n3,1.25",
                ),
                (
                    "quoted_csv_fields.csv",
                    b'"second","rate_mbps"\r\n"0","0"\r\n"1","2.00"\r\n"2","0.3"\r\n"3","1.25"\r\n',
                ),
            ]
            for filename, payload in variants:
                with self.subTest(variant=filename):
                    path = self._write_bytes(root, filename, payload)
                    from_path = load_trace_csv(path)
                    from_str = load_trace_csv(str(path))

                    self.assertIsInstance(from_path, tuple)
                    self.assertEqual(from_path, from_str)
                    self.assertEqual(from_path, (0, 2, 0.3, 1.25))
                    self.assertEqual(
                        tuple(type(v) for v in from_path),
                        (int, int, float, float),
                    )
                    # Input file must remain untouched.
                    self.assertEqual(path.read_bytes(), payload)

    def test_single_row_and_exact_integer_vs_fractional_precision_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Minimal valid trace: single outage sample (0 Mbps).
            single = self._write_bytes(root, "single_zero.csv", b"second,rate_mbps\n0,0.000\n")
            res_single = load_trace_csv(single)
            self.assertEqual(res_single, (0,))
            self.assertIs(type(res_single[0]), int)

            # Large exact integers exceeding float53, 28-digit Decimal, and float64 max,
            # alongside exact round-trip fractional floats (including subnormal 5e-324).
            int_53_plus_1 = (1 << 53) + 1  # 9007199254740993
            int_31_digits = 10**30 + 1
            int_400_digits = 10**400
            subnormal_str = "0." + ("0" * 323) + "5"

            csv_text = (
                "second,rate_mbps\n"
                f"0,{int_53_plus_1}.00\n"
                f"1,{int_31_digits}.000\n"
                f"2,{int_400_digits}.00\n"
                "3,0.00001\n"
                "4,0.30000000000000004\n"
                "5,1.234567890123456\n"
                f"6,{subnormal_str}\n"
            )
            path = self._write_bytes(root, "precision_ok.csv", csv_text.encode("utf-8"))
            rates = load_trace_csv(path)
            self.assertEqual(
                rates,
                (
                    int_53_plus_1,
                    int_31_digits,
                    int_400_digits,
                    1e-5,
                    0.30000000000000004,
                    1.234567890123456,
                    5e-324,
                ),
            )
            self.assertEqual(
                tuple(type(v) for v in rates),
                (int, int, int, float, float, float, float),
            )

            # Every accepted fractional float must preserve its exact decimal value via str().
            for raw, parsed in (
                ("0.00001", rates[3]),
                ("0.30000000000000004", rates[4]),
                ("1.234567890123456", rates[5]),
                (subnormal_str, rates[6]),
            ):
                self.assertEqual(Decimal(str(parsed)), Decimal(raw))

    def test_precision_loss_underflow_and_overflow_fractional_values_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bad_rates = [
                ("round_to_one", "1.00000000000000001"),
                ("round_to_0_3", "0.30000000000000001"),
                ("too_many_digits", "1.234567890123456789"),
                ("silent_underflow_to_zero", "0." + ("0" * 325) + "1"),
                ("fractional_overflow_to_inf", "1" + ("0" * 309) + ".5"),
            ]
            for label, bad_rate in bad_rates:
                with self.subTest(case=label):
                    payload = f"second,rate_mbps\n0,{bad_rate}\n".encode("utf-8")
                    path = self._write_bytes(root, f"{label}.csv", payload)
                    with self.assertRaises(ValueError):
                        load_trace_csv(path)
                    self.assertEqual(path.read_bytes(), payload)

    def test_global_decimal_context_mutation_does_not_affect_loading(self) -> None:
        saved = getcontext().copy()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            int_31 = 10**30 + 1
            payload = (
                "second,rate_mbps\n"
                f"0,{int_31}.00\n"
                "1,0.30000000000000004\n"
                "2,1.234567890123456\n"
            ).encode("utf-8")
            path = self._write_bytes(root, "ctx.csv", payload)
            try:
                hostile = saved.copy()
                hostile.prec = 3
                hostile.rounding = ROUND_DOWN
                hostile.Emax = 9
                hostile.Emin = -9
                for trap in (Inexact, Rounded, Clamped, Underflow, Overflow):
                    hostile.traps[trap] = True
                setcontext(hostile)

                rates = load_trace_csv(path)
                self.assertEqual(rates, (int_31, 0.30000000000000004, 1.234567890123456))
                self.assertEqual(tuple(type(v) for v in rates), (int, float, float))
                self.assertEqual(getcontext().prec, 3)
                self.assertEqual(getcontext().rounding, ROUND_DOWN)
                self.assertTrue(getcontext().traps[Inexact])
            finally:
                setcontext(saved)

    def test_invalid_csv_headers_timestamps_units_blank_lines_and_strict_quotes(self) -> None:
        invalid_payloads = [
            ("empty_file", b""),
            ("bom_only", b"\xef\xbb\xbf"),
            ("header_only", b"second,rate_mbps\n"),
            ("double_bom", b"\xef\xbb\xbf\xef\xbb\xbfsecond,rate_mbps\n0,1\n"),
            ("bom_in_row", b"second,rate_mbps\n\xef\xbb\xbf0,1\n"),
            ("header_case", b"Second,rate_mbps\n0,1\n"),
            ("header_spaces", b" second,rate_mbps\n0,1\n"),
            ("header_trailing_space", b"second,rate_mbps \n0,1\n"),
            ("header_swapped", b"rate_mbps,second\n0,1\n"),
            ("header_extra_col", b"second,rate_mbps,extra\n0,1,2\n"),
            ("header_missing_col", b"second\n0\n"),
            ("leading_blank_line", b"\nsecond,rate_mbps\n0,1\n"),
            ("blank_after_header", b"second,rate_mbps\n\n0,1\n"),
            ("blank_between_rows", b"second,rate_mbps\n0,1\n\n1,2\n"),
            ("trailing_blank_line", b"second,rate_mbps\n0,1\n\n"),
            ("comment_line", b"# comment\nsecond,rate_mbps\n0,1\n"),
            ("row_missing_col", b"second,rate_mbps\n0\n"),
            ("row_extra_col", b"second,rate_mbps\n0,1,2\n"),
            ("row_trailing_comma", b"second,rate_mbps\n0,1,\n"),
            ("start_at_one", b"second,rate_mbps\n1,2.0\n"),
            ("missing_sample_gap", b"second,rate_mbps\n0,1.0\n2,2.0\n"),
            ("duplicate_timestamp_0", b"second,rate_mbps\n0,1.0\n0,2.0\n"),
            ("duplicate_timestamp_1", b"second,rate_mbps\n0,1.0\n1,2.0\n1,3.0\n"),
            ("out_of_order_timestamps", b"second,rate_mbps\n0,1.0\n2,2.0\n1,3.0\n"),
            ("timestamp_leading_zero", b"second,rate_mbps\n00,1.0\n"),
            ("timestamp_01", b"second,rate_mbps\n0,1.0\n01,2.0\n"),
            ("timestamp_decimal", b"second,rate_mbps\n0.0,1.0\n"),
            ("timestamp_plus", b"second,rate_mbps\n+0,1.0\n"),
            ("timestamp_space", b"second,rate_mbps\n 0,1.0\n"),
            ("timestamp_trailing_space", b"second,rate_mbps\n0 ,1.0\n"),
            ("timestamp_arabic_digit", "second,rate_mbps\n\u0660,1.0\n".encode("utf-8")),
            ("rate_empty", b"second,rate_mbps\n0,\n"),
            ("rate_leading_space", b"second,rate_mbps\n0, 1.5\n"),
            ("rate_trailing_space", b"second,rate_mbps\n0,1.5 \n"),
            ("rate_negative", b"second,rate_mbps\n0,-1.5\n"),
            ("rate_negative_zero", b"second,rate_mbps\n0,-0\n"),
            ("rate_plus_sign", b"second,rate_mbps\n0,+1.5\n"),
            ("rate_scientific_e", b"second,rate_mbps\n0,1e2\n"),
            ("rate_scientific_neg", b"second,rate_mbps\n0,1.5E-1\n"),
            ("rate_leading_dot", b"second,rate_mbps\n0,.5\n"),
            ("rate_trailing_dot", b"second,rate_mbps\n0,5.\n"),
            ("rate_double_dot", b"second,rate_mbps\n0,1.2.3\n"),
            ("rate_underscore", b"second,rate_mbps\n0,1_000\n"),
            ("rate_unit_mbps", b"second,rate_mbps\n0,1.5Mbps\n"),
            ("rate_unit_kbps", b"second,rate_mbps\n0,1500kbps\n"),
            ("rate_nan", b"second,rate_mbps\n0,nan\n"),
            ("rate_inf", b"second,rate_mbps\n0,inf\n"),
            ("rate_unicode_digits", "second,rate_mbps\n0,\u0661.\u0665\n".encode("utf-8")),
            ("rate_fullwidth_digit", "second,rate_mbps\n0,\uff12\n".encode("utf-8")),
            ("semicolon_delimiter", b"second;rate_mbps\n0;1.5\n"),
            ("strict_csv_unclosed_quote", b'second,rate_mbps\n0,"1.5\n'),
            ("strict_csv_char_after_quote", b'second,rate_mbps\n"0"x,1.5\n'),
            ("invalid_utf8_bytes", b"second,rate_mbps\n0,\xff\xfe\n"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for label, payload in invalid_payloads:
                with self.subTest(case=label):
                    path = self._write_bytes(root, f"{label}.csv", payload)
                    with self.assertRaises(ValueError):
                        load_trace_csv(path)
                    self.assertEqual(path.read_bytes(), payload)

    def test_invalid_path_types_and_io_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            valid_file = self._write_bytes(root, "valid.csv", b"second,rate_mbps\n0,1.5\n")

            class CustomPathLike:
                def __fspath__(self) -> str:
                    return str(valid_file)

            bad_paths = [
                ("None", None),
                ("int_invalid_fd", 123),
                ("bytes_missing", b"trace.csv"),
                ("bytes_existing_file", str(valid_file).encode("utf-8")),
                ("custom_pathlike_existing", CustomPathLike()),
                ("list", [str(valid_file)]),
                ("StringIO", io.StringIO("second,rate_mbps\n0,1.5\n")),
                ("SimpleNamespace", SimpleNamespace()),
            ]
            for label, bad_path in bad_paths:
                with self.subTest(bad_path=label):
                    with self.assertRaises(ValueError):
                        load_trace_csv(bad_path)  # type: ignore[arg-type]

            # Passing bool (subclass of int: False=0 stdin, True=1 stdout) must raise ValueError
            # without touching standard file descriptors. Run isolated to protect the test runner.
            for label, expr, stdin_data in (
                ("bool_true", "True", None),
                ("bool_false", "False", "second,rate_mbps\n0,2.5\n"),
            ):
                with self.subTest(bad_path=label):
                    proc = subprocess.run(
                        [
                            sys.executable,
                            "-B",
                            "-c",
                            (
                                "from ml.environments.trace_csv import load_trace_csv\n"
                                "try:\n"
                                f"    load_trace_csv({expr})\n"
                                "except ValueError:\n"
                                "    print('VAL_ERR_OK')\n"
                                "else:\n"
                                "    raise SystemExit(2)\n"
                            ),
                        ],
                        input=stdin_data,
                        stdin=subprocess.DEVNULL if stdin_data is None else None,
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
                    self.assertEqual(proc.stdout.strip(), "VAL_ERR_OK")

            # Passing an open OS file descriptor integer must raise ValueError and leave fd open.
            fd = os.open(str(valid_file), os.O_RDONLY)
            try:
                with self.subTest(bad_path="open_int_fd"):
                    with self.assertRaises(ValueError):
                        load_trace_csv(fd)  # type: ignore[arg-type]
                    # Verify the caller's file descriptor was not closed.
                    os.fstat(fd)
            finally:
                try:
                    os.close(fd)
                except OSError:
                    pass

            missing = root / "does_not_exist.csv"
            with self.assertRaises(FileNotFoundError):
                load_trace_csv(missing)
            with self.assertRaises(FileNotFoundError):
                load_trace_csv(str(missing))

            # Opening a directory must propagate OSError (not converted to ValueError).
            with self.assertRaises(OSError):
                load_trace_csv(root)

    def test_integration_with_s01_trace_clock_offsets_outages_and_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 0.3 Mbps (37_500 B/s), outage, 1.2 Mbps (150_000 B/s), outage, 2 Mbps (250_000 B/s).
            payload = (
                "\ufeffsecond,rate_mbps\r\n"
                "0,0.30\r\n"
                "1,0.00\r\n"
                "2,1.2\r\n"
                "3,0\r\n"
                "4,2.00\r\n"
            ).encode("utf-8")
            path = self._write_bytes(root, "s01_trace.csv", payload)
            rates = load_trace_csv(path)
            self.assertEqual(rates, (0.3, 0, 1.2, 0, 2))

            # From start_s = 1/3:
            # [1/3, 1): (2/3) * 37_500 = 25_000 B -> finish = 1 (before outage [1, 2))
            # [2, 3): 150_000 B -> cumulative 175_000 B -> finish = 3 (before outage [3, 4))
            # [4, 5): 250_000 B -> cumulative 425_000 B -> finish = 5 (exact trace end)
            start = Fraction(1, 3)
            self.assertEqual(finish_time_exact_s(rates, start, 25_000), Fraction(1))
            self.assertEqual(
                finish_time_exact_s(rates, start, 25_001),
                Fraction(2) + Fraction(1, 150_000),
            )
            self.assertEqual(finish_time_exact_s(rates, start, 175_000), Fraction(3))
            self.assertEqual(
                finish_time_exact_s(rates, start, 175_001),
                Fraction(4) + Fraction(1, 250_000),
            )
            self.assertEqual(finish_time_exact_s(rates, start, 425_000), Fraction(5))
            with self.assertRaises(TraceExhausted):
                finish_time_exact_s(rates, start, 425_001)

            # Zero-byte request at exact trace end succeeds; 1 byte fails.
            self.assertEqual(finish_time_exact_s(rates, Fraction(5), 0), Fraction(5))
            with self.assertRaises(TraceExhausted):
                finish_time_exact_s(rates, Fraction(5), 1)

            # Sequential split matches single download across outages.
            t1 = finish_time_exact_s(rates, start, 25_000)
            t2 = finish_time_exact_s(rates, t1, 150_000)
            t3 = finish_time_exact_s(rates, t2, 250_000)
            self.assertEqual((t1, t2, t3), (Fraction(1), Fraction(3), Fraction(5)))
            self.assertAlmostEqual(finish_time_s(rates, 0.0, 37_500), 1.0, places=9)

            # Counterexample: 2**53 + 1 written with .00 must stay exact int so it does NOT lose
            # 125_000 bytes and jump across the outage at [1, 2).
            huge_int = (1 << 53) + 1
            huge_path = self._write_bytes(
                root,
                "huge_int_outage.csv",
                f"second,rate_mbps\n0,{huge_int}.00\n1,0\n2,1\n".encode("utf-8"),
            )
            huge_rates = load_trace_csv(huge_path)
            self.assertIs(type(huge_rates[0]), int)
            self.assertEqual(
                finish_time_exact_s(huge_rates, 0, huge_int * 125_000),
                Fraction(1),
            )
            self.assertEqual(
                finish_time_exact_s(huge_rates, 0, huge_int * 125_000 + 1),
                Fraction(2) + Fraction(1, 125_000),
            )

    def test_integration_with_s07_paired_evaluation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Trace 1: 2-segment scenario with fractional offset 1/2 where all 4 policies diverge.
            t1_vals = ["2.00", "2", "2.0"] + ["0.00"] * 17 + ["4.0"] * 10
            p1 = self._write_bytes(
                root,
                "t1.csv",
                ("\ufeffsecond,rate_mbps\r\n" + "".join(f"{i},{v}\r\n" for i, v in enumerate(t1_vals))).encode("utf-8"),
            )
            # Trace 2: 3-segment scenario with decimal rates and outage, completed by all 4.
            t2_vals = ["1.2", "0.3", "0", "0", "2.5", "2.5", "2.5", "2.5", "2.5", "2.5"]
            p2 = self._write_bytes(
                root,
                "t2.csv",
                ("second,rate_mbps\n" + "".join(f"{i},{v}\n" for i, v in enumerate(t2_vals))).encode("utf-8"),
            )
            # Trace 3: Only ThroughputPolicy exhausts at segment 1 by +1 byte; other 3 complete.
            t3_vals = ["0", "0", "0", "4.00", "1.0"]
            p3 = self._write_bytes(
                root,
                "t3.csv",
                ("second,rate_mbps\n" + "".join(f"{i},{v}\n" for i, v in enumerate(t3_vals))).encode("utf-8"),
            )

            rates_1 = load_trace_csv(p1)
            rates_2 = load_trace_csv(p2)
            rates_3 = load_trace_csv(p3)

            segs_1 = [
                ([500_000, 900_000, 1_200_000, 1_500_000, 2_000_000, 2_500_000], 16),
                ([125_000, 250_000, 500_000, 750_000, 1_000_000, 1_500_000], 4),
            ]
            segs_2 = [
                ([150_000, 300_000, 450_000, 600_000, 750_000, 900_000], 4),
                ([37_500, 75_000, 150_000, 225_000, 300_000, 450_000], 4),
                ([100_000, 200_000, 300_000, 400_000, 500_000, 600_000], 4),
            ]
            segs_3 = [
                ([500_000, 600_000, 700_000, 800_000, 900_000, 1_000_000], 4),
                ([125_000, 125_001, 200_000, 300_000, 400_000, 500_000], 4),
            ]

            scenarios_csv = [
                Scenario("csv_short", rates_1, segs_1, start_s=Fraction(1, 2), capacity_s=30),
                Scenario("csv_decimal", rates_2, segs_2, start_s=Fraction(1, 4), capacity_s=30),
                Scenario("csv_partial", rates_3, segs_3, start_s=0, capacity_s=30),
            ]
            scenarios_mem = [
                Scenario("csv_short", (2, 2, 2) + (0,) * 17 + (4,) * 10, segs_1, start_s=Fraction(1, 2), capacity_s=30),
                Scenario("csv_decimal", (1.2, 0.3, 0, 0, 2.5, 2.5, 2.5, 2.5, 2.5, 2.5), segs_2, start_s=Fraction(1, 4), capacity_s=30),
                Scenario("csv_partial", (0, 0, 0, 4, 1), segs_3, start_s=0, capacity_s=30),
            ]

            comp_csv = compare_baselines(scenarios_csv)
            comp_mem = compare_baselines(scenarios_mem)
            self.assertEqual(comp_csv, comp_mem)
            self.assertEqual(comp_csv.matched_names, ("csv_short", "csv_decimal"))

            rows_by_key = {(r.scenario, r.policy): r for r in comp_csv.rows}
            tp_partial = rows_by_key[("csv_partial", "ThroughputPolicy")]
            self.assertIsNone(tp_partial.episode)
            self.assertEqual(tp_partial.exhausted_at, 1)

            # Verify exact hand-computed results on csv_short and cross-check every row against run_policy.
            self.assertEqual(rows_by_key[("csv_short", "FixedPolicy")].episode.bitrates_kbps, (300, 300))
            self.assertEqual(rows_by_key[("csv_short", "ThroughputPolicy")].episode.bitrates_kbps, (300, 1200))
            self.assertEqual(rows_by_key[("csv_short", "LinearBufferPolicy")].episode.bitrates_kbps, (300, 2850))
            self.assertEqual(rows_by_key[("csv_short", "NominalBolaPolicy")].episode.bitrates_kbps, (300, 750))

            expected_counts = {
                "FixedPolicy": (3, 0, 2),
                "ThroughputPolicy": (2, 1, 2),
                "LinearBufferPolicy": (3, 0, 2),
                "NominalBolaPolicy": (3, 0, 2),
            }
            for summary in comp_csv.summaries:
                self.assertEqual(
                    (summary.completed, summary.exhausted, summary.matched),
                    expected_counts[summary.policy],
                )

            for sc in scenarios_csv:
                for cls in (FixedPolicy, ThroughputPolicy, LinearBufferPolicy, NominalBolaPolicy):
                    row = rows_by_key[(sc.name, cls.__name__)]
                    env = ABREnvironment(sc.rates_mbps, sc.segments, start_s=sc.start_s, capacity_s=sc.capacity_s)
                    try:
                        ref = run_policy(env, cls())
                    except TraceExhausted:
                        self.assertIsNone(row.episode)
                        self.assertEqual(row.exhausted_at, env.observation.segment_index)
                    else:
                        self.assertIsNone(row.exhausted_at)
                        self.assertEqual(row.episode, ref)


if __name__ == "__main__":
    unittest.main()
