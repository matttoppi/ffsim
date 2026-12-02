"""Recruiting ranks and combine drills linked to drafted prospects (data search round 1).

Both sources are already cached by the existing downloads:

- CollegeFootballData high-school recruit lists (`college_sources.requests_for`,
  247Sports composite: stars, rating, national ranking), recruit classes 2000
  and later. The 2000 and 2001 lists hold only the top 119-130 recruits, so a
  definition that must mean the same thing in every class can use only the
  national ranking inside that range.
- nflverse combine results (`sources.STATIC_ASSETS`), combine years 2000 and
  later. The release is CC BY 4.0 and credits Pro Football Reference as its
  source; see the round 1 judgment for the upstream terms.

Every value is known before the draft: a recruit list is dated years before
it, and the combine is held before it. The joins use only the draft class and
the pre-draft college link (CFBD athlete id, CFBD name, college team), never
the NFL pick, round, or team.
"""

import json

import pandas as pd

from prospect_grades.college import normalized_name
from prospect_grades.college_sources import cfbd_dir, load
from prospect_grades.paths import raw_dir


# A recruit signs between 7 and 3 years before his draft class (redshirt senior to early declare).
RECRUIT_YEARS_BEFORE_DRAFT = (3, 7)
COMBINE_DRILLS = ("forty", "vertical", "broad_jump", "cone", "shuttle", "bench")


def high_school_recruits():
    """Every cached high-school recruit list, one row per recruit."""
    rows = []
    for path in sorted(cfbd_dir().glob("recruits_*_HighSchool.json")):
        rows.extend(json.loads(path.read_text()))
    return pd.DataFrame(rows, columns=["id", "athleteId", "year", "ranking", "name", "committedTo", "stars", "rating"])


def team_schools():
    return {team["id"]: team["school"] for team in load("teams.json")}


def recruit_matches(frame, recruits, schools):
    """The matched recruit for each row (NaN when none), with the rule that matched it.

    Rules in order, each inside the recruit-year window: the CFBD athlete id;
    the normalized name with the college the recruit committed to; a name that
    is unique in the window. On practice rows with an id match, the name rules
    pick the same recruit in 129 of 130 cases.
    """
    recruits = recruits.assign(
        name_key=recruits.name.map(normalized_name),
        athlete_key=pd.to_numeric(recruits.athleteId, errors="coerce").astype("Int64").astype("string"))
    earliest, latest = RECRUIT_YEARS_BEFORE_DRAFT
    rows = []
    for row in frame.itertuples():
        window = recruits[recruits.year.between(row.draft_class - latest, row.draft_class - earliest)]
        athlete = pd.to_numeric(pd.Series([row.cfbd_athlete_id]), errors="coerce").astype("Int64").astype("string")[0]
        name = normalized_name(row.cfbd_name)
        found, rule = window[window.athlete_key.eq(athlete)] if pd.notna(athlete) else window.iloc[:0], "id"
        if len(found) != 1:
            found, rule = window[window.name_key.eq(name) & window.committedTo.eq(schools.get(row.college_team_id))], "name_and_school"
        if len(found) != 1:
            found, rule = window[window.name_key.eq(name)], "unique_name"
        if len(found) == 1 and name:
            match = found.iloc[0]
            rows.append({"recruit_ranking": match.ranking, "recruit_stars": match.stars,
                         "recruit_rating": match.rating, "recruit_year": match.year, "recruit_rule": rule})
        else:
            rows.append({"recruit_rule": None})
    return pd.DataFrame(rows, index=frame.index,
                        columns=["recruit_ranking", "recruit_stars", "recruit_rating", "recruit_year", "recruit_rule"])


def combine_results():
    """Combine drills with the combine year and a normalized name; draft columns are dropped."""
    combine = pd.read_parquet(raw_dir() / "nflverse" / "combine.parquet", columns=["season", "player_name", *COMBINE_DRILLS])
    combine["name_key"] = combine.player_name.map(normalized_name)
    return combine.drop(columns="player_name")


def combine_drills(frame, combine, drills):
    """Drill results for each row, joined on combine year = draft class and a name unique in that year."""
    unique = combine.drop_duplicates(["season", "name_key"], keep=False)
    keys = pd.DataFrame({"season": frame.draft_class.to_numpy(), "name_key": frame.cfbd_name.map(normalized_name).to_numpy()})
    joined = keys.merge(unique[["season", "name_key", *drills]], on=["season", "name_key"], how="left", validate="m:1")
    return joined[list(drills)].set_axis(frame.index)


def speed_score(weight_lb, forty):
    """Weight-adjusted speed: weight * 200 / forty ** 4 (100 is about average for an NFL running back)."""
    return weight_lb * 200 / forty ** 4
