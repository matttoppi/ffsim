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

from prospect_grades import market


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


if __name__ == "__main__":
    unittest.main()
