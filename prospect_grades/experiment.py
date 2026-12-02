"""Model experiments with a practice set, a logged check set, and a log of every try (PG-018).

- Practice set, classes 2005-2013: try any number of changes. Each class is
  graded by a model fit on the other practice classes. A change passes when
  it beats PG-016 in 80% or more of class resamples.
- Check set, classes 2014-2022: as-issued walk-forward. Only a change that
  passed the practice set with the same file and the same data is scored.
  The set allows five checks in all; each needs a class-resample win share
  of 99.5% (0.025 split over the five checks), so the chance that any noise
  change passes stays at 2.5% or less.
- Final test, classes 2023 and later: never scored here (see the ledger).
- A candidate never sees the outcome or the actual NFL pick, which is known
  only after the draft. Its `add_features` gets the rows in a shuffled order,
  because the stored order follows the pick.

The main score is the squared error on the outcome value `y`. WR error, WR
rank correlation, and WR starter AUC are shown but do not decide. Every run
appends one line to the log, so the number of tries is always known.
"""

import hashlib
import importlib.util
import json
from dataclasses import dataclass, fields, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ffsim.paths import PROJECT_ROOT
from prospect_grades.baseline import GATE_RESAMPLES, GATE_SEED
from prospect_grades.value_model import DEFAULT_SPEC, ModelSpec, ValueModel, walk_forward


PRACTICE_CLASSES = tuple(range(2005, 2014))
CHECK_CLASSES = tuple(range(2014, 2023))
PRACTICE_WIN_SHARE = 0.80
CHECK_BUDGET = 5
CHECK_WIN_SHARE = 1 - 0.025 / CHECK_BUDGET
STAGES = ("practice", "check")
LOG_FILE = PROJECT_ROOT / "docs" / "prospect-grades" / "experiment_log.jsonl"
CANDIDATE_DIR = Path(__file__).resolve().parent / "candidates"
BASELINE_CANDIDATE = CANDIDATE_DIR / "pg016_baseline.py"
OUTCOME_COLUMNS = ("y", "outcome_tier", "best_tier", "seasons_complete")
POST_DRAFT_COLUMNS = ("overall_pick",)
HIDDEN_COLUMNS = (*OUTCOME_COLUMNS, *POST_DRAFT_COLUMNS, "player_name", "censored")
SHUFFLE_SEED = 2027
KEYS = ["draft_class", "overall_pick", "position"]


@dataclass(frozen=True)
class Candidate:
    name: str
    spec: ModelSpec
    overrides: dict
    add_features: Optional[Callable]
    digest: str


