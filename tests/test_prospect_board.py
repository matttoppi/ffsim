import gzip
import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from prospect_grades import market, pick_range
from prospect_grades.pick_range import LAST_PICK, PickDistribution, PickRangeModel


def synthetic_pairs(seed=0, classes=range(2014, 2024)):
    """Picks from a known truncated model: log(pick) = 0.1 + log(rank) + N(0, 0.5)."""
    rng = np.random.default_rng(seed)
    rows = []
    for draft_class in classes:
        for position in pick_range.POSITIONS:
            for rank in rng.integers(1, 300, size=40):
                pick = np.exp(0.1 + np.log(rank) + rng.normal(0, 0.5))
                if pick <= LAST_PICK + 0.5:
                    rows.append({"draft_class": draft_class, "position": position, "rank": float(rank),
                                 "pick": int(np.clip(round(pick), 1, LAST_PICK)), "class_last_pick": LAST_PICK})
    return pd.DataFrame(rows)


class DraftProspectSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = mock.patch.dict(os.environ, {"PROSPECT_GRADES_MARKET_DIR": self.directory.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def fake_espn(url, query):
        if "position" in query:
            items = [{"$ref": f"https://espn/athletes/{query['position']}"}] if query["position"] == 1 else []
            return {"items": items}
        if url.endswith("/colleges/194"):
            return {"name": "Ohio State"}
        return {
            "id": "4582818", "displayName": "Test Receiver", "height": 76.0, "weight": 222.0,
            "college": {"$ref": "https://espn/colleges/194"},
            "athlete": {"$ref": "https://espn/college-football/athletes/5079720?lang=en"},
            "attributes": [{"name": "overall", "value": 1.0}, {"name": "rank", "value": 1.0},
                           {"name": "speed", "value": 0.0}],
        }

    def test_saves_skill_prospects_for_the_next_draft_with_a_manifest(self):
        failures = market.snapshot_draft_prospects(date(2026, 12, 1), fetch=self.fake_espn, log=lambda _: None)
        self.assertEqual(failures, [])
        folder = Path(self.directory.name) / "2026-12-01"
        document = json.loads(gzip.decompress((folder / "espn_draft_prospects_2027.json.gz").read_bytes()))
        prospect = document["prospects"][0]
        self.assertEqual((prospect["position"], prospect["overall_rank"], prospect["college"]), ("WR", 1.0, "Ohio State"))
        self.assertEqual(prospect["college_athlete_id"], "5079720")
        self.assertIn("espn_draft_prospects_2027.json.gz", json.loads((folder / "manifest.json").read_text())["files"])

    def test_failure_is_reported_and_empty_list_is_not_saved(self):
        def broken(url, query):
            raise OSError("offline")

        self.assertEqual(market.snapshot_draft_prospects(date(2026, 12, 1), fetch=broken, log=lambda _: None),
                         ["espn_draft_prospects_2027.json"])
        empty = market.snapshot_draft_prospects(date(2026, 12, 1), fetch=lambda url, query: {"items": []}, log=lambda _: None)
        self.assertEqual(empty, [])
        self.assertFalse((Path(self.directory.name) / "2026-12-01" / "espn_draft_prospects_2027.json.gz").exists())

    def test_next_draft_year_turns_over_in_may(self):
        self.assertEqual(market.next_draft_year(date(2027, 4, 30)), 2027)
        self.assertEqual(market.next_draft_year(date(2027, 5, 1)), 2028)


class PickRangeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = PickRangeModel().fit(synthetic_pairs())

    def test_truncated_fit_recovers_the_slope_despite_missing_undrafted_players(self):
        self.assertAlmostEqual(self.model.params[4], 1.0, delta=0.08)
        mean, sigma = self.model.mean_sigma("WR", 50)
        self.assertAlmostEqual(float(sigma[0]), 0.5, delta=0.08)

    def test_late_ranks_go_undrafted_more_often(self):
        self.assertGreater(self.model.p_drafted("WR", 20)[0], 0.99)
        self.assertLess(self.model.p_drafted("WR", 280)[0], self.model.p_drafted("WR", 150)[0])

    def test_common_draws_give_the_same_distribution_and_mark_undrafted(self):
        normals = pick_range.standard_normals(500, 1)
        first = self.model.distribution("RB", 250, normals)
        second = self.model.distribution("RB", 250, normals)
        np.testing.assert_array_equal(first.picks, second.picks)
        self.assertTrue(first.undrafted.any())
        self.assertTrue((first.picks[first.undrafted] == LAST_PICK).all())
        self.assertLessEqual(first.picks.max(), LAST_PICK)

    def test_fixed_pick_distribution(self):
        summary = PickDistribution.fixed(32).summary()
        self.assertEqual((summary["pick_median"], summary["p_undrafted"], summary["p_round_1"]), (32, 0.0, 1.0))


if __name__ == "__main__":
    unittest.main()
