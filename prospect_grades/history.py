"""As-issued pre-draft grades for past classes (PG-014).

Each class `v` is graded by the PG-011 pre-draft model fit only on classes
whose outcome was known before the `v` draft (PG-007 walk-forward), for the
starter and the elite label in every league format. These grades are the
reference for the grade scale and the past-classes page.
"""

import pandas as pd

from prospect_grades import model
from prospect_grades.baseline import MIN_TRAINING_CLASSES, training_classes
from prospect_grades.grade_engine import LABELS, MODEL_INPUTS
from prospect_grades.paths import derived_dir


HISTORY_FILE = "as_issued_grades.parquet"
POSITIONS = ("QB", "RB", "WR", "TE")
LABEL_COLUMNS = ["draft_class", "overall_pick", "position", "player_name", "format_id", "censored",
                 "label_tier", *LABELS.values()]


def history_frame(labels, inputs):
    return labels[LABEL_COLUMNS].merge(inputs[["draft_class", "overall_pick", *MODEL_INPUTS]],
                                       on=["draft_class", "overall_pick"], how="left", validate="m:1")


def as_issued_grades(frame, log=print):
    """One row per past player and format with `p_starter` and `p_elite` as issued before the draft."""
    rows = []
    for (format_id, position), data in frame[frame.position.isin(POSITIONS)].groupby(["format_id", "position"]):
        mature = data[~data.censored]
        mature_classes = set(mature.draft_class)
        for target in sorted(data.draft_class.unique()):
            classes = training_classes(target, mature_classes)
            if len(classes) < MIN_TRAINING_CLASSES:
                continue
            train = mature[mature.draft_class.isin(classes)]
            test = data[data.draft_class.eq(target)].copy()
            for name, label in LABELS.items():
                rank_c = model.choose_capital_c(train, label, model.projected_rank_inputs)
                extra_c = model.choose_extra_c(train, label, position, rank_c, model.CapitalModel,
                                               model.projected_rank_inputs)
                fitted = model.FullModel(position, rank_c, extra_c, model.CapitalModel,
                                         model.projected_rank_inputs).fit(train, label)
                test[f"p_{name}"] = model.probability(fitted.logit(test))
            test["training_classes"] = f"{classes[0]}-{classes[-1]}"
            rows.append(test)
        log(f"as-issued grades: {format_id} {position}")
    return pd.concat(rows, ignore_index=True)


def load_history():
    path = derived_dir() / HISTORY_FILE
    if not path.exists():
        raise SystemExit(f"Missing {path}; run `python -m prospect_grades history` first.")
    return pd.read_parquet(path)
