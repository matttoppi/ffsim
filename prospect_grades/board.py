"""The pre-draft board (PG-012, PG-013).

The board is built from saved files only: a dated ESPN prospect snapshot
(PG-008 market directory) and, optionally, a supplement CSV. It never fetches
a ranking while it builds, so a board can be rebuilt from the same files.
"""

import gzip
import hashlib
import json
import os
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from prospect_grades import college, college_sources, market, model, sources
from prospect_grades.paths import PACKAGE_DIR, raw_dir
from prospect_grades.pick_range import DRAWS, SEED, PickDistribution, PickRangeModel, calibration_pairs, standard_normals


FIXED_PICKS = (10, 32, 64, 100)
SIMILAR_COUNT = 5
SIMILAR_RANK_WEIGHT = 2.0
SUPPLEMENT_FIELDS = ("college", "birth_date", "height_in", "weight_lb", "forty", "college_athlete_id")
DESCRIPTIVE_GROUPS = {
    "production": None,  # the position's PG-009 production inputs
    "age": [("age", False)],
    "size": [("height_in", True), ("weight_lb", True)],
    "athletic": [("forty", False)],
}
INPUT_LABELS = {
    "rec_yards_share": "Share of team receiving yards",
    "rec_yards_per_team_pass": "Receiving yards per team pass attempt",
    "scrimmage_yards_per_team_play": "Scrimmage yards per team play",
    "pass_yards_per_attempt": "Yards per pass attempt",
    "rush_yards_per_game": "Rushing yards per game",
    "age": "Age at the draft",
    "height_in": "Height (in)",
    "weight_lb": "Weight (lb)",
    "forty": "40-yard time (s)",
    "espn_pre_draft_ranking": "Big-board rank",
}


def board_dir():
    """Frozen boards live outside the repository and its worktrees (PG-013)."""
    configured = os.environ.get("PROSPECT_GRADES_BOARD_DIR")
    return Path(configured) if configured else Path.home() / ".local" / "share" / "prospect_grades" / "boards"


def draft_age(birth_date, draft_year):
    """Age in whole years on 1 September of the draft year: the nflverse `draft_picks.age` rule."""
    if not birth_date or pd.isna(birth_date):
        return None
    born = pd.Timestamp(birth_date)
    reference = pd.Timestamp(year=draft_year, month=9, day=1)
    return int(reference.year - born.year - ((reference.month, reference.day) < (born.month, born.day)))


# --- Prospect list -----------------------------------------------------------


def latest_espn_snapshot(as_of, draft_year):
    """The newest saved ESPN prospect file on or before `as_of`: (path, snapshot date)."""
    name = f"espn_draft_prospects_{draft_year}.json.gz"
    dated = sorted(
        (date.fromisoformat(folder.name), folder / name)
        for folder in market.market_dir().glob("????-??-??")
        if (folder / name).exists() and date.fromisoformat(folder.name) <= as_of
    )
    if not dated:
        raise SystemExit(f"No saved {name} on or before {as_of}; run `python -m prospect_grades market-snapshot`.")
    snapshot_date, path = dated[-1]
    return path, snapshot_date


def espn_prospects(path, snapshot_date):
    document = json.loads(gzip.decompress(path.read_bytes()))
    frame = pd.DataFrame(document["prospects"])
    frame = frame[frame.overall_rank.notna()].copy()
    frame["board_rank"] = frame.overall_rank.astype(float)
    frame["board_source"] = "ESPN draft rankings"
    frame["board_date"] = snapshot_date.isoformat()
    return frame


