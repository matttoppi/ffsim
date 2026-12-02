"""League-free outcome target (PG-015).

Each qualifying NFL season gets a position-relative value: 0 at the
contributor line, 1 at the elite line (12-team standard cutoffs), capped at 2.
A player's outcome `y` is the mean of the two best season values in NFL years
1-4, and the outcome tier is the tier of the second-best season.
"""

import numpy as np
import pandas as pd

from prospect_grades.labels import OUTCOME_YEARS, class_mature, season_complete
from prospect_grades.sources import stats_file
from prospect_grades.tiers import MIN_GAMES


POSITIONS = ("QB", "RB", "WR", "TE")
# (elite, starter, contributor) ranks by points per game.
CUTOFFS = {"QB": (6, 12, 18), "TE": (6, 12, 18), "RB": (12, 24, 36), "WR": (12, 24, 36)}
TIERS = ("none", "contributor", "starter", "elite")
VALUE_CAP = 2.0


def load_season_stats(seasons):
    frames = []
    for season in seasons:
        frame = pd.read_parquet(stats_file(season), columns=["player_id", "position", "games", "fantasy_points_ppr"])
        frames.append(frame.assign(season=season))
    stats = pd.concat(frames, ignore_index=True).dropna(subset=["player_id"])
    stats["position"] = stats.position.replace({"FB": "RB"})
    return stats[stats.position.isin(POSITIONS)]


def season_values(stats):
    """Value and tier for every qualifying player-season at QB, RB, WR, TE."""
    qualified = stats[stats.games >= MIN_GAMES].copy()
    qualified["ppg"] = qualified.fantasy_points_ppr / qualified.games
    rows = []
    for (season, position), group in qualified.groupby(["season", "position"]):
        elite, starter, contributor = CUTOFFS[position]
        group = group.sort_values("ppg", ascending=False).reset_index(drop=True)
        if len(group) < contributor:
            raise ValueError(f"{season} {position}: only {len(group)} qualifying seasons")
        elite_ppg, contributor_ppg = group.ppg.iloc[elite - 1], group.ppg.iloc[contributor - 1]
        rank = np.arange(1, len(group) + 1)
        group["value"] = ((group.ppg - contributor_ppg) / (elite_ppg - contributor_ppg)).clip(0, VALUE_CAP)
        group["tier"] = np.select([rank <= elite, rank <= starter, rank <= contributor],
                                  ["elite", "starter", "contributor"], "none")
        rows.append(group[["player_id", "season", "position", "ppg", "value", "tier"]])
    return pd.concat(rows, ignore_index=True)


def player_outcomes(picks, values, as_of):
    """`y`, outcome tier, and censoring for each pick (gsis_id may be missing: a true zero)."""
    by_player = {key: group for key, group in values.groupby("player_id")}
    rows = []
    for pick in picks.itertuples(index=False):
        seasons = [pick.draft_class + offset for offset in range(OUTCOME_YEARS)]
        complete = [s for s in seasons if season_complete(s, as_of)]
        history = by_player.get(pick.gsis_id) if isinstance(pick.gsis_id, str) else None
        found = history[history.season.isin(complete)] if history is not None else pd.DataFrame(columns=["value", "tier"])
        values_by_season = list(found.value) + [0.0] * (len(complete) - len(found))
        tiers = sorted((TIERS.index(t) for t in found.tier), reverse=True) + [0] * (len(complete) - len(found))
        best_two = sorted(values_by_season, reverse=True)[:2] + [0.0, 0.0]
        rows.append({
            "draft_class": pick.draft_class,
            "overall_pick": pick.overall_pick,
            "y": float(np.mean(best_two[:2])),
            "outcome_tier": TIERS[tiers[1]] if len(tiers) > 1 else "none",
            "best_tier": TIERS[tiers[0]] if tiers else "none",
            "seasons_complete": len(complete),
            "censored": not class_mature(pick.draft_class, as_of),
        })
    return pd.DataFrame(rows)
