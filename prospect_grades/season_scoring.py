"""Re-score NFL regular seasons under each league's rules (PG-003)."""

import pandas as pd

from ffsim.scoring import DIRECT_KEYS, ScoringSettings, score_raw_stats
from prospect_grades.formats import SKILL_POSITIONS
from prospect_grades.sources import EVENT_STATS


# Raw stat name used by ffsim.scoring -> nflverse season column(s).
SEASON_COLUMNS = {
    "completions": "completions",
    "attempts": "attempts",
    "passing_yards": "passing_yards",
    "passing_tds": "passing_tds",
    "passing_interceptions": "passing_interceptions",
    "sacks_suffered": "sacks_suffered",
    "carries": "carries",
    "rushing_yards": "rushing_yards",
    "rushing_tds": "rushing_tds",
    "receptions": "receptions",
    "receiving_yards": "receiving_yards",
    "receiving_tds": "receiving_tds",
    "fumbles": "fumbles_total",
    "fumbles_lost": "fumbles_lost_total",
    "fumble_recovery_tds": "fumble_recovery_tds",
    "return_tds": "special_teams_tds",
    "kick_return_yards": "kickoff_return_yards",
    "punt_return_yards": "punt_return_yards",
    "two_point_conversions": (
        "passing_2pt_conversions", "rushing_2pt_conversions", "receiving_2pt_conversions",
    ),
}
# Offensive-player stats in DIRECT_KEYS with no source; they score zero (PG-003).
UNSOURCED_STATS = {"special_teams_fumbles_forced", "special_teams_fumbles_recovered"}
OFFENSIVE_PLAYER_STATS = set(SEASON_COLUMNS) | set(EVENT_STATS) | UNSOURCED_STATS
POSITION_ALIASES = {"FB": "RB"}


def check_scoring_supported(format_id, scoring_settings):
    """Stop when a nonzero key needs an offensive stat this data cannot supply."""
    unknown = [
        key for key, value in scoring_settings.items()
        if float(value) and key in DIRECT_KEYS
        and DIRECT_KEYS[key] not in OFFENSIVE_PLAYER_STATS
        and not _is_team_or_kicker_stat(DIRECT_KEYS[key])
    ]
    if unknown:
        raise ValueError(f"{format_id}: no season source for scoring keys {sorted(unknown)}")


def _is_team_or_kicker_stat(stat):
    return stat.startswith(("defense_", "points_allowed", "yards_allowed", "field_goal", "extra_point", "blocked_kicks"))


def skill_season_rows(stats, events):
    """One row per skill player-season with the raw stats ffsim.scoring reads."""
    stats = stats[stats.player_id.notna()].copy()
    stats["position"] = stats.position.replace(POSITION_ALIASES)
    stats = stats[stats.position.isin(SKILL_POSITIONS)]
    rows = pd.DataFrame({
        "gsis_id": stats.player_id.to_numpy(),
        "player_name": stats.player_display_name.to_numpy(),
        "season": stats.season.astype(int).to_numpy(),
        "position": stats.position.to_numpy(),
        "games": stats.games.astype(int).to_numpy(),
    })
    for stat, source in SEASON_COLUMNS.items():
        values = stats[list(source)].fillna(0).sum(axis=1) if isinstance(source, tuple) else stats[source].fillna(0)
        rows[stat] = values.to_numpy()
    rows = rows.merge(events.rename(columns={"player_id": "gsis_id"}), on="gsis_id", how="left", validate="1:1")
    rows[list(EVENT_STATS)] = rows[list(EVENT_STATS)].fillna(0)
    return rows


def score_seasons(rows, league_format):
    check_scoring_supported(league_format.format_id, league_format.scoring_settings)
    settings = ScoringSettings(league_format.scoring_settings)
    stat_columns = [*SEASON_COLUMNS, *EVENT_STATS]
    points = [
        score_raw_stats(stats, position, settings)
        for stats, position in zip(rows[stat_columns].to_dict("records"), rows.position)
    ]
    scored = rows[["gsis_id", "player_name", "season", "position", "games"]].copy()
    scored["format_id"] = league_format.format_id
    scored["points"] = points
    scored["ppg"] = scored.points / scored.games
    return scored
