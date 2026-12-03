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

from prospect_grades import (board, board_view, compare_view, experiment, history, history_view, market, pick_range,
                             predraft_measures, private_site, value_model, value_target)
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


def synthetic_value_frame(seed=11, classes=range(2005, 2023), censored_from=2019):
    """Past picks with a league-free outcome that falls with rank and rises with a college input."""
    rng = np.random.default_rng(seed)
    rows = []
    for draft_class in classes:
        for position in ("QB", "RB", "WR", "TE"):
            for pick in range(1, 262, 9):
                rank = float(np.clip(round(pick * np.exp(rng.normal(0, 0.3))), 1, 300))
                share = rng.uniform(0.1, 0.4)
                y = max(0.0, 1.2 - 0.25 * np.log(rank) + 1.5 * (share - 0.25) + rng.normal(0, 0.3))
                tier = "elite" if y > 1.0 else "starter" if y > 0.6 else "contributor" if y > 0.3 else "none"
                rows.append({"draft_class": draft_class, "overall_pick": pick, "position": position,
                             "player_name": f"{position}{draft_class}-{pick}", "y": y, "outcome_tier": tier,
                             "censored": draft_class >= censored_from, "espn_pre_draft_ranking": rank,
                             "college_athlete_id": "1", "age": float(rng.integers(20, 24)),
                             "rec_yards_share": share, "rec_yards_per_team_pass": 10 * share,
                             "scrimmage_yards_per_team_play": 5 * share, "rush_yards_per_game": 100 * share})
    return pd.DataFrame(rows)


class ValueTargetTest(unittest.TestCase):
    def stats(self):
        rows = []
        for position, count in (("QB", 20), ("RB", 40), ("WR", 40), ("TE", 20)):
            for index in range(count):
                rows.append({"player_id": f"{position}{index}", "position": position, "season": 2020,
                             "games": 10, "fantasy_points_ppr": 10.0 * (count - index)})
        rows.append({"player_id": "short", "position": "WR", "season": 2020, "games": 7, "fantasy_points_ppr": 999.0})
        return pd.DataFrame(rows)

    def test_season_value_is_zero_at_the_contributor_line_and_one_at_the_elite_line(self):
        values = value_target.season_values(self.stats()).set_index("player_id")
        self.assertAlmostEqual(values.loc["QB5", "value"], 1.0)    # rank 6: elite line
        self.assertAlmostEqual(values.loc["QB17", "value"], 0.0)   # rank 18: contributor line
        self.assertTrue(1.0 < values.loc["WR0", "value"] <= value_target.VALUE_CAP)
        self.assertEqual((values.loc["WR11", "tier"], values.loc["WR12", "tier"]), ("elite", "starter"))
        self.assertNotIn("short", values.index)  # fewer than 8 games

    def test_outcome_is_the_mean_of_the_two_best_seasons_and_the_second_best_tier(self):
        values = pd.DataFrame({"player_id": "p", "season": [2020, 2021, 2022], "value": [1.5, 0.5, 0.2],
                               "tier": ["elite", "starter", "contributor"], "position": "WR", "ppg": 0.0})
        picks = pd.DataFrame({"draft_class": [2020, 2020], "overall_pick": [1, 2], "gsis_id": ["p", None]})
        out = value_target.player_outcomes(picks, values, date(2026, 12, 1)).set_index("overall_pick")
        self.assertAlmostEqual(out.loc[1, "y"], 1.0)
        self.assertEqual(out.loc[1, "outcome_tier"], "starter")
        self.assertEqual((out.loc[2, "y"], out.loc[2, "outcome_tier"]), (0.0, "none"))
        self.assertFalse(out.loc[1, "censored"])

    def test_incomplete_seasons_do_not_count(self):
        values = pd.DataFrame({"player_id": "p", "season": [2025, 2026], "value": [0.4, 1.8],
                               "tier": ["contributor", "elite"], "position": "WR", "ppg": 0.0})
        picks = pd.DataFrame({"draft_class": [2025], "overall_pick": [1], "gsis_id": ["p"]})
        out = value_target.player_outcomes(picks, values, date(2026, 12, 1)).iloc[0]
        self.assertAlmostEqual(out.y, 0.2)  # 2026 is not complete before 15 February 2027
        self.assertTrue(out.censored)


class ValueModelTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frame = synthetic_value_frame()
        cls.train = cls.frame[~cls.frame.censored]
        cls.model = value_model.ValueModel().fit(cls.train)

    def test_scout_prior_never_rises_as_the_rank_gets_worse(self):
        ranks = np.arange(1, 160)
        for position in ("QB", "RB", "WR", "TE"):
            frame = pd.DataFrame({"position": position, "espn_pre_draft_ranking": ranks})
            self.assertTrue((np.diff(self.model.scout.predict(frame)) <= 1e-9).all(), position)

    def test_grade_is_below_four_has_a_tier_and_ordered_chances(self):
        out = self.model.predict(self.train)
        self.assertTrue(((out.grade >= 0) & (out.grade < 4)).all())
        self.assertTrue((out.p_elite <= out.p_starter + 1e-12).all() and (out.p_starter <= out.p_contributor + 1e-12).all())
        self.assertEqual(set(out.tier) - {name for name, _ in value_model.GRADE_TIERS}, set())

    def test_college_adjustment_is_capped(self):
        out = self.model.predict(self.train.assign(rec_yards_share=5.0, rec_yards_per_team_pass=50.0))
        anchors = self.train.position.map(self.model.anchors)
        self.assertTrue((out.adjustment.abs() <= value_model.ADJUSTMENT_CAP * anchors + 1e-9).all())

    def test_a_better_college_profile_raises_the_grade(self):
        prospect = self.train[self.train.position.eq("WR")].iloc[[0]].assign(espn_pre_draft_ranking=30.0)
        low = self.model.predict(prospect.assign(rec_yards_share=0.12, rec_yards_per_team_pass=1.2)).grade.iloc[0]
        high = self.model.predict(prospect.assign(rec_yards_share=0.38, rec_yards_per_team_pass=3.8)).grade.iloc[0]
        self.assertGreater(high, low)

    def test_capital_grade_falls_with_the_pick(self):
        grades = self.model.capital_grade("WR", [5, 32, 100, 250])
        self.assertTrue((np.diff(grades) < 0).all())

    def test_a_class_is_graded_only_from_classes_known_before_its_draft(self):
        frame = synthetic_value_frame(classes=range(2005, 2016), censored_from=2030)
        first = 2005 + 6 + 3
        graded = value_model.walk_forward(frame, log=lambda _: None)
        changed = frame.copy()
        later = changed.draft_class.ge(first - 3)
        changed.loc[later, "y"] = 0.0
        changed.loc[later, "outcome_tier"] = "none"
        regraded = value_model.walk_forward(changed, log=lambda _: None)
        np.testing.assert_allclose(graded[graded.draft_class.eq(first)].grade, regraded[regraded.draft_class.eq(first)].grade)
        self.assertEqual(int(graded.draft_class.min()), first)


class SharedProfileTest(unittest.TestCase):
    def test_default_keeps_one_coefficient_for_each_position_and_input(self):
        self.assertEqual(value_model.DEFAULT_SPEC.shared_profile_columns, ())

    def test_shared_column_is_the_sum_of_its_position_blocks(self):
        frame = synthetic_value_frame(classes=range(2005, 2010))
        plain = value_model.ProfileInputs().fit(frame)
        shared = value_model.ProfileInputs(shared=("age",)).fit(frame)
        names = [(p, c) for p, columns in value_model.PROFILE.items() for c in columns]
        age = [i for i, (_, column) in enumerate(names) if column == "age"]
        other = [i for i, (_, column) in enumerate(names) if column != "age"]
        full, pooled = plain.transform(frame), shared.transform(frame)
        np.testing.assert_allclose(pooled[:, :len(other)], full[:, other])
        np.testing.assert_allclose(pooled[:, len(other)], full[:, age].sum(axis=1))
        np.testing.assert_array_equal(pooled[:, -1], full[:, -1])

    def test_a_shared_column_outside_the_profile_is_refused(self):
        with self.assertRaises(ValueError):
            value_model.ProfileInputs(shared=("agee",))


