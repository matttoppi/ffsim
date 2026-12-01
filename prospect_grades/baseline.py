"""Walk-forward draft-capital baseline and pick-range hit rates (PG-007)."""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from prospect_grades.labels import OUTCOME_YEARS
from prospect_grades.sources import FIRST_SEASON


MIN_TRAINING_CLASSES = 6
GATE_SEED = 2027
GATE_RESAMPLES = 2000
PICK_RANGES = (
    ("Picks 1-12", 1, 12),
    ("Picks 13-32", 13, 32),
    ("Round 2 range (33-64)", 33, 64),
    ("Round 3 range (65-100)", 65, 100),
    ("Picks 101-160", 101, 160),
    ("Picks 161+", 161, 10_000),
)


def training_classes(target_class, mature_classes):
    """Classes whose outcome was known before the target class's draft."""
    return sorted(c for c in mature_classes if FIRST_SEASON <= c <= target_class - OUTCOME_YEARS)


def walk_forward(labels, label):
    """Predict each class from earlier mature classes only, per position and format."""
    mature = labels[~labels.censored]
    mature_classes = set(mature.draft_class)
    rows = []
    for (format_id, position), group in labels.groupby(["format_id", "position"]):
        for target_class in sorted(group.draft_class.unique()):
            train_classes = training_classes(target_class, mature_classes)
            if len(train_classes) < MIN_TRAINING_CLASSES:
                continue
            train = mature[
                mature.format_id.eq(format_id) & mature.position.eq(position)
                & mature.draft_class.isin(train_classes)
            ]
            test = group[group.draft_class.eq(target_class)]
            base_rate = train[label].mean()
            rows.append(test.assign(
                p_capital=_fit_predict(train, test, label, base_rate),
                p_base_rate=base_rate,
                training_classes=f"{train_classes[0]}-{train_classes[-1]}",
            ))
    return pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()


def _fit_predict(train, test, label, base_rate):
    if train[label].nunique() < 2:
        return np.full(len(test), base_rate)
    model = LogisticRegression()
    model.fit(np.log(train[["overall_pick"]].to_numpy(dtype=float)), train[label])
    return model.predict_proba(np.log(test[["overall_pick"]].to_numpy(dtype=float)))[:, 1]


def brier(probabilities, outcomes):
    return float(np.mean((np.asarray(probabilities) - np.asarray(outcomes)) ** 2))


def class_bootstrap(predictions, label, model_column, baseline_column, seed=GATE_SEED, resamples=GATE_RESAMPLES):
    """Share of class resamples in which model_column has the lower Brier score."""
    rng = np.random.default_rng(seed)
    classes = np.array(sorted(predictions.draft_class.unique()))
    by_class = {c: predictions[predictions.draft_class.eq(c)] for c in classes}
    wins = 0
    for _ in range(resamples):
        sample = pd.concat([by_class[c] for c in rng.choice(classes, size=len(classes), replace=True)])
        wins += brier(sample[model_column], sample[label]) < brier(sample[baseline_column], sample[label])
    return wins / resamples


def pick_range_table(labels):
    """Descriptive hit rates of mature classes by pick range."""
    mature = labels[~labels.censored]
    rows = []
    for (format_id, position), group in mature.groupby(["format_id", "position"]):
        for name, low, high in PICK_RANGES:
            players = group[group.overall_pick.between(low, high)]
            rows.append({
                "format_id": format_id,
                "position": position,
                "pick_range": name,
                "players": len(players),
                "starter_hit_rate": players.starter_hit.mean() if len(players) else np.nan,
                "elite_hit_rate": players.elite_hit.mean() if len(players) else np.nan,
                "mean_value": players.value.mean() if len(players) else np.nan,
            })
    return pd.DataFrame(rows)


def evaluation_summary(predictions, label):
    mature = predictions[~predictions.censored]
    rows = []
    for (format_id, position), group in mature.groupby(["format_id", "position"]):
        rows.append({
            "format_id": format_id,
            "position": position,
            "label": label,
            "test_classes": f"{group.draft_class.min()}-{group.draft_class.max()}",
            "players": len(group),
            "hit_rate": group[label].mean(),
            "brier_capital": brier(group.p_capital, group[label]),
            "brier_base_rate": brier(group.p_base_rate, group[label]),
        })
    summary = pd.DataFrame(rows)
    summary["brier_skill"] = 1 - summary.brier_capital / summary.brier_base_rate
    return summary
