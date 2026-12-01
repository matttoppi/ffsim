"""Drafted-player sample, identity, and outcome labels (PG-005, PG-006)."""

from datetime import date

import pandas as pd

from prospect_grades.formats import SKILL_POSITIONS
from prospect_grades.sources import FIRST_SEASON
from prospect_grades.tiers import TIER_RANK


OUTCOME_YEARS = 4
TIER_NAMES = {rank: name for name, rank in TIER_RANK.items()}


def season_complete(season, as_of):
    return as_of >= date(season + 1, 2, 15)


def class_mature(draft_class, as_of):
    return season_complete(draft_class + OUTCOME_YEARS - 1, as_of)


def drafted_sample(draft_picks, players):
    """Drafted QB/RB/WR/TE from FIRST_SEASON with a resolved NFL identifier."""
    picks = draft_picks[
        draft_picks.position.isin(SKILL_POSITIONS) & draft_picks.season.ge(FIRST_SEASON)
    ].copy()
    by_pfr = players.dropna(subset=["pfr_id", "gsis_id"]).drop_duplicates("pfr_id").set_index("pfr_id").gsis_id
    picks["gsis_id"] = picks.gsis_id.fillna(picks.pfr_player_id.map(by_pfr))
    career_games = picks.games.fillna(0)
    picks["identity"] = "resolved"
    picks.loc[picks.gsis_id.isna() & career_games.eq(0), "identity"] = "no_nfl_games"
    picks.loc[picks.gsis_id.isna() & career_games.gt(0), "identity"] = "unresolved"
    return picks.rename(columns={"season": "draft_class", "pick": "overall_pick", "pfr_player_name": "player_name"})[
        ["draft_class", "round", "overall_pick", "team", "position", "player_name", "college",
         "age", "gsis_id", "pfr_player_id", "cfb_player_id", "games", "identity"]
    ].reset_index(drop=True)


def build_labels(sample, tiered, as_of):
    """One row per drafted player and format: years 1-4 tiers and labels."""
    seasons = tiered.set_index(["gsis_id", "season"])[["tier", "value", "ppg", "games"]]
    rows = []
    for format_id in tiered.format_id.unique():
        format_seasons = seasons[tiered.format_id.to_numpy() == format_id]
        lookup = format_seasons.to_dict("index")
        for pick in sample.itertuples(index=False):
            years = [pick.draft_class + offset for offset in range(OUTCOME_YEARS)]
            observed = [season for season in years if season_complete(season, as_of)]
            tiers, values = [], []
            for season in observed:
                record = lookup.get((pick.gsis_id, season)) if isinstance(pick.gsis_id, str) else None
                tiers.append(TIER_RANK[record["tier"]] if record else 0)
                values.append(record["value"] if record else 0.0)
            best_two_tiers = sorted(tiers, reverse=True)[:2] + [0, 0]
            best_two_values = sorted(values, reverse=True)[:2] + [0.0, 0.0]
            rows.append({
                **pick._asdict(),
                "format_id": format_id,
                **{
                    f"tier_y{index + 1}": TIER_NAMES[tiers[index]] if index < len(tiers) else "pending"
                    for index in range(OUTCOME_YEARS)
                },
                "starter_seasons": sum(tier >= TIER_RANK["starter"] for tier in tiers),
                "elite_seasons": sum(tier >= TIER_RANK["elite"] for tier in tiers),
                "label_tier": TIER_NAMES[best_two_tiers[1]],
                "starter_hit": int(best_two_tiers[1] >= TIER_RANK["starter"]),
                "elite_hit": int(best_two_tiers[1] >= TIER_RANK["elite"]),
                "value": sum(best_two_values[:2]) / 2,
                "seasons_complete": len(observed),
                "censored": not class_mature(pick.draft_class, as_of),
            })
    return pd.DataFrame(rows)
