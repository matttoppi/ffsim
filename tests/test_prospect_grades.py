import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from prospect_grades import baseline, college, market, model, season_scoring
from prospect_grades.formats import LeagueFormat, load_formats
from prospect_grades.labels import build_labels, class_mature, drafted_sample, season_complete
from prospect_grades.season_scoring import check_scoring_supported, score_seasons
from prospect_grades.sources import EVENT_STATS, reduce_scoring_events
from prospect_grades.tiers import assign_season_tiers, starters_by_position


def league(roster, teams=2, scoring=None, format_id="test"):
    return LeagueFormat(format_id, format_id, teams, tuple(roster), scoring or {"rec": 1.0})


def season_row(gsis_id, position, games=10, **stats):
    row = {"gsis_id": gsis_id, "player_name": gsis_id, "season": 2020, "position": position, "games": games}
    row.update({stat: 0.0 for stat in [*season_scoring.SEASON_COLUMNS, *EVENT_STATS]})
    row.update(stats)
    return row


class StartingSlotTest(unittest.TestCase):
    def test_dedicated_slots_fill_before_flex_and_flex_takes_best_remaining(self):
        fmt = league(["QB", "RB", "WR", "TE", "FLEX", "BN"])
        starters = starters_by_position(
            {"QB": [20, 18, 15], "RB": [15, 14, 13, 5], "WR": [16, 12, 11], "TE": [9, 8]}, fmt
        )
        self.assertEqual(starters, {"QB": 2, "RB": 3, "WR": 3, "TE": 2})

    def test_superflex_doubles_starting_quarterbacks(self):
        ppg = {"QB": [25, 24, 23, 22, 21], "RB": [10, 9, 8], "WR": [10, 9, 8], "TE": [5, 4]}
        one_qb = starters_by_position(ppg, league(["QB", "RB", "WR", "TE"]))
        superflex = starters_by_position(ppg, league(["QB", "RB", "WR", "TE", "SUPER_FLEX"]))
        self.assertEqual(one_qb["QB"], 2)
        self.assertEqual(superflex["QB"], 4)

    def test_unknown_roster_slot_stops_the_build(self):
        with self.assertRaises(ValueError):
            league(["QB", "MYSTERY"]).slot_counts()


class SeasonScoringTest(unittest.TestCase):
    def test_tight_end_premium_applies_only_to_tight_ends(self):
        rows = pd.DataFrame([
            season_row("te", "TE", receptions=10, receiving_yards=100),
            season_row("wr", "WR", receptions=10, receiving_yards=100),
        ])
        scored = score_seasons(rows, league(["TE"], scoring={"rec": 1.0, "rec_yd": 0.1, "bonus_rec_te": 0.5}))
        self.assertEqual(scored.set_index("gsis_id").points.to_dict(), {"te": 25.0, "wr": 20.0})

    def test_long_touchdown_bonus_uses_play_by_play_counts(self):
        rows = pd.DataFrame([season_row("rb", "RB", rushing_tds=2, rushing_tds_40_plus=1)])
        scored = score_seasons(rows, league(["RB"], scoring={"rush_td": 6.0, "rush_td_40p": 2.0}))
        self.assertEqual(scored.points.iloc[0], 14.0)

    def test_scoring_key_without_a_source_stops_the_build(self):
        keys = {**season_scoring.DIRECT_KEYS, "rush_fd": "rushing_first_downs"}
        with mock.patch.object(season_scoring, "DIRECT_KEYS", keys):
            with self.assertRaises(ValueError):
                check_scoring_supported("test", {"rush_fd": 0.5})

    def test_committed_league_formats_are_supported(self):
        for league_format in load_formats():
            check_scoring_supported(league_format.format_id, league_format.scoring_settings)
            self.assertTrue(league_format.slot_counts())

    def test_play_by_play_reduces_to_regular_season_counts(self):
        plays = pd.DataFrame({
            "season_type": ["REG", "REG", "POST", "REG"],
            "pass_touchdown": [1, 0, 1, 0],
            "rush_touchdown": [0, 1, 0, 0],
            "yards_gained": [55, 42, 60, 0],
            "td_player_id": ["wr", "rb", "wr", None],
            "passer_player_id": ["qb", None, "qb", "qb"],
            "interception": [0, 0, 0, 1],
            "return_touchdown": [0, 0, 0, 1],
        })
        events = reduce_scoring_events(plays).set_index("player_id")
        self.assertEqual(events.loc["wr", "receiving_tds_50_plus"], 1)
        self.assertEqual(events.loc["rb", "rushing_tds_40_plus"], 1)
        self.assertEqual(events.loc["qb", "passing_tds_40_plus"], 1)
        self.assertEqual(events.loc["qb", "pick_sixes_thrown"], 1)


