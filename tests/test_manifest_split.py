"""Specification tests for the S08A route/day split and manifest identity rules."""

import unittest

from scripts.build_dataset_manifest import SEED, assign_splits, describe, long_interval_seconds


class DescribeTests(unittest.TestCase):
    def test_direction_is_merged_into_one_route(self):
        a = describe("norway/tram.jernbanetorget-ljabru/report.2010-12-09_1222CET.log")
        b = describe("norway/tram.ljabru-jernbanetorget/report.2010-12-09_1244CET.log")
        self.assertEqual(a["route_id"], b["route_id"])
        self.assertEqual(a["split_group"], b["split_group"])
        self.assertEqual(a["split_group"], "tram.jernbanetorget-ljabru@2010-12-09")
        self.assertNotEqual(a["trace_id"], b["trace_id"])

    def test_other_day_is_other_group(self):
        a = describe("norway/bus.ljansbakken-oslo/report.2010-09-29_0852CEST.log")
        b = describe("norway/bus.ljansbakken-oslo/report.2010-09-30_1058CEST.log")
        self.assertNotEqual(a["split_group"], b["split_group"])

    def test_ghent_session_is_its_own_group(self):
        a = describe("ghent/logs_all.zip!report_bus_0001.log")
        b = describe("ghent/logs_all.zip!report_bus_0002.log")
        self.assertEqual((a["dataset_id"], a["country"]), ("ghent-4g", "BE"))
        self.assertNotEqual(a["split_group"], b["split_group"])

    def test_unknown_source_is_rejected(self):
        with self.assertRaises(ValueError):
            describe("norway/bus.a-b/other.log")


class AssignTests(unittest.TestCase):
    def groups(self):
        out = {f"bus.x-y@2010-09-{d:02}": ("bus", 1000) for d in range(1, 21)}
        out.update({f"tram.p-q@2010-12-{d:02}": ("tram", 700) for d in range(1, 11)})
        out.update({"ghent.bus.0001": (None, 500), "ghent.car.0002": (None, 400)})
        return out

    def test_deterministic_and_seed_sensitive(self):
        g = self.groups()
        self.assertEqual(assign_splits(g), assign_splits(dict(reversed(list(g.items())))))
        self.assertNotEqual(assign_splits(g), assign_splits(g, seed=SEED + 1))

    def test_ood_never_mixed_and_in_source_never_ood(self):
        split = assign_splits(self.groups())
        self.assertEqual({split["ghent.bus.0001"], split["ghent.car.0002"]}, {"ood_test"})
        self.assertNotIn("ood_test", {v for k, v in split.items() if not k.startswith("ghent")})

    def test_each_stratum_is_close_to_70_15_15_by_seconds(self):
        g = self.groups()
        split = assign_splits(g)
        for stratum, total in (("bus", 20000), ("tram", 7000)):
            share = {s: sum(sec for k, (st, sec) in g.items() if st == stratum and split[k] == s) / total
                     for s in ("train", "validation", "test")}
            self.assertAlmostEqual(share["train"], 0.70, delta=0.06)
            self.assertAlmostEqual(share["validation"], 0.15, delta=0.06)
            self.assertAlmostEqual(share["test"], 0.15, delta=0.06)

    def test_single_group_stratum_goes_to_train(self):
        self.assertEqual(assign_splits({"car.a-b@2011-02-10": ("car", 400)}), {"car.a-b@2011-02-10": "train"})


class LongIntervalTests(unittest.TestCase):
    def test_counts_only_rows_above_threshold(self):
        rows = [f"1 {i} 0 0 100 1000" for i in range(1, 6)] + ["1 99000 0 0 100 30000"]
        self.assertEqual(long_interval_seconds("\n".join(rows).encode()), 30.0)

    def test_regular_trace_has_none(self):
        rows = [f"1 {i} 0 0 100 1000" for i in range(1, 6)]
        self.assertEqual(long_interval_seconds("\n".join(rows).encode()), 0.0)


if __name__ == "__main__":
    unittest.main()