def load_candidate(path):
    """A candidate file sets `SPEC` (ModelSpec fields to change) and may define `add_features(frame)`."""
    path = Path(path)
    module_spec = importlib.util.spec_from_file_location(f"prospect_candidate_{path.stem}", path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    overrides = dict(getattr(module, "SPEC", {}))
    unknown = set(overrides) - {item.name for item in fields(ModelSpec)}
    if unknown:
        raise SystemExit(f"{path.name}: unknown SPEC fields {sorted(unknown)}")
    if "profile_penalties" in overrides:
        overrides["profile_penalties"] = tuple(overrides["profile_penalties"])
    spec = replace(DEFAULT_SPEC, **overrides)
    hidden = {column for columns in spec.profile.values() for column in columns} & set(HIDDEN_COLUMNS)
    if hidden:
        raise SystemExit(f"{path.name}: the profile uses outcome or post-draft columns {sorted(hidden)}")
    return Candidate(path.stem, spec, overrides, getattr(module, "add_features", None),
                     hashlib.sha256(path.read_bytes()).hexdigest())


def candidate_frame(frame, candidate):
    """Add the candidate's inputs from shuffled rows without the outcome or post-draft columns."""
    if candidate.add_features is None:
        return frame
    hidden = [column for column in HIDDEN_COLUMNS if column in frame]
    order = np.random.default_rng(SHUFFLE_SEED).permutation(len(frame))
    shown = frame.drop(columns=hidden).iloc[order].reset_index(drop=True)
    featured = candidate.add_features(shown.copy())
    if not featured.index.equals(shown.index):
        raise SystemExit(f"{candidate.name}: add_features must return every row in the order it got them")
    if set(hidden) & set(featured.columns):
        raise SystemExit(f"{candidate.name}: add_features must not add outcome or post-draft columns")
    restored = featured.iloc[np.argsort(order)].set_index(frame.index)
    return restored.assign(**{column: frame[column] for column in hidden})


def practice_predictions(frame, spec):
    """Each practice class graded by a model fit on the other practice classes only."""
    practice = frame[frame.draft_class.isin(PRACTICE_CLASSES) & ~frame.censored]
    _require_classes(practice, PRACTICE_CLASSES, "practice")
    rows = []
    for held_out in PRACTICE_CLASSES:
        fitted = ValueModel(spec).fit(practice[practice.draft_class.ne(held_out)])
        test = practice[practice.draft_class.eq(held_out)]
        rows.append(pd.concat([test, fitted.predict(test)[["scout_value", "expected"]]], axis=1))
    return pd.concat(rows, ignore_index=True)


def check_predictions(frame, spec):
    """As-issued walk-forward grades of the check classes (each fit on classes known before its draft)."""
    _require_classes(frame[~frame.censored], CHECK_CLASSES, "check")
    graded = walk_forward(frame, first_class=CHECK_CLASSES[0], last_class=CHECK_CLASSES[-1], log=lambda _: None,
                          spec=spec)
    _require_classes(graded, CHECK_CLASSES, "check")
    return graded


def _require_classes(frame, classes, stage):
    missing = sorted(set(classes) - set(frame.draft_class))
    if missing:
        raise SystemExit(f"{stage} set: no mature graded players for classes {missing}")


def compare(baseline, candidate):
    """Candidate against PG-016 on the same players, with a paired class resample of the squared error."""
    merged = baseline[[*KEYS, "y", "outcome_tier", "scout_value", "expected"]].merge(
        candidate[[*KEYS, "expected"]], on=KEYS, suffixes=("_baseline", "_candidate"), validate="1:1")
    y = merged.y.to_numpy(dtype=float)
    errors = {name: (merged[f"expected_{name}"].to_numpy(dtype=float) - y) ** 2 for name in ("baseline", "candidate")}
    scout_error = (np.maximum(merged.scout_value.to_numpy(dtype=float), 0) - y) ** 2
    by_class = pd.Series(errors["candidate"] - errors["baseline"]).groupby(merged.draft_class.to_numpy()).agg(["sum", "size"])
    draws = np.random.default_rng(GATE_SEED).integers(0, len(by_class), size=(GATE_RESAMPLES, len(by_class)))
    paired = by_class["sum"].to_numpy()[draws].sum(axis=1) / by_class["size"].to_numpy()[draws].sum(axis=1)
    wr = merged[merged.position.eq("WR")]
    wr_starter = wr.outcome_tier.isin(["starter", "elite"])
    metrics = {
        "players": int(len(merged)),
        "rmse_scout": float(np.sqrt(scout_error.mean())),
        "candidate_wins_share": float((paired < 0).mean()),
        "classes_won": int((by_class["sum"] < 0).sum()),
        "classes": int(len(by_class)),
    }
    for name in ("baseline", "candidate"):
        expected = wr[f"expected_{name}"]
        metrics[f"rmse_{name}"] = float(np.sqrt(errors[name].mean()))
        metrics[f"wr_rmse_{name}"] = float(np.sqrt(((expected - wr.y) ** 2).mean()))
        metrics[f"wr_spearman_{name}"] = float(expected.corr(wr.y, method="spearman"))
        metrics[f"wr_starter_auc_{name}"] = float(roc_auc_score(wr_starter, expected)) if wr_starter.nunique() == 2 else None
    return {key: round(value, 5) if isinstance(value, float) else value for key, value in metrics.items()}


def read_log(log_file=LOG_FILE):
    log_file = Path(log_file)
    if not log_file.exists():
        return []
    return [json.loads(line) for line in log_file.read_text().splitlines() if line.strip()]


def run(frame, candidate, stage, data_digests, code_version, log_file=LOG_FILE):
    """Score a candidate on one stage, append the result to the log, and return the log entry."""
    if stage not in STAGES:
        raise SystemExit(f"unknown stage {stage}; use one of {STAGES}")
    entries = read_log(log_file)
    checks_used = sum(entry["stage"] == "check" for entry in entries)
    if stage == "check" and checks_used >= CHECK_BUDGET:
        raise SystemExit(f"check refused: all {CHECK_BUDGET} checks of classes 2014-2022 are used. Only a new "
                         "decision record that adds newly mature classes can open a new check set.")
    if stage == "check" and not any(
            entry["stage"] == "practice" and entry["passed"] and entry.get("win_share_needed") == PRACTICE_WIN_SHARE
            and entry["candidate_digest"] == candidate.digest and entry["data"] == data_digests for entry in entries):
        raise SystemExit(f"check refused: {candidate.name} has no passed practice run with this file and this data")
    frame = candidate_frame(frame, candidate)
    predict = practice_predictions if stage == "practice" else check_predictions
    metrics = compare(predict(frame, DEFAULT_SPEC), predict(frame, candidate.spec))
    bar = PRACTICE_WIN_SHARE if stage == "practice" else CHECK_WIN_SHARE
    passed = metrics["rmse_candidate"] < metrics["rmse_baseline"] and metrics["candidate_wins_share"] >= bar
    classes = PRACTICE_CLASSES if stage == "practice" else CHECK_CLASSES
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "stage": stage,
        "candidate": candidate.name,
        "candidate_digest": candidate.digest,
        "overrides": {key: list(value) if isinstance(value, tuple) else value for key, value in candidate.overrides.items()},
        "add_features": candidate.add_features is not None,
        "code": code_version,
        "data": data_digests,
        "classes": f"{classes[0]}-{classes[-1]}",
        "metrics": metrics,
        "passed": bool(passed),
        "try_number": len(entries) + 1,
        "check_number": checks_used + 1 if stage == "check" else None,
        "win_share_needed": bar,
    }
    log_file = Path(log_file)
    log_file.parent.mkdir(parents=True, exist_ok=True)
    with log_file.open("a") as handle:
        handle.write(json.dumps(entry, separators=(",", ":")) + "\n")
    return entry