class SeasonTierTest(unittest.TestCase):
    def test_short_seasons_have_no_tier_and_ranks_set_tiers(self):
        fmt = league(["RB"], teams=2)
        scored = pd.DataFrame([
            {"gsis_id": name, "season": 2020, "position": "RB", "games": games, "points": ppg * games, "ppg": ppg, "format_id": "test"}
            for name, ppg, games in [("a", 20, 10), ("b", 15, 10), ("c", 12, 10), ("d", 30, 7)]
        ])
        tiers = assign_season_tiers(scored, fmt).set_index("gsis_id")
        self.assertEqual(tiers.tier.to_dict(), {"a": "elite", "b": "starter", "c": "contributor", "d": "none"})
        self.assertEqual(tiers.loc["a", "value"], 5.0)


class LabelTest(unittest.TestCase):
    def tiered(self, seasons):
        return pd.DataFrame([
            {"gsis_id": "p1", "season": season, "tier": tier, "value": value, "ppg": 10.0, "games": 10, "format_id": "f"}
            for season, tier, value in seasons
        ])

    def sample(self, draft_class=2015):
        return pd.DataFrame([{
            "draft_class": draft_class, "round": 1, "overall_pick": 10, "team": "X", "position": "WR",
            "player_name": "p1", "college": "C", "age": 21.0, "gsis_id": "p1", "pfr_player_id": "P1",
            "cfb_player_id": None, "games": 50, "identity": "resolved",
        }])

    def test_label_is_the_second_best_season_and_missing_seasons_count_as_zero(self):
        labels = build_labels(self.sample(), self.tiered([(2015, "elite", 6.0), (2017, "starter", 2.0)]), date(2026, 12, 1))
        row = labels.iloc[0]
        self.assertEqual(row.label_tier, "starter")
        self.assertEqual((row.starter_hit, row.elite_hit), (1, 0))
        self.assertEqual(row.value, 4.0)
        self.assertEqual(row.tier_y2, "none")

    def test_one_elite_season_alone_is_not_a_starter_hit(self):
        labels = build_labels(self.sample(), self.tiered([(2016, "elite", 8.0)]), date(2026, 12, 1))
        self.assertEqual(labels.iloc[0].starter_hit, 0)

    def test_incomplete_seasons_are_pending_and_do_not_count(self):
        labels = build_labels(
            self.sample(draft_class=2025), self.tiered([(2025, "starter", 3.0), (2026, "elite", 9.0)]), date(2026, 12, 1)
        )
        row = labels.iloc[0]
        self.assertEqual((row.tier_y1, row.tier_y2, row.tier_y3), ("starter", "pending", "pending"))
        self.assertEqual((row.elite_seasons, row.value, row.censored), (0, 1.5, True))

    def test_maturity_follows_the_fourth_season(self):
        as_of = date(2026, 12, 1)
        self.assertFalse(season_complete(2026, as_of))
        self.assertTrue(season_complete(2025, as_of))
        self.assertTrue(class_mature(2022, as_of))
        self.assertFalse(class_mature(2023, as_of))
        self.assertTrue(class_mature(2023, date(2027, 2, 15)))