class PredraftMeasuresTest(unittest.TestCase):
    def setUp(self):
        self.recruits = pd.DataFrame([
            {"id": 1, "athleteId": 77.0, "year": 2006, "ranking": 40, "name": "Sam Lane", "committedTo": "Ohio",
             "stars": 4, "rating": 0.95},
            {"id": 2, "athleteId": None, "year": 2007, "ranking": 900, "name": "Al Ray", "committedTo": "Iowa",
             "stars": 2, "rating": 0.75},
            {"id": 3, "athleteId": None, "year": 2007, "ranking": 950, "name": "Al Ray", "committedTo": "Utah",
             "stars": 2, "rating": 0.74},
            {"id": 4, "athleteId": None, "year": 2008, "ranking": 5, "name": "Bo Kim Jr.", "committedTo": "Rice",
             "stars": 5, "rating": 0.99},
            {"id": 5, "athleteId": None, "year": 2000, "ranking": 1, "name": "Cy Old", "committedTo": "Rice",
             "stars": 5, "rating": 0.99},
        ])
        self.schools = {10: "Ohio", 20: "Iowa", 30: "Rice"}

    def frame(self, rows):
        return pd.DataFrame(rows, columns=["draft_class", "cfbd_athlete_id", "cfbd_name", "college_team_id"],
                            index=[5, 3, 9, 1][:len(rows)])

    def test_recruit_match_by_id_then_name_and_school_then_unique_name(self):
        frame = self.frame([(2011, 77, "Other Name", 10), (2011, None, "Al Ray", 20), (2012, None, "Bo Kim", 99),
                            (2011, None, "Al Ray", 99)])
        matches = predraft_measures.recruit_matches(frame, self.recruits, self.schools)
        self.assertEqual(list(matches.index), [5, 3, 9, 1])
        self.assertEqual(matches.recruit_rule.tolist()[:3], ["id", "name_and_school", "unique_name"])
        self.assertTrue(pd.isna(matches.recruit_rule.iloc[3]))
        self.assertEqual(matches.recruit_ranking.tolist()[:3], [40, 900, 5])

    def test_recruit_outside_the_signing_window_is_not_matched(self):
        frame = self.frame([(2010, None, "Cy Old", 30), (2014, None, "Sam Lane", 10), (2008, None, "Sam Lane", 10)])
        matches = predraft_measures.recruit_matches(frame, self.recruits, self.schools)
        self.assertTrue(matches.recruit_rule.isna().all())

    def test_combine_join_uses_the_combine_year_and_skips_repeated_names(self):
        combine = pd.DataFrame({"season": [2010, 2010, 2010, 2011], "name_key": ["joeday", "maxfox", "maxfox", "joeday"],
                                "vertical": [38.0, 30.0, 31.0, 40.0]})
        frame = self.frame([(2010, None, "Joe Day Jr.", 1), (2010, None, "Max Fox", 1), (2012, None, "Joe Day", 1)])
        drills = predraft_measures.combine_drills(frame, combine, ["vertical"])
        self.assertEqual(list(drills.index), [5, 3, 9])
        self.assertEqual(drills.vertical.tolist()[0], 38.0)
        self.assertTrue(drills.vertical.iloc[1:].isna().all())

    def test_speed_score_is_about_100_for_a_typical_back(self):
        self.assertAlmostEqual(predraft_measures.speed_score(215, 4.5), 105.0, delta=0.5)


class ScoutScaleTest(unittest.TestCase):
    def test_college_weight_grows_with_the_scout_expectation_and_is_bounded(self):
        scale = value_model.scout_scale([-0.1, 0.0, 0.5, 1.0, 2.0], np.ones(5))
        np.testing.assert_allclose(scale, [0.15, 0.15, 0.575, 1.0, 1.0])


class OutcomeLabelTest(unittest.TestCase):
    def label(self, **row):
        defaults = {"censored": True, "seasons_complete": 2, "outcome_tier": "starter", "best_tier": "elite"}
        return history_view.outcome_label(pd.Series({**defaults, **row}))

    def test_incomplete_careers_show_the_tier_so_far(self):
        self.assertEqual(self.label(), "starter so far (2 of 4)")
        self.assertEqual(self.label(seasons_complete=1, outcome_tier="none"), "elite so far (1 of 4)")
        self.assertEqual(self.label(seasons_complete=0), "pending")
        self.assertEqual(self.label(censored=False, seasons_complete=4), "starter")


class HistoryTest(unittest.TestCase):
    def test_tier_table_uses_mature_classes_only(self):
        graded = pd.DataFrame({
            "tier": ["Elite", "Elite", "Elite"], "censored": [False, False, True],
            "p_starter": [0.8, 0.6, 0.9], "p_elite": [0.3, 0.2, 0.5],
            "outcome_tier": ["elite", "none", "elite"],
        })
        elite = history.tier_table(graded).set_index("tier").loc["Elite"]
        self.assertEqual((elite.players, elite.starter_rate, elite.predicted_starter), (2, 0.5, 0.7))

    def test_past_classes_page_embeds_the_data_safely(self):
        graded = value_model.walk_forward(synthetic_value_frame(classes=range(2005, 2016)), log=lambda _: None)
        graded = graded.assign(player_name="</script>x")
        html = history_view.render(graded, history.tier_table(graded), date(2026, 12, 1))
        self.assertNotIn("</script>x", html)
        self.assertIn("Generational", html)