def apply_supplement(prospects, supplement):
    """Add fields (birth date, 40 time, ...) and extra ranked prospects from a CSV (PG-012).

    Columns: name, position, and any of `overall_rank`, `source`, `source_date`,
    and SUPPLEMENT_FIELDS. A row matches a prospect by normalized name and
    position. An unmatched row needs `overall_rank`, `source`, `source_date`,
    and the ESPN `college_athlete_id` (else the model would grade it as a
    player with no college statistics); its rank is used on the ESPN scale.
    """
    prospects = prospects.copy()
    prospects["name_key"] = prospects.name.map(college.normalized_name)
    added = []
    for row in supplement.to_dict("records"):
        key = (college.normalized_name(row["name"]), row["position"])
        matched = prospects.name_key.eq(key[0]) & prospects.position.eq(key[1])
        values = {f: row[f] for f in SUPPLEMENT_FIELDS if f in row and pd.notna(row[f])}
        if "college_athlete_id" in values:
            values["college_athlete_id"] = str(values["college_athlete_id"]).removesuffix(".0")
        if matched.any():
            for field, value in values.items():
                prospects.loc[matched, field] = value
            continue
        missing = [f for f in ("overall_rank", "source", "source_date", "college_athlete_id") if pd.isna(row.get(f))]
        if missing:
            raise ValueError(f"supplement row {row['name']} is not on the board and lacks {missing}")
        added.append({"name": row["name"], "position": row["position"], "board_rank": float(row["overall_rank"]),
                      "board_source": row["source"], "board_date": str(row["source_date"]), **values})
    if added:
        prospects = pd.concat([prospects, pd.DataFrame(added)], ignore_index=True)
    return prospects.drop(columns="name_key")


# --- College production for the prospects ------------------------------------


def current_box_file(season, as_of, today=None, download=None, log=print):
    """ESPN box scores for a season in progress, saved once per day with their hash.

    Only a build for today downloads. A build for a past date, or a failed
    download, uses the newest file saved on or before `as_of`.
    """
    folder = raw_dir() / "espn_box" / "current"
    path = folder / f"player_box_{season}_{as_of.isoformat()}.parquet"
    if not path.exists() and as_of >= (today or date.today()):
        try:
            entry = (download or sources._download)(college_sources.ESPN_BOX_URL.format(season=season), path)
            path.with_suffix(".json").write_text(json.dumps(entry, indent=2))
        except OSError as error:
            log(f"box scores {season}: download failed ({error}); using the newest saved file")
    if path.exists():
        return path
    saved = sorted(
        candidate for candidate in folder.glob(f"player_box_{season}_????-??-??.parquet")
        if date.fromisoformat(candidate.stem.rsplit("_", 1)[1]) <= as_of
    )
    if not saved:
        raise SystemExit(f"No saved {season} box scores on or before {as_of}.")
    return saved[-1]


def prospect_production(prospects, box_files, draft_year):
    """Best of the two seasons before the draft, as in PG-009; no box-score season means no statistics."""
    seasons = college.season_features(college.athlete_seasons(box_files))
    seasons = seasons[seasons.season.between(draft_year - college.USED_SEASONS, draft_year - 1)]
    best = seasons.groupby("athlete_id")[college.FEATURES].max()
    best["college_seasons_used"] = seasons.groupby("athlete_id").season.nunique()
    ids = prospects.college_athlete_id.astype("string")
    merged = prospects.drop(columns=[c for c in [*college.FEATURES, "college_seasons_used"] if c in prospects]).join(
        best, on=ids.rename("athlete_id"))
    merged["college_athlete_id"] = ids.where(ids.isin(best.index)).astype(object).where(lambda s: s.notna(), None)
    return merged


# --- Descriptive sub-grades and similar prospects ----------------------------


def percentile(value, history, higher_is_better):
    """Share of past prospects this value beats (ties count half), in percent."""
    history = np.asarray(history, dtype=float)
    history = history[~np.isnan(history)]
    if value is None or pd.isna(value) or not len(history):
        return None
    below, equal = (history < value).sum(), (history == value).sum()
    share = (below + 0.5 * equal) / len(history)
    return round(100 * (share if higher_is_better else 1 - share))


def descriptive_subgrades(prospect, past):
    """Percentiles against past drafted prospects at the position (descriptive, PG-013)."""
    position_past = past[past.position.eq(prospect["position"])]
    groups = dict(DESCRIPTIVE_GROUPS, production=[(c, True) for c in model.PRODUCTION[prospect["position"]]])
    result = {}
    for group, columns in groups.items():
        result[group] = [{
            "input": column,
            "label": INPUT_LABELS[column],
            "value": _plain(prospect.get(column)),
            "percentile": percentile(prospect.get(column), position_past[column], higher),
            "compared_with": int(position_past[column].notna().sum()),
        } for column, higher in columns]
    ranked = position_past.espn_pre_draft_ranking
    result["board_rank"] = [{
        "input": "espn_pre_draft_ranking",
        "label": INPUT_LABELS["espn_pre_draft_ranking"],
        "value": _plain(prospect.get("espn_pre_draft_ranking")),
        "percentile": percentile(prospect.get("espn_pre_draft_ranking"), ranked, False),
        "compared_with": int(ranked.notna().sum()),
    }]
    return result


