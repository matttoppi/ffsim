import gzip
import json
import os
import stat
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from prospect_grades import board, board_view, grade_engine, grade_scale, history, history_view, market, pick_range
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


class ProspectInputTest(unittest.TestCase):
    def test_draft_age_uses_first_of_september(self):
        self.assertEqual(board.draft_age("2005-08-31", 2027), 22)
        self.assertEqual(board.draft_age("2005-09-02", 2027), 21)
        self.assertIsNone(board.draft_age(None, 2027))

    def test_supplement_fills_fields_and_adds_ranked_prospects(self):
        prospects = pd.DataFrame([{"name": "Jeremiah Smith", "position": "WR", "board_rank": 1.0,
                                   "board_source": "ESPN draft rankings", "board_date": "2026-12-01"}])
        supplement = pd.DataFrame([
            {"name": "Jeremiah Smith Jr.", "position": "WR", "birth_date": "2005-11-29"},
            {"name": "New Back", "position": "RB", "overall_rank": 60, "source": "consensus", "source_date": "2027-01-10",
             "college_athlete_id": 4433.0},
        ])
        result = board.apply_supplement(prospects, supplement).set_index("name")
        self.assertEqual(result.loc["Jeremiah Smith", "birth_date"], "2005-11-29")
        self.assertEqual((result.loc["New Back", "board_rank"], result.loc["New Back", "board_source"]), (60.0, "consensus"))
        self.assertEqual(result.loc["New Back", "college_athlete_id"], "4433")

    def test_unmatched_supplement_row_needs_a_rank_a_source_and_a_college_link(self):
        prospects = pd.DataFrame([{"name": "A", "position": "WR", "board_rank": 1.0}])
        with self.assertRaises(ValueError):
            board.apply_supplement(prospects, pd.DataFrame([{"name": "B", "position": "RB", "overall_rank": 3}]))
        no_link = {"name": "B", "position": "RB", "overall_rank": 3, "source": "s", "source_date": "2027-01-01"}
        with self.assertRaises(ValueError):
            board.apply_supplement(prospects, pd.DataFrame([no_link]))

    def test_box_scores_for_a_past_date_use_the_newest_saved_file_without_downloading(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch.dict(os.environ, {"PROSPECT_GRADES_DATA_DIR": directory}):
            folder = Path(directory) / "raw" / "espn_box" / "current"
            folder.mkdir(parents=True)
            for day in ("2026-11-20", "2026-12-01", "2026-12-05"):
                (folder / f"player_box_2026_{day}.parquet").write_bytes(b"")

            def no_download(url, path):
                raise AssertionError("a past date must not download")

            chosen = board.current_box_file(2026, date(2026, 12, 3), today=date(2026, 12, 10), download=no_download)
            self.assertEqual(chosen.name, "player_box_2026_2026-12-01.parquet")

            def offline(url, path):
                raise OSError("offline")

            fallback = board.current_box_file(2026, date(2026, 12, 10), today=date(2026, 12, 10), download=offline,
                                              log=lambda _: None)
            self.assertEqual(fallback.name, "player_box_2026_2026-12-05.parquet")

    def test_production_is_the_best_of_the_two_seasons_before_the_draft(self):
        with tempfile.TemporaryDirectory() as directory:
            files = {}
            for season, yards in ((2025, 300.0), (2026, 900.0)):
                frame = pd.DataFrame([
                    {"game_id": 1, "team_id": "7", "athlete_id": "11", "athlete_name": "Receiver",
                     "completions/passingAttempts": None, "passingYards": None, "rushingAttempts": 0,
                     "rushingYards": 0, "receptions": 5, "receivingYards": yards, "receivingTouchdowns": 1},
                    {"game_id": 1, "team_id": "7", "athlete_id": "12", "athlete_name": "Passer",
                     "completions/passingAttempts": "20/30", "passingYards": 1800.0, "rushingAttempts": 30,
                     "rushingYards": 100, "receptions": 0, "receivingYards": 1800.0 - yards, "receivingTouchdowns": 2},
                ])
                files[season] = Path(directory) / f"box_{season}.parquet"
                frame.to_parquet(files[season])
            prospects = pd.DataFrame([{"name": "Receiver", "position": "WR", "college_athlete_id": "11"},
                                      {"name": "Unknown", "position": "WR", "college_athlete_id": "99"}])
            result = board.prospect_production(prospects, files, 2027).set_index("name")
        self.assertAlmostEqual(result.loc["Receiver", "rec_yards_share"], 0.5)
        self.assertEqual(result.loc["Receiver", "college_seasons_used"], 2)
        self.assertIsNone(result.loc["Unknown", "college_athlete_id"])


class DescriptiveTest(unittest.TestCase):
    def test_percentile_direction_and_ties(self):
        self.assertEqual(board.percentile(3, [1, 2, 3, 4], True), 62)
        self.assertEqual(board.percentile(3, [1, 2, 3, 4], False), 38)
        self.assertIsNone(board.percentile(None, [1, 2], True))

    def pool(self, n=60, seed=3):
        rng = np.random.default_rng(seed)
        return pd.DataFrame({
            "draft_class": rng.integers(2005, 2022, n), "overall_pick": np.arange(1, n + 1),
            "player_name": [f"P{i}" for i in range(n)], "position": "WR",
            "espn_pre_draft_ranking": rng.integers(1, 200, n).astype(float),
            "age": rng.integers(20, 24, n).astype(float), "height_in": rng.normal(73, 2, n),
            "weight_lb": rng.normal(200, 10, n), "rec_yards_share": rng.uniform(0.1, 0.4, n),
            "rec_yards_per_team_pass": rng.uniform(1, 3, n), "forty": rng.normal(4.5, 0.1, n),
        })

    def test_similar_prospects_ignore_outcomes(self):
        pool = self.pool()
        prospect = {"position": "WR", "espn_pre_draft_ranking": 20.0, "age": None, "height_in": 74.0,
                    "weight_lb": 205.0, "rec_yards_share": 0.3, "rec_yards_per_team_pass": 2.5}
        first = board.similar_prospects(prospect, pool.assign(label_tier="elite"))
        shuffled = pool.assign(label_tier=np.random.default_rng(9).permutation(["elite", "none"] * 30))
        second = board.similar_prospects(prospect, shuffled)
        self.assertEqual(first.player_name.tolist(), second.player_name.tolist())

    def test_rank_dominates_with_no_other_inputs(self):
        pool = self.pool()
        prospect = {"position": "WR", "espn_pre_draft_ranking": 20.0}
        nearest = board.similar_prospects(prospect, pool, count=1)
        best = pool.iloc[(np.log(pool.espn_pre_draft_ranking) - np.log(20)).abs().argsort()].iloc[0]
        self.assertEqual(nearest.player_name.iloc[0], best.player_name)


class RecordingEngine:
    """Fake engine that records what the board passes to it."""

    def __init__(self, identifier, placeholder=False):
        self.identifier, self.placeholder, self.calls = identifier, placeholder, []

    def grade(self, prospect, picks):
        self.calls.append((dict(prospect), picks))
        value = 1 / (1 + float(np.mean(picks.picks)))
        return {"fmt": {"starter": value, "elite": value / 2}}


def tiny_board(headline, post_draft, **options):
    pool = DescriptiveTest().pool()
    labels = pool[["draft_class", "overall_pick"]].assign(format_id="fmt", censored=False, label_tier="starter")
    prospects = pd.DataFrame([{
        "name": "Test Receiver", "position": "WR", "college": "State", "board_rank": 12.0,
        "board_source": "ESPN draft rankings", "board_date": "2026-12-01", "birth_date": "2005-01-01",
        "college_athlete_id": "11", "rec_yards_share": 0.31, "rec_yards_per_team_pass": 2.4,
        "height_in": 74.0, "weight_lb": 200.0,
    }])
    pick_model = PickRangeModel().fit(synthetic_pairs())
    return board.build_board(date(2026, 12, 1), 2027, prospects, pool, labels, headline, post_draft, pick_model,
                             {"prospects": {"source": "test", "snapshot_date": "2026-12-01"}},
                             [{"format_id": "fmt", "league_name": "Test", "teams": 10}], draws=200, **options)


class BoardContractTest(unittest.TestCase):
    def test_engine_receives_rank_source_date_age_production_and_the_pick_distribution(self):
        headline, post_draft = RecordingEngine("headline"), RecordingEngine("post")
        document = tiny_board(headline, post_draft)
        prospect, picks = headline.calls[0]
        self.assertEqual(prospect["espn_pre_draft_ranking"], 12.0)
        self.assertEqual((prospect["board_source"], prospect["board_date"], prospect["age"]),
                         ("ESPN draft rankings", "2026-12-01", 22))
        self.assertEqual(prospect["rec_yards_share"], 0.31)
        self.assertEqual(len(picks.picks), 200)
        fixed = [p for _, p in post_draft.calls if len(p.picks) == 1]
        self.assertEqual(sorted(int(p.picks[0]) for p in fixed), sorted(board.FIXED_PICKS))
        row = document["prospects"][0]
        self.assertEqual(row["college_athlete_id"], "11")
        self.assertEqual(set(row["draft_capital_at_pick"]), {str(p) for p in board.FIXED_PICKS})
        self.assertEqual(len(row["similar"]), board.SIMILAR_COUNT)
        self.assertEqual(row["similar"][0]["outcome"], {"fmt": "starter"})
        self.assertIn("percentile", row["subgrades"]["production"][0])

    def test_view_embeds_the_board_safely(self):
        document = tiny_board(RecordingEngine("h"), RecordingEngine("p"))
        document["prospects"][0]["name"] = "</script><b>x"
        html = board_view.render(document)
        self.assertNotIn("</script><b>", html)
        self.assertIn("__FROZEN_LABEL__", html)


class FreezeTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = mock.patch.dict(os.environ, {"PROSPECT_GRADES_BOARD_DIR": self.directory.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.document = tiny_board(RecordingEngine("h"), RecordingEngine("p"))

    def tearDown(self):
        for path in Path(self.directory.name).rglob("*"):
            path.chmod(stat.S_IRWXU)

    def test_freeze_writes_read_only_files_and_refuses_a_second_freeze(self):
        html = board_view.render(self.document)
        target, digest = board.freeze(self.document, html, date(2027, 4, 20))
        frozen = json.loads((target / "board.json").read_text())
        self.assertTrue(frozen["board"]["frozen"])
        self.assertEqual(json.loads((target / "freeze.json").read_text())["board.json"], digest)
        self.assertIn("Frozen 2027-04-20", (target / "board.html").read_text())
        self.assertFalse(os.access(target / "board.json", os.W_OK))
        with self.assertRaises(SystemExit):
            board.freeze(self.document, html, date(2027, 4, 20))

    def test_freeze_refuses_a_placeholder_engine(self):
        self.document["board"]["headline_is_placeholder"] = True
        with self.assertRaises(SystemExit):
            board.freeze(self.document, "", date(2027, 4, 21))


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = np.random.default_rng(5)
        rows = []
        for draft_class in range(2005, 2015):
            for pick in range(1, 262, 4):
                rank = float(np.clip(round(pick * np.exp(rng.normal(0, 0.3))), 1, 300))
                hit = rng.random() < 1 / (1 + np.exp(np.log(pick) - 3))
                rows.append({"draft_class": draft_class, "overall_pick": pick, "position": "WR", "format_id": "fmt",
                             "starter_hit": hit, "elite_hit": hit and rng.random() < 0.4,
                             "espn_pre_draft_ranking": rank, "age": float(rng.integers(20, 24)),
                             "college_athlete_id": "1", "rec_yards_share": rng.uniform(0.1, 0.4),
                             "rec_yards_per_team_pass": rng.uniform(1, 3)})
        cls.train = pd.DataFrame(rows)

    def test_draft_capital_grade_falls_with_the_pick(self):
        engine = grade_engine.DraftCapitalModel().fit(self.train)
        early = engine.grade({"position": "WR"}, PickDistribution.fixed(5))["fmt"]["starter"]
        late = engine.grade({"position": "WR"}, PickDistribution.fixed(200))["fmt"]["starter"]
        self.assertGreater(early, late)

    def test_predraft_grade_reads_the_rank_and_ignores_the_slot(self):
        engine = grade_engine.PreDraftModel().fit(self.train)
        prospect = {"position": "WR", "espn_pre_draft_ranking": 10.0, "age": None, "college_athlete_id": "1",
                    "rec_yards_share": 0.3, "rec_yards_per_team_pass": 2.0}
        top = engine.grade(prospect, PickDistribution.fixed(250))["fmt"]
        later = engine.grade(dict(prospect, espn_pre_draft_ranking=150.0), PickDistribution.fixed(5))["fmt"]
        self.assertGreater(top["starter"], later["starter"])
        self.assertTrue(0 <= top["elite"] <= top["starter"] <= 1)
        self.assertFalse(engine.placeholder)


def synthetic_history(seed=11, classes=range(2005, 2023)):
    """Labelled past picks with pre-draft inputs, in the shape of `history.history_frame`."""
    rng = np.random.default_rng(seed)
    rows = []
    for draft_class in classes:
        for position in ("RB", "WR"):
            for pick in range(1, 262, 6):
                rank = float(np.clip(round(pick * np.exp(rng.normal(0, 0.3))), 1, 300))
                hit = bool(rng.random() < 1 / (1 + np.exp(np.log(pick) - 3)))
                rows.append({"draft_class": draft_class, "overall_pick": pick, "position": position,
                             "player_name": f"{position}{draft_class}-{pick}", "format_id": "fmt",
                             "censored": draft_class > 2018, "label_tier": "starter" if hit else None,
                             "starter_hit": hit, "elite_hit": hit and rng.random() < 0.4,
                             "espn_pre_draft_ranking": rank, "age": float(rng.integers(20, 24)),
                             "college_athlete_id": "1", "rec_yards_share": rng.uniform(0.1, 0.4),
                             "rec_yards_per_team_pass": rng.uniform(1, 3),
                             "scrimmage_yards_per_team_play": rng.uniform(0.5, 2)})
    return pd.DataFrame(rows)


class AsIssuedGradeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = synthetic_history()
        cls.grades = history.as_issued_grades(cls.frame, log=lambda _: None)

    def test_a_class_is_graded_only_from_classes_known_before_its_draft(self):
        first = int(self.grades.draft_class.min())
        self.assertEqual(first, 2005 + 6 + 3)  # six training classes, each four seasons old
        changed = self.frame.copy()
        later = changed.draft_class.ge(first - 3)  # outcomes not known at the first graded draft
        changed.loc[later, "starter_hit"] = ~changed.loc[later, "starter_hit"]
        regraded = history.as_issued_grades(changed[changed.draft_class.le(first)], log=lambda _: None)
        before = self.grades[self.grades.draft_class.eq(first)].p_starter.to_numpy()
        after = regraded[regraded.draft_class.eq(first)].p_starter.to_numpy()
        np.testing.assert_allclose(before, after)

    def test_chances_are_probabilities_with_elite_below_starter_on_average(self):
        self.assertTrue(self.grades.p_starter.between(0, 1).all())
        self.assertLess(self.grades.p_elite.mean(), self.grades.p_starter.mean())


class GradeScaleTest(unittest.TestCase):
    def setUp(self):
        values = np.linspace(0, 1, 101)
        self.history = pd.DataFrame({"format_id": "fmt", "draft_class": 2015, "p_starter": values, "p_elite": 0.0})
        self.scale = grade_scale.GradeScale().fit(self.history)

    def test_grade_is_four_times_the_share_below(self):
        self.assertEqual(self.scale.grade("fmt", 0.5, 0.0), (2.0, "Avoid"))
        self.assertEqual(self.scale.grade("fmt", 2.0, 0.0)[0], 4.0)
        self.assertEqual(self.scale.grade("fmt", -1.0, 0.0), (0.0, "Undraftable"))

    def test_tiers_follow_the_bands(self):
        names = [grade_scale.tier_for(share) for share in (0.995, 0.95, 0.85, 0.6, 0.3, 0.1)]
        self.assertEqual(names, [name for name, _ in grade_scale.TIERS])

    def test_classes_before_2014_are_not_in_the_reference(self):
        early = self.history.assign(draft_class=2010, p_starter=5.0)
        scale = grade_scale.GradeScale().fit(pd.concat([self.history, early]))
        self.assertEqual(len(scale.reference["fmt"]), 101)

    def test_tier_table_uses_mature_classes_only(self):
        graded = pd.DataFrame({
            "format_id": "fmt", "tier": ["Elite", "Elite", "Elite"], "censored": [False, False, True],
            "p_starter": [0.8, 0.6, 0.9], "p_elite": [0.3, 0.2, 0.5],
            "starter_hit": [True, False, True], "elite_hit": [False, False, True],
        })
        elite = grade_scale.tier_table(graded).set_index("tier").loc["Elite"]
        self.assertEqual((elite.players, elite.starter_rate, elite.predicted_starter), (2, 0.5, 0.7))

    def test_board_rows_carry_grade_tier_and_past_grades(self):
        past = pd.DataFrame({"format_id": "fmt", "draft_class": 2015, "overall_pick": np.arange(1, 101),
                             "p_starter": np.linspace(0, 0.9, 100), "p_elite": 0.0, "censored": False,
                             "starter_hit": False, "elite_hit": False})
        scale = grade_scale.GradeScale().fit(past)
        graded = grade_scale.grade_history(past, scale)
        document = tiny_board(RecordingEngine("h"), RecordingEngine("p"), scale=scale, graded_history=graded)
        row = document["prospects"][0]
        self.assertEqual(set(row["scale"]["fmt"]), {"grade", "tier"})
        self.assertIn("hit_rates", document["board"]["grade_scale"])

    def test_past_classes_page_embeds_the_data_safely(self):
        graded = grade_scale.grade_history(self.history.assign(
            overall_pick=range(1, 102), player_name="</script>x", position="WR", espn_pre_draft_ranking=None,
            censored=False, label_tier=None, starter_hit=False, elite_hit=False), self.scale)
        html = history_view.render(graded, grade_scale.tier_table(graded), [{"format_id": "fmt", "league_name": "L"}],
                                   date(2026, 12, 1))
        self.assertNotIn("</script>x", html)
        self.assertIn("Generational", html)


if __name__ == "__main__":
    unittest.main()