def tiny_board():
    pool = DescriptiveTest().pool()
    past = pool[["draft_class", "overall_pick", "player_name"]].assign(
        censored=False, grade=3.1, tier="Elite", outcome_tier="starter", y=0.7, p_starter=0.5, p_elite=0.2)
    prospects = pd.DataFrame([{
        "name": "Test Receiver", "position": "WR", "college": "State", "board_rank": 12.0,
        "board_source": "ESPN draft rankings", "board_date": "2026-12-01", "birth_date": "2005-01-01",
        "college_athlete_id": "11", "rec_yards_share": 0.31, "rec_yards_per_team_pass": 2.4,
        "height_in": 74.0, "weight_lb": 200.0,
    }])
    model = value_model.ValueModel().fit(synthetic_value_frame(classes=range(2005, 2013)))
    pick_model = PickRangeModel().fit(synthetic_pairs())
    return board.build_board(date(2026, 12, 1), 2027, prospects, pool, past, model, pick_model,
                             {"prospects": {"source": "test", "snapshot_date": "2026-12-01"}}, draws=200)


class BoardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = tiny_board()

    def test_row_has_scout_college_grade_tier_capital_and_similar(self):
        row = self.document["prospects"][0]
        grade = row["grade"]
        self.assertAlmostEqual(grade["college_adjustment"], round(grade["grade"] - grade["scout_grade"], 2), delta=0.011)
        self.assertIn(grade["tier"], {name for name, _ in value_model.GRADE_TIERS})
        self.assertEqual(row["college_athlete_id"], "11")
        self.assertEqual(set(row["capital_grade_at_pick"]), {str(p) for p in board.FIXED_PICKS})
        self.assertGreater(row["capital_grade_at_pick"]["10"], row["capital_grade_at_pick"]["100"])
        self.assertEqual(len(row["similar"]), board.SIMILAR_COUNT)
        self.assertEqual((row["similar"][0]["tier"], row["similar"][0]["outcome_tier"]), ("Elite", "starter"))
        self.assertIn("percentile", row["subgrades"]["production"][0])
        self.assertEqual(len(self.document["board"]["tiers"]), len(value_model.GRADE_TIERS))

    def test_view_embeds_the_board_safely(self):
        document = json.loads(json.dumps(self.document))
        document["prospects"][0]["name"] = "</script><b>x"
        html = board_view.render(document)
        self.assertNotIn("</script><b>", html)
        self.assertIn("__FROZEN_LABEL__", html)


class CompareViewTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.past = value_model.walk_forward(synthetic_value_frame(classes=range(2005, 2016), censored_from=2015),
                                            log=lambda _: None).assign(player_name=lambda f: f.player_name + "</script>")
        cls.past = cls.past.assign(best_tier=cls.past.outcome_tier, seasons_complete=4)
        cls.document = tiny_board()

    def test_percentile_and_similar_grades_use_the_same_position(self):
        data = compare_view.comparison_data(self.document, self.past)
        for position, block in data["positions"].items():
            past = self.past[self.past.position.eq(position)]
            self.assertEqual(len(block["past"]), len(past))
            for prospect in block["prospects"]:
                expected = (past.grade < prospect["grade"] - 0.005).mean()
                self.assertAlmostEqual(prospect["percentile"], expected, delta=0.05)
                self.assertGreaterEqual(prospect["similar"]["players"], compare_view.MIN_NEIGHBOURS)

    def test_common_scale_never_grades_a_class_with_its_own_outcomes(self):
        frame = synthetic_value_frame(classes=range(2005, 2018), censored_from=2016)
        before = history.common_scale_grades(frame, first_class=2010)
        changed = frame.copy()
        own = changed.draft_class.eq(2012)
        changed.loc[own, "y"] = 0.0
        changed.loc[own, "outcome_tier"] = "none"
        after = history.common_scale_grades(changed, first_class=2010)
        np.testing.assert_allclose(before[before.draft_class.eq(2012)].grade, after[after.draft_class.eq(2012)].grade)
        self.assertFalse(np.allclose(before[before.draft_class.eq(2011)].grade, after[after.draft_class.eq(2011)].grade))
        self.assertEqual(sorted(before.draft_class.unique()), list(range(2010, 2018)))

    def test_similar_grade_window_widens_to_the_nearest_players(self):
        mature = pd.DataFrame({"grade": [0.1, 0.2, 3.9, 3.95, 3.97, 3.98, 3.99, 3.6, 3.5, 3.4],
                               "outcome_tier": ["none"] * 2 + ["elite"] * 8})
        result = compare_view.similar_grade_outcomes(0.15, mature)
        self.assertEqual(result["players"], compare_view.MIN_NEIGHBOURS)
        self.assertEqual(result["elite_rate"], 0.75)

    def test_pages_embed_the_data_safely(self):
        html = compare_view.render(self.document, self.past)
        block = html.split('<script id="compare-data" type="application/json">')[1].split("</script>")[0]
        names = [p["name"] for p in json.loads(block)["positions"]["WR"]["past"]]
        self.assertTrue(names and all(name.endswith("</script>") for name in names))
        self.assertIn("past.html", html)

    def test_closest_past_players_are_nearest_first_with_complete_careers_only(self):
        data = compare_view.comparison_data(self.document, self.past)
        for position, block in data["positions"].items():
            mature = self.past[self.past.position.eq(position) & ~self.past.censored]
            names = set(mature.player_name)
            for prospect in block["prospects"]:
                closest = prospect["closest"]
                self.assertEqual(len(closest), min(compare_view.CLOSEST_COUNT, len(mature)))
                distances = [abs(c["grade"] - prospect["grade"]) for c in closest]
                self.assertEqual(distances, sorted(distances))
                self.assertTrue(all(c["name"] in names for c in closest))
                farthest_kept = max(distances, default=0)
                outside = mature[~mature.player_name.isin([c["name"] for c in closest])]
                self.assertTrue(((outside.grade - prospect["grade"]).abs().round(2) >= round(farthest_kept, 2) - 0.01).all())


class PrivateSiteTest(unittest.TestCase):
    def test_server_binds_to_localhost_and_the_proxy_stays_on_the_tailnet(self):
        calls = []

        def run(command, **_):
            calls.append(command)
            return mock.Mock(stdout=json.dumps({"Self": {"DNSName": "host.example.ts.net."}}))

        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, {"HOME": home}), \
                mock.patch.object(private_site.sys, "platform", "darwin"):
            private_site.ensure_local_server(Path(home) / "site", run=run)
            agent = Path(home) / "Library" / "LaunchAgents" / f"{private_site.AGENT_LABEL}.plist"
            arguments = private_site.plistlib.loads(agent.read_bytes())["ProgramArguments"]
            private_site.ensure_local_server(Path(home) / "site", run=run)
            url = private_site.ensure_tailnet_proxy(run=run)
        self.assertEqual(arguments[arguments.index("--bind") + 1], "127.0.0.1")
        self.assertEqual([c[1] for c in calls if c[0] == "launchctl"], ["bootout", "bootstrap", "kickstart"])
        self.assertFalse(any("funnel" in part for command in calls for part in command))
        self.assertEqual(url, f"https://host.example.ts.net:{private_site.TAILNET_PORT}/")


class FreezeTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        patcher = mock.patch.dict(os.environ, {"PROSPECT_GRADES_BOARD_DIR": self.directory.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.document = BoardTest.document if hasattr(BoardTest, "document") else tiny_board()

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


class ExperimentTest(unittest.TestCase):
    DATA = {"labels.parquet": "a", "inputs.parquet": "b"}

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.log = self.root / "log.jsonl"
        self.frame = synthetic_value_frame(classes=range(2005, 2023), censored_from=2030)

    def tearDown(self):
        self.folder.cleanup()

    def candidate(self, text, name="candidate"):
        path = self.root / f"{name}.py"
        path.write_text(text)
        return experiment.load_candidate(path)

    def test_default_spec_keeps_the_pg016_rank_basis(self):
        frame = pd.DataFrame({"espn_pre_draft_ranking": [1.0, 40.0, 100.0, 180.0, None]})
        b1, b2, outside = value_model.DEFAULT_SPEC.rank_basis(frame)
        capped = np.array([1.0, 40.0, 100.0, 100.0, 100.0])
        np.testing.assert_allclose(b1, np.log(105 / (capped + 5)))
        np.testing.assert_allclose(b2, np.maximum(0, np.log(35 / (capped + 5))))
        np.testing.assert_array_equal(outside, [0, 0, 0, 1, 1])

    def test_practice_set_never_uses_check_or_later_classes(self):
        before = experiment.practice_predictions(self.frame, value_model.DEFAULT_SPEC)
        changed = self.frame.copy()
        later = changed.draft_class.ge(experiment.CHECK_CLASSES[0])
        changed.loc[later, "y"] = 0.0
        changed.loc[later, "outcome_tier"] = "none"
        after = experiment.practice_predictions(changed, value_model.DEFAULT_SPEC)
        self.assertEqual(set(before.draft_class), set(experiment.PRACTICE_CLASSES))
        np.testing.assert_allclose(before.expected, after.expected)

    def test_unknown_spec_field_is_refused(self):
        with self.assertRaises(SystemExit):
            self.candidate("SPEC = {'rank_capp': 250}")

    def test_a_profile_with_the_actual_pick_is_refused(self):
        with self.assertRaises(SystemExit):
            self.candidate("SPEC = {'profile': {'QB': ['age'], 'RB': ['age'], 'WR': ['overall_pick'], 'TE': ['age']}}")

    def test_add_features_gets_shuffled_rows(self):
        seen = {}
        def record(frame):
            seen["rank"] = frame.espn_pre_draft_ranking.to_numpy()
            return frame
        candidate = experiment.Candidate("record", value_model.DEFAULT_SPEC, {}, record, "digest")
        experiment.candidate_frame(self.frame, candidate)
        self.assertFalse(np.array_equal(seen["rank"], self.frame.espn_pre_draft_ranking.to_numpy()))

    def test_checks_stop_when_the_budget_is_used(self):
        candidate = self.candidate("SPEC = {'scale_floor': 1.0}")
        with self.log.open("w") as handle:
            for _ in range(experiment.CHECK_BUDGET):
                handle.write('{"stage": "check", "passed": false}\n')
        with self.assertRaises(SystemExit) as refused:
            experiment.run(self.frame, candidate, "check", self.DATA, "test", self.log)
        self.assertIn("checks", str(refused.exception))

    def test_add_features_does_not_see_the_outcome_and_feeds_the_profile(self):
        candidate = self.candidate(
            "SPEC = {'profile': {'QB': ['rush_yards_per_game'], 'RB': ['rec_yards_share'], 'WR': ['share_copy'],"
            " 'TE': ['rec_yards_per_team_pass']}}\n"
            "def add_features(frame):\n"
            "    assert not {'y', 'outcome_tier', 'overall_pick', 'player_name'} & set(frame.columns)\n"
            "    return frame.assign(share_copy=frame.rec_yards_share)\n")
        featured = experiment.candidate_frame(self.frame, candidate)
        self.assertIn("share_copy", featured)
        self.assertTrue(featured.y.equals(self.frame.y))
        self.assertTrue(featured.overall_pick.equals(self.frame.overall_pick))
        np.testing.assert_array_equal(featured.share_copy, self.frame.rec_yards_share)
        predicted = experiment.practice_predictions(featured, candidate.spec)
        self.assertEqual(len(predicted), int(self.frame.draft_class.isin(experiment.PRACTICE_CLASSES).sum()))

    def test_check_needs_a_passed_practice_run_and_every_try_is_logged(self):
        candidate = self.candidate("SPEC = {'scale_floor': 1.0, 'adjustment_cap': 0.6}")
        with self.assertRaises(SystemExit):
            experiment.run(self.frame, candidate, "check", self.DATA, "test", self.log)
        practice = experiment.run(self.frame, candidate, "practice", self.DATA, "test", self.log)
        self.assertTrue(practice["passed"])
        self.assertGreaterEqual(practice["metrics"]["candidate_wins_share"], experiment.PRACTICE_WIN_SHARE)
        with self.assertRaises(SystemExit):
            experiment.run(self.frame, candidate, "check", {"labels.parquet": "changed", "inputs.parquet": "b"}, "test",
                           self.log)
        check = experiment.run(self.frame, candidate, "check", self.DATA, "test", self.log)
        self.assertEqual((check["try_number"], check["check_number"], check["classes"]), (2, 1, "2014-2022"))
        self.assertEqual(check["win_share_needed"], experiment.CHECK_WIN_SHARE)
        self.assertEqual([entry["stage"] for entry in experiment.read_log(self.log)], ["practice", "check"])


if __name__ == "__main__":
    unittest.main()
