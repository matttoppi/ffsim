"""Pre-draft inputs for each drafted player (PG-009).

Every join uses information known at the draft: the draft class and pick, the
college draft record, and college seasons before the draft year. Nothing here
reads an NFL outcome or an NFL-only identifier.
"""

import re
import unicodedata

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from prospect_grades.college_sources import FIRST_COLLEGE_SEASON, LAST_COLLEGE_SEASON, espn_box_file, load
from prospect_grades.paths import raw_dir


USED_SEASONS = 2
SEARCH_SEASONS = 4
MIN_QB_ATTEMPTS = 100
BOX_STATS = {
    "passingYards": "pass_yards",
    "rushingAttempts": "rush_attempts",
    "rushingYards": "rush_yards",
    "receptions": "receptions",
    "receivingYards": "rec_yards",
    "receivingTouchdowns": "rec_tds",
}


def normalized_name(name):
    text = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"\b(jr|sr|ii|iii|iv|v)\b\.?", "", text)
    return re.sub(r"[^a-z]", "", text)


def athlete_seasons(box_files=None):
    """Athlete-season totals and the matching team-season totals from ESPN box scores.

    `box_files` maps season to file; the default is every Phase 1 season.
    """
    box_files = box_files or {season: espn_box_file(season) for season in range(FIRST_COLLEGE_SEASON, LAST_COLLEGE_SEASON + 1)}
    frames = []
    for season, path in sorted(box_files.items()):
        source = pq.ParquetFile(path)
        columns = [c for c in ("game_id", "team_id", "athlete_id", "athlete_name", "completions/passingAttempts", *BOX_STATS)
                   if c in source.schema_arrow.names]
        frame = source.read(columns=columns).to_pandas()
        frame["season"] = season
        frames.append(frame)
    box = pd.concat(frames, ignore_index=True).rename(columns=BOX_STATS)
    for column in BOX_STATS.values():
        box[column] = pd.to_numeric(box[column], errors="coerce")
    attempts = box["completions/passingAttempts"].astype("string").str.split("/", expand=True)
    box["pass_attempts"] = pd.to_numeric(attempts[1], errors="coerce") if attempts.shape[1] > 1 else np.nan
    box["athlete_id"] = box.athlete_id.astype("string")
    box["team_id"] = pd.to_numeric(box.team_id, errors="coerce").astype("Int64")
    stats = ["pass_attempts", *BOX_STATS.values()]

    athletes = box.groupby(["athlete_id", "season", "team_id"], as_index=False).agg(
        **{stat: (stat, "sum") for stat in stats},
        games=("game_id", "nunique"),
        athlete_name=("athlete_name", "first"),
    )
    teams = box.groupby(["team_id", "season"], as_index=False)[stats].sum().rename(
        columns={stat: f"team_{stat}" for stat in stats}
    )
    return athletes.merge(teams, on=["team_id", "season"], how="left", validate="m:1")


def cfbd_picks(draft_classes):
    rows = []
    for year in draft_classes:
        for pick in load(f"draft_picks_{year}.json"):
            rows.append({
                "draft_class": year,
                "overall_pick": pick["overall"],
                "cfbd_name": pick["name"],
                "cfbd_athlete_id": str(pick["collegeAthleteId"]) if pick.get("collegeAthleteId") else None,
                "college_team_id": pick.get("collegeId"),
                "college_conference": pick.get("collegeConference"),
                "height_in": pick.get("height"),
                "weight_lb": pick.get("weight"),
                "espn_pre_draft_ranking": pick.get("preDraftRanking"),
            })
    return pd.DataFrame(rows)