class IdentityTest(unittest.TestCase):
    def test_missing_identifier_is_recovered_or_classified(self):
        picks = pd.DataFrame([
            {"season": 2006, "round": 1, "pick": 5, "team": "A", "gsis_id": None, "pfr_player_id": "R1",
             "cfb_player_id": None, "pfr_player_name": "Recovered", "position": "WR", "college": "C", "age": 22, "games": 40},
            {"season": 2006, "round": 7, "pick": 250, "team": "B", "gsis_id": None, "pfr_player_id": "Z1",
             "cfb_player_id": None, "pfr_player_name": "Never played", "position": "RB", "college": "C", "age": 22, "games": None},
            {"season": 2006, "round": 6, "pick": 200, "team": "B", "gsis_id": None, "pfr_player_id": "U1",
             "cfb_player_id": None, "pfr_player_name": "Unmatched", "position": "TE", "college": "C", "age": 22, "games": 3},
            {"season": 2006, "round": 1, "pick": 1, "team": "A", "gsis_id": "G", "pfr_player_id": "K1",
             "cfb_player_id": None, "pfr_player_name": "Kicker", "position": "K", "college": "C", "age": 22, "games": 90},
        ])
        players = pd.DataFrame({"pfr_id": ["R1"], "gsis_id": ["00-R1"]})
        sample = drafted_sample(picks, players).set_index("player_name")
        self.assertEqual(sample.loc["Recovered", "gsis_id"], "00-R1")
        self.assertEqual(sample.identity.to_dict(), {"Recovered": "resolved", "Never played": "no_nfl_games", "Unmatched": "unresolved"})


class WalkForwardTest(unittest.TestCase):
    def labels(self):
        rng = np.random.default_rng(1)
        rows = []
        for draft_class in range(2005, 2024):
            for pick in range(1, 41):
                rows.append({
                    "format_id": "f", "position": "WR", "draft_class": draft_class, "overall_pick": pick,
                    "starter_hit": int(rng.random() < 0.8 / pick ** 0.5), "censored": draft_class > 2022,
                })
        return pd.DataFrame(rows)

    def test_training_classes_end_four_classes_before_the_target(self):
        self.assertEqual(baseline.training_classes(2014, set(range(2005, 2023))), list(range(2005, 2011)))

    def test_predictions_do_not_use_later_outcomes(self):
        labels = self.labels()
        before = baseline.walk_forward(labels, "starter_hit")
        changed = labels.copy()
        changed.loc[changed.draft_class >= 2011, "starter_hit"] = 1 - changed.starter_hit
        after = baseline.walk_forward(changed, "starter_hit")
        first = before.draft_class.eq(2014)
        np.testing.assert_allclose(before[first].p_capital, after[after.draft_class.eq(2014)].p_capital)
        self.assertEqual(before.draft_class.min(), 2014)

    def test_capital_model_ranks_earlier_picks_higher(self):
        predicted = baseline.walk_forward(self.labels(), "starter_hit")
        one_class = predicted[predicted.draft_class.eq(2020)].sort_values("overall_pick")
        self.assertTrue(one_class.p_capital.is_monotonic_decreasing)