def similarity_columns(position):
    return ["log_rank", "age", "height_in", "weight_lb", *model.PRODUCTION[position]]


def similar_prospects(prospect, pool, count=SIMILAR_COUNT):
    """Nearest past prospects on pre-draft inputs only (PG-013).

    `pool` holds mature past prospects at the position with an ESPN rank. The
    distance uses the log big-board rank (weight 2), age, height, weight, and
    the position's production inputs, standardized on the pool. A prospect's
    missing input is left out of the distance; a past player's missing input
    takes the pool median. Outcomes are attached after the match.
    """
    columns = similarity_columns(prospect["position"])
    features = pool.assign(log_rank=np.log(pool.espn_pre_draft_ranking.astype(float)))[columns].astype(float)
    medians, scales = features.median(), features.std().replace(0, 1).fillna(1)
    standardized = (features.fillna(medians) - medians) / scales
    target = {"log_rank": np.log(float(prospect["espn_pre_draft_ranking"])),
              **{c: prospect.get(c) for c in columns if c != "log_rank"}}
    used = [c for c in columns if target.get(c) is not None and not pd.isna(target.get(c))]
    weights = np.array([SIMILAR_RANK_WEIGHT if c == "log_rank" else 1.0 for c in used])
    point = np.array([(float(target[c]) - medians[c]) / scales[c] for c in used])
    distance = np.sqrt((((standardized[used].to_numpy() - point) ** 2) * weights).sum(axis=1))
    order = np.argsort(distance, kind="stable")[:count]
    return pool.iloc[order].assign(distance=distance[order])


def similar_rows(neighbours, outcomes, past_grades=None):
    """Attach outcomes and as-issued grades (per format) to matched past prospects."""
    rows = []
    for player in neighbours.itertuples(index=False):
        tiers = outcomes.get((player.draft_class, player.overall_pick), {})
        rows.append({
            "as_issued": (past_grades or {}).get((player.draft_class, player.overall_pick), {}),
            "name": player.player_name,
            "draft_class": int(player.draft_class),
            "board_rank": int(player.espn_pre_draft_ranking),
            "overall_pick": int(player.overall_pick),
            "distance": round(float(player.distance), 2),
            "outcome": tiers,
        })
    return rows


def outcome_lookup(labels):
    mature = labels[~labels.censored]
    lookup = {}
    for row in mature[["draft_class", "overall_pick", "format_id", "label_tier"]].itertuples(index=False):
        lookup.setdefault((row.draft_class, row.overall_pick), {})[row.format_id] = row.label_tier or "none"
    return lookup


# --- Board -------------------------------------------------------------------