def link_college_athletes(picks, athletes):
    """Map each pick to one ESPN college athlete (PG-009 identity rule)."""
    seasons_by_athlete = athletes.groupby("athlete_id").season.apply(set).to_dict()
    athletes = athletes.assign(name_key=athletes.athlete_name.map(normalized_name))
    by_team_name = {}
    for team_id, name_key, season, athlete_id in athletes[["team_id", "name_key", "season", "athlete_id"]].itertuples(index=False):
        entry = by_team_name.setdefault((team_id, name_key), {"seasons": set(), "ids": set()})
        entry["seasons"].add(season)
        entry["ids"].add(athlete_id)
    linked, methods = [], []
    for pick in picks.itertuples(index=False):
        window = set(range(pick.draft_class - SEARCH_SEASONS, pick.draft_class))
        if pick.cfbd_athlete_id and seasons_by_athlete.get(pick.cfbd_athlete_id, set()) & window:
            linked.append(pick.cfbd_athlete_id)
            methods.append("college_id")
            continue
        candidates = set()
        for name in {normalized_name(pick.cfbd_name), normalized_name(pick.player_name)}:
            entry = by_team_name.get((pick.college_team_id, name))
            if entry and entry["seasons"] & window:
                candidates |= entry["ids"]
        linked.append(next(iter(candidates)) if len(candidates) == 1 else None)
        methods.append("name_and_team" if len(candidates) == 1 else ("ambiguous" if candidates else "not_found"))
    return picks.assign(college_athlete_id=linked, college_link=methods)


FEATURES = [
    "rec_yards_share", "rec_td_share", "rec_yards_per_team_pass",
    "scrimmage_yards_per_team_play", "pass_yards_per_attempt", "rush_yards_per_game",
]


def season_features(athletes):
    """Production inputs for each athlete-season, summed over teams (PG-009)."""
    seasons = athletes.groupby(["athlete_id", "season"], as_index=False).sum(numeric_only=True)
    seasons["rec_yards_share"] = seasons.rec_yards / seasons.team_rec_yards.where(seasons.team_rec_yards > 0)
    seasons["rec_td_share"] = seasons.rec_tds / seasons.team_rec_tds.where(seasons.team_rec_tds > 0)
    seasons["rec_yards_per_team_pass"] = seasons.rec_yards / seasons.team_pass_attempts.where(seasons.team_pass_attempts > 0)
    team_plays = seasons.team_rush_attempts + seasons.team_pass_attempts
    seasons["scrimmage_yards_per_team_play"] = (seasons.rush_yards + seasons.rec_yards) / team_plays.where(team_plays > 0)
    seasons["pass_yards_per_attempt"] = (seasons.pass_yards / seasons.pass_attempts).where(seasons.pass_attempts >= MIN_QB_ATTEMPTS)
    seasons["rush_yards_per_game"] = seasons.rush_yards / seasons.games.where(seasons.games > 0)
    return seasons


def production_features(linked, athletes):
    """Best-of-used-seasons production per pick (PG-009)."""
    seasons = season_features(athletes)
    features = FEATURES
    keyed = linked[["draft_class", "overall_pick", "college_athlete_id"]].dropna(subset=["college_athlete_id"])
    used = keyed.merge(seasons, left_on="college_athlete_id", right_on="athlete_id")
    used = used[used.season.between(used.draft_class - USED_SEASONS, used.draft_class - 1)]
    best = used.groupby(["draft_class", "overall_pick"])[features].max().reset_index()
    best["college_seasons_used"] = used.groupby(["draft_class", "overall_pick"]).season.nunique().to_numpy()
    return linked.merge(best, on=["draft_class", "overall_pick"], how="left", validate="1:1")


def combine_features(linked):
    combine = pd.read_parquet(raw_dir() / "nflverse" / "combine.parquet", columns=["draft_year", "draft_ovr", "forty"])
    combine = combine.dropna(subset=["draft_ovr"]).rename(columns={"draft_year": "draft_class", "draft_ovr": "overall_pick"})
    combine["overall_pick"] = combine.overall_pick.astype(int)
    combine = combine.drop_duplicates(["draft_class", "overall_pick"])
    return linked.merge(combine, on=["draft_class", "overall_pick"], how="left", validate="1:1")


PICK_COLUMNS = ["draft_class", "overall_pick", "position", "player_name", "age"]


def build_inputs(sample):
    """One row per drafted pick with every allow-listed input (PG-009)."""
    picks = sample[PICK_COLUMNS].drop_duplicates(["draft_class", "overall_pick"])
    picks = picks.merge(cfbd_picks(sorted(picks.draft_class.unique())), on=["draft_class", "overall_pick"],
                        how="left", validate="1:1")
    athletes = athlete_seasons()
    linked = link_college_athletes(picks, athletes)
    return combine_features(production_features(linked, athletes))
