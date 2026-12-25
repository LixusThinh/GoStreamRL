import unittest

from ml.environments.starlink_convert import csv_bytes, micro_text, samples, segments

LINE = "2024-04-26 02:33:3{}.{} TP: {} Mbits/sec"


def second(sec, values):
    return [(sec * 10 + i, v) for i, v in enumerate(values)]


class StarlinkConvertTest(unittest.TestCase):
    def test_samples_parse_tp_only(self):
        lines = ["2024-04-26 02:33:35.9 Lt: 19.6 ms", LINE.format(6, 9, "83.8"), LINE.format(7, 0, "0.00")]
        self.assertEqual([v for _, v in samples(lines)], [83_800_000, 0])
        self.assertEqual(list(samples(lines))[1][0] - list(samples(lines))[0][0], 1)

    def test_whole_seconds_are_means(self):
        data = second(100, [10_000_000] * 5 + [20_000_000] * 5) + second(101, [4_000_000] * 10)
        self.assertEqual(segments(data), [(100, [15_000_000, 4_000_000])])

    def test_thin_second_breaks_segment(self):
        data = second(0, [1_000_000] * 10) + second(1, [1_000_000] * 3) + second(2, [2_000_000] * 10)
        self.assertEqual(segments(data), [(0, [1_000_000]), (2, [2_000_000])])

    def test_missing_second_breaks_segment(self):
        data = second(0, [1_000_000] * 10) + second(5, [2_000_000] * 10)
        self.assertEqual(segments(data), [(0, [1_000_000]), (5, [2_000_000])])

    def test_zero_is_kept(self):
        self.assertEqual(segments(second(0, [0] * 10)), [(0, [0])])

    def test_bad_line_and_csv(self):
        with self.assertRaises(ValueError):
            list(samples(["2024-04-26 02:33:36.9 TP: 1.0 Gbits/sec"]))
        with self.assertRaises(ValueError):
            csv_bytes([])
        self.assertEqual(micro_text(83_800_000), "83.800000")
        self.assertEqual(csv_bytes([1]), b"second,rate_mbps\n0,0.000001\n")


if __name__ == "__main__":
    unittest.main()