def build_board(as_of, draft_year, prospects, past_inputs, labels, headline, post_draft, pick_model,
                sources, formats, draws=DRAWS, seed=SEED, scale=None, graded_history=None):
    """One board document. `prospects` already carries production and the board rank.

    With a grade scale (PG-014), each prospect also gets a grade out of 4 and a
    tier per league, and similar past prospects show their as-issued grades.
    """
    past_grades = past_grade_lookup(graded_history) if graded_history is not None else None
    normals = standard_normals(draws, seed)
    mature_keys = labels[~labels.censored][["draft_class", "overall_pick"]].drop_duplicates()
    pool = past_inputs.merge(mature_keys, on=["draft_class", "overall_pick"])
    pool = pool[pool.espn_pre_draft_ranking.notna()]
    outcomes = outcome_lookup(labels)
    rows = []
    for prospect in prospects.sort_values("board_rank").to_dict("records"):
        prospect["espn_pre_draft_ranking"] = prospect["board_rank"]
        prospect["age"] = draft_age(prospect.get("birth_date"), draft_year)
        distribution = pick_model.distribution(prospect["position"], prospect["board_rank"], normals)
        neighbours = similar_prospects(prospect, pool[pool.position.eq(prospect["position"])])
        grade = headline.grade(prospect, distribution)
        rows.append({
            "name": prospect["name"],
            "position": prospect["position"],
            "espn_draft_id": _plain(prospect.get("espn_draft_id")),
            "college_athlete_id": _plain(prospect.get("college_athlete_id")),
            "college": prospect.get("college"),
            "board_rank": int(prospect["board_rank"]),
            "position_rank": _plain(prospect.get("position_rank")),
            "board_source": prospect["board_source"],
            "board_date": prospect["board_date"],
            "college_seasons_used": _plain(prospect.get("college_seasons_used")),
            "projected_pick": distribution.summary(),
            "grade": grade,
            "scale": scaled(scale, grade),
            "draft_capital_over_range": post_draft.grade(prospect, distribution),
            "draft_capital_at_pick": {str(p): post_draft.grade(prospect, PickDistribution.fixed(p)) for p in FIXED_PICKS},
            "subgrades": descriptive_subgrades(prospect, past_inputs),
            "similar": similar_rows(neighbours, outcomes, past_grades),
        })
    return {
        "board": {
            "draft_year": draft_year,
            "as_of": as_of.isoformat(),
            "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "code_commit": _git_commit(),
            "engines": {"headline": headline.identifier, "post_draft": post_draft.identifier},
            "headline_penalties": getattr(headline, "penalties", None),
            "headline_is_placeholder": bool(headline.placeholder),
            "grade_scale": scale_summary(scale, graded_history),
            "monte_carlo": {"draws": draws, "seed": seed},
            "pick_range_model": {"parameters": [round(float(v), 4) for v in pick_model.params],
                                 "calibration_classes": f"{pick_model.classes[0]}-{pick_model.classes[-1]}"},
            "formats": formats,
            "sources": sources,
            "frozen": False,
        },
        "prospects": rows,
    }


def scaled(scale, grade):
    if scale is None:
        return None
    result = {}
    for format_id, chances in grade.items():
        value, tier = scale.grade(format_id, chances["starter"], chances["elite"])
        result[format_id] = {"grade": value, "tier": tier}
    return result


def past_grade_lookup(graded_history):
    lookup = {}
    for row in graded_history[["draft_class", "overall_pick", "format_id", "grade", "tier"]].itertuples(index=False):
        lookup.setdefault((row.draft_class, row.overall_pick), {})[row.format_id] = {"grade": row.grade, "tier": row.tier}
    return lookup


def scale_summary(scale, graded_history):
    if scale is None:
        return None
    from prospect_grades.grade_scale import TIERS, tier_table
    table = tier_table(graded_history)
    return {
        "reference_classes": scale.classes,
        "tiers": [{"tier": name, "lowest_share": lowest, "lowest_grade": round(4 * lowest, 2)} for name, lowest in TIERS],
        "hit_rates": table.where(table.notna(), None).to_dict("records"),
    }


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def freeze(document, html, as_of, allow_placeholder=False):
    """Write a frozen board under the board directory; never overwrite (PG-013)."""
    if document["board"]["headline_is_placeholder"] and not allow_placeholder:
        raise SystemExit("The headline engine is a placeholder; a frozen board needs the real engine.")
    target = board_dir() / f"{document['board']['draft_year']}" / as_of.isoformat()
    if target.exists():
        raise SystemExit(f"A board is already frozen for {as_of}: {target}")
    target.mkdir(parents=True)
    frozen = json.loads(json.dumps(document))
    frozen["board"]["frozen"] = True
    frozen["board"]["frozen_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    body = json.dumps(frozen, indent=2)
    (target / "board.json").write_text(body)
    (target / "board.html").write_text(html.replace("__FROZEN_LABEL__", f"Frozen {as_of.isoformat()}"))
    record = {"board.json": hashlib.sha256(body.encode()).hexdigest(), "sources": frozen["board"]["sources"]}
    (target / "freeze.json").write_text(json.dumps(record, indent=2))
    for path in target.iterdir():
        path.chmod(0o444)
    return target, record["board.json"]


def _git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=PACKAGE_DIR, capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _plain(value):
    if value is None or (isinstance(value, float) and np.isnan(value)) or value is pd.NA:
        return None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating, float)):
        return round(float(value), 4)
    return value
