import unittest
from fractions import Fraction

from ml.environments.oboe_convert import convert, csv_bytes, mbps_text, parse_chunks


class OboeConvertTest(unittest.TestCase):
    def test_constant_chunk_rate(self):
        seconds, data, _ = convert("0 8000\n3000 8000\n")
        self.assertEqual(seconds, [Fraction(1_000_000)] * 3)
        self.assertEqual(data, b"second,rate_mbps\n0,8.000000\n1,8.000000\n2,8.000000\n")

    def test_gap_is_linearly_interpolated(self):
        seconds, _, input_bytes = convert("0 8000\n1000 8000\n2000 16000\n3000 16000\n")
        self.assertEqual(len(seconds), 3)
        self.assertEqual(seconds[1], Fraction(1_500_000))  # mean of 8000 and 16000 kbps over 1 s
        self.assertEqual(sum(seconds), input_bytes + Fraction(1_500_000))  # chunk bytes + gap bytes

    def test_sub_second_tail_dropped(self):
        seconds, _, _ = convert("0 8000\n1500 8000\n")
        self.assertEqual(len(seconds), 1)

    def test_first_chunk_offset_is_origin(self):
        seconds, _, _ = convert("5000 8000\n7000 8000\n")
        self.assertEqual(len(seconds), 2)

    def test_rejects_bad_input(self):
        for text in ("", "0 8000\n", "0 8000\n0 8000\n", "0 8000\n1000 9000\n", "0 8000\n2000 8000\n1000 8000\n3000 8000\n"):
            with self.assertRaises(ValueError):
                parse_chunks(text)

    def test_short_trace_and_rounding(self):
        with self.assertRaises(ValueError):
            convert("0 8000\n500 8000\n")
        self.assertEqual(mbps_text(Fraction(1, 16)), "0.000001")
        self.assertEqual(csv_bytes([Fraction(0)]), b"second,rate_mbps\n0,0.000000\n")


if __name__ == "__main__":
    unittest.main()