class MarketSnapshotTest(unittest.TestCase):
    def run_snapshot(self, root, fetch, as_of=date(2026, 12, 1)):
        with mock.patch.dict(os.environ, {"PROSPECT_GRADES_MARKET_DIR": root}), mock.patch.object(market.time, "sleep"):
            failures = market.snapshot_market(as_of, "secret-key", fetch=fetch, log=lambda _: None)
        target = Path(root) / as_of.isoformat()
        return failures, sorted(path.name for path in target.iterdir()), json.loads((target / "manifest.json").read_text())

    def test_saves_dated_files_skips_unpublished_lists_and_keeps_saved_files(self):
        calls = []

        def fetch(source, url, query, api_key):
            calls.append(url)
            if source == "fantasycalc":
                return [{"player": {"name": "A"}, "value": 1}]
            if "/2027/" in url and query["type"] == "rookies":
                return {"players": []}
            return {"players": [{"player_name": "A"}], "last_updated": "12/01"}

        with tempfile.TemporaryDirectory() as root:
            failures, saved, manifest = self.run_snapshot(root, fetch)
            first_calls = len(calls)
            self.run_snapshot(root, fetch)

        self.assertEqual(failures, [])
        self.assertIn("fantasypros_rookies_2026_superflex.json.gz", saved)
        self.assertIn("fantasypros_dynasty_2027_1qb.json.gz", saved)
        self.assertIn("fantasycalc_dynasty_superflex_12team.json.gz", saved)
        self.assertNotIn("fantasypros_rookies_2027_1qb.json.gz", saved)
        self.assertFalse(any("secret-key" in json.dumps(entry) for entry in manifest["files"].values()))
        self.assertEqual(len(calls) - first_calls, 2)  # only the unpublished lists are requested again

    def test_one_failed_source_does_not_stop_the_others(self):
        def fetch(source, url, query, api_key):
            if source == "fantasypros":
                raise OSError("down")
            return [{"player": {"name": "A"}, "value": 1}]

        with tempfile.TemporaryDirectory() as root:
            failures, saved, manifest = self.run_snapshot(root, fetch)

        self.assertEqual(len(failures), 8)
        self.assertEqual(saved, ["fantasycalc_dynasty_1qb_10team.json.gz", "fantasycalc_dynasty_superflex_12team.json.gz", "manifest.json"])
        self.assertEqual(len(manifest["files"]), 2)

    def test_rankings_season_starts_in_march(self):
        february = {name for name, *_ in market.market_requests(date(2027, 2, 28))}
        march = {name for name, *_ in market.market_requests(date(2027, 3, 1))}
        self.assertIn("fantasypros_rookies_2027_1qb.json", february)
        self.assertIn("fantasypros_rookies_2028_1qb.json", march)


class CollegeLinkTest(unittest.TestCase):
    def athletes(self):
        return pd.DataFrame([
            {"athlete_id": "11", "season": 2019, "team_id": 99, "athlete_name": "Ja'Marr Chase"},
            {"athlete_id": "22", "season": 2008, "team_id": 59, "athlete_name": "Calvin Johnson Jr."},
            {"athlete_id": "33", "season": 2008, "team_id": 7, "athlete_name": "Chris Smith"},
            {"athlete_id": "34", "season": 2008, "team_id": 7, "athlete_name": "Chris Smith"},
        ])

    def picks(self, **overrides):
        row = {"draft_class": 2021, "overall_pick": 5, "player_name": "Ja'Marr Chase", "cfbd_name": "Ja'Marr Chase",
               "cfbd_athlete_id": "11", "college_team_id": 99}
        row.update(overrides)
        return pd.DataFrame([row])

    def test_college_identifier_is_used_when_it_has_a_recent_season(self):
        linked = college.link_college_athletes(self.picks(), self.athletes())
        self.assertEqual((linked.college_athlete_id[0], linked.college_link[0]), ("11", "college_id"))

    def test_name_and_team_fallback_and_ambiguous_names(self):
        by_name = college.link_college_athletes(self.picks(
            draft_class=2009, player_name="Calvin Johnson", cfbd_name="Calvin Johnson", cfbd_athlete_id="9999999", college_team_id=59,
        ), self.athletes())
        self.assertEqual((by_name.college_athlete_id[0], by_name.college_link[0]), ("22", "name_and_team"))
        ambiguous = college.link_college_athletes(self.picks(
            draft_class=2009, player_name="Chris Smith", cfbd_name="Chris Smith", cfbd_athlete_id=None, college_team_id=7,
        ), self.athletes())
        self.assertIsNone(ambiguous.college_athlete_id[0])
        self.assertEqual(ambiguous.college_link[0], "ambiguous")

    def test_seasons_after_the_window_are_not_used_for_the_link(self):
        late = college.link_college_athletes(self.picks(draft_class=2025), self.athletes())
        self.assertEqual(late.college_link[0], "not_found")


