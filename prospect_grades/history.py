"""As-issued league-free grades for past classes (PG-015).

Each class `v` is graded by the PG-015 model fit only on classes whose outcome
was known before the `v` draft (PG-007 walk-forward). These grades fill the
past-classes page, the tier table, and the similar-prospect grades on the board.
"""

import numpy as np
import pandas as pd

from prospect_grades import sources, value_model, value_target
from prospect_grades.baseline import GATE_RESAMPLES, GATE_SEED
from prospect_grades.paths import derived_dir


HISTORY_FILE = "as_issued_grades.parquet"
COMMON_SCALE_FILE = "common_scale_grades.parquet"
FIRST_TEST_CLASS = 2014
INPUT_COLUMNS = ["espn_pre_draft_ranking", "college_athlete_id", *value_model.PROFILE_COLUMNS]


def value_frame(labels, inputs, as_of, first_season=2005, input_columns=INPUT_COLUMNS):
    """One row per drafted QB/RB/WR/TE: league-free outcome and pre-draft inputs."""
    picks = labels.drop_duplicates(["draft_class", "overall_pick"])
    stats = value_target.load_season_stats(range(first_season, sources.current_season(as_of) + 1))
    outcomes = value_target.player_outcomes(picks[["draft_class", "overall_pick", "gsis_id"]],
                                            value_target.season_values(stats), as_of)
    frame = picks[["draft_class", "overall_pick", "position", "player_name"]].merge(
        outcomes, on=["draft_class", "overall_pick"], validate="1:1").merge(
        inputs[["draft_class", "overall_pick", *input_columns]], on=["draft_class", "overall_pick"],
        how="left", validate="1:1")
    return frame[frame.position.isin(value_target.POSITIONS)].reset_index(drop=True)


def common_scale_grades(frame, first_class=FIRST_TEST_CLASS):
    """Grades on one scale, for comparing classes with each other and with the current board.

    As-issued grades come from a different model for each class, so their scale drifts. Here each mature class is
    graded by the model fit on every other mature class (never on itself), and each later class by the model fit on
    all mature classes, which is the model of the current board.
    """
    mature = frame[~frame.censored]
    board_model = value_model.ValueModel().fit(mature)
    rows = []
    for draft_class in sorted(frame.draft_class.unique()):
        if draft_class < first_class:
            continue
        test = frame[frame.draft_class.eq(draft_class)]
        fitted = (value_model.ValueModel().fit(mature[mature.draft_class.ne(draft_class)])
                  if draft_class in set(mature.draft_class) else board_model)
        rows.append(pd.concat([test, fitted.predict(test)], axis=1))
    return pd.concat(rows, ignore_index=True)


def load_history():
    path = derived_dir() / HISTORY_FILE
    if not path.exists():
        raise SystemExit(f"Missing {path}; run `python -m prospect_grades history` first.")
    return pd.read_parquet(path)


def tier_table(graded):
    """Observed outcomes by tier, mature classes only."""
    mature = graded[~graded.censored]
    rows = []
    for name, lowest in value_model.GRADE_TIERS:
        members = mature[mature.tier.eq(name)]
        rows.append({
            "tier": name,
            "lowest_grade": None if np.isinf(lowest) else lowest,
            "players": int(len(members)),
            "predicted_starter": _mean(members.p_starter),
            "starter_rate": _mean(members.outcome_tier.isin(["starter", "elite"])),
            "predicted_elite": _mean(members.p_elite),
            "elite_rate": _mean(members.outcome_tier.eq("elite")),
        })
    return pd.DataFrame(rows)


def exploratory_evaluation(graded):
    """PG-015 exploratory comparison on classes already used: grade model against the scout prior."""
    tested = graded[~graded.censored & graded.draft_class.ge(FIRST_TEST_CLASS)]
    model_error = (tested.expected - tested.y) ** 2
    scout_error = (np.maximum(tested.scout_value, 0) - tested.y) ** 2
    by_class = (model_error - scout_error).groupby(tested.draft_class).agg(["sum", "size"])
    draws = np.random.default_rng(GATE_SEED).integers(0, len(by_class), size=(GATE_RESAMPLES, len(by_class)))
    paired = by_class["sum"].to_numpy()[draws].sum(axis=1) / by_class["size"].to_numpy()[draws].sum(axis=1)
    starter = tested.outcome_tier.isin(["starter", "elite"])
    elite = tested.outcome_tier.eq("elite")
    return {
        "note": "Exploratory: these classes were used while the specification was chosen (PG-015).",
        "test_classes": f"{tested.draft_class.min()}-{tested.draft_class.max()}",
        "players": int(len(tested)),
        "rmse_model": float(np.sqrt(model_error.mean())),
        "rmse_scout": float(np.sqrt(scout_error.mean())),
        "model_wins_share": float((paired < 0).mean()),
        "difference_80pct_interval": [float(np.quantile(paired, 0.1)), float(np.quantile(paired, 0.9))],
        "classes_won": int((by_class["sum"] < 0).sum()),
        "brier_starter": {"model": _brier(tested.p_starter, starter), "scout": _brier(tested.scout_p_starter, starter)},
        "brier_elite": {"model": _brier(tested.p_elite, elite), "scout": _brier(tested.scout_p_elite, elite)},
        "spearman_by_position": {
            position: {"model": float(group.expected.corr(group.y, method="spearman")),
                       "scout": float(group.scout_value.corr(group.y, method="spearman"))}
            for position, group in tested.groupby("position")
        },
    }


def _brier(probability, outcome):
    return float(np.mean((np.asarray(probability, dtype=float) - np.asarray(outcome, dtype=float)) ** 2))


def _mean(values):
    values = pd.Series(values, dtype=float)
    return round(float(values.mean()), 3) if len(values) else None