class NestedModelTest(unittest.TestCase):
    def frame(self, effect, seed=3, classes=range(2005, 2015)):
        rng = np.random.default_rng(seed)
        rows = []
        for draft_class in classes:
            for pick in range(1, 81):
                share = rng.normal(0.2, 0.08)
                logit = -np.log(pick) + 1.5 + effect * (share - 0.2) / 0.08
                rows.append({
                    "draft_class": draft_class, "overall_pick": pick, "position": "WR", "format_id": "f",
                    "censored": False, "age": rng.normal(21.5, 1), "rec_yards_share": share,
                    "rec_yards_per_team_pass": share * 10, "college_athlete_id": "x",
                    "hit": int(rng.random() < 1 / (1 + np.exp(-logit))),
                })
        return pd.DataFrame(rows)

    def test_strongest_penalty_reduces_the_full_model_to_the_comparator(self):
        train = self.frame(effect=0.0)
        capital = model.CapitalModel(1.0).fit(train, "hit")
        full = model.FullModel("WR", 1.0, 1e-8).fit(train, "hit")
        np.testing.assert_allclose(full.logit(train), capital.logit(train), atol=1e-3)

    def test_full_model_finds_a_strong_college_signal(self):
        train = self.frame(effect=1.0)
        full = model.FullModel("WR", 1.0, 1.0).fit(train, "hit")
        # params: intercept, age, then two collinear production inputs that share the true effect of 1.0.
        self.assertAlmostEqual(full.params[2] + full.params[3], 1.0, delta=0.3)
        self.assertLess(abs(full.params[1]), 0.3)

    def test_walk_forward_scores_only_classes_with_six_mature_training_classes(self):
        predicted = model.walk_forward(self.frame(effect=0.5, classes=range(2005, 2016)), "hit", "f", ["WR"])
        self.assertEqual(sorted(predicted.draft_class.unique()), [2014, 2015])
        self.assertTrue(predicted.p_model.between(0, 1).all())


class ProjectedRankTest(unittest.TestCase):
    def test_rank_is_capped_at_100_with_one_flag_for_outside_or_unranked(self):
        frame = pd.DataFrame({"espn_pre_draft_ranking": [5.0, 100.0, 150.0, None]})
        values, flag = model.projected_rank_inputs(frame)
        self.assertEqual(values.ravel().tolist(), [5.0, 100.0, 100.0, 100.0])
        self.assertEqual(flag.ravel().tolist(), [0.0, 0.0, 1.0, 1.0])

    def test_predraft_walk_forward_returns_every_comparison(self):
        rng = np.random.default_rng(5)
        rows = []
        for draft_class in range(2005, 2016):
            for pick in range(1, 61):
                rows.append({
                    "draft_class": draft_class, "overall_pick": pick, "position": "WR", "format_id": "f", "censored": False,
                    "espn_pre_draft_ranking": pick + rng.integers(-10, 30) if pick < 50 else (150 if pick % 2 else None),
                    "age": 21.0, "rec_yards_share": rng.normal(0.2, 0.08), "rec_yards_per_team_pass": rng.normal(2, 0.5),
                    "college_athlete_id": "x", "hit": int(rng.random() < 1 / pick ** 0.5),
                })
        predicted = model.predraft_walk_forward(pd.DataFrame(rows), "hit", "f", ["WR"])
        for column in ("p_predraft", "p_projected_pick_only", "p_college_only", "p_actual_pick_only"):
            self.assertTrue(predicted[column].between(0, 1).all(), column)
        self.assertEqual(sorted(predicted.draft_class.unique()), [2014, 2015])


if __name__ == "__main__":
    unittest.main()
