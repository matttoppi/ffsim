"""Phase 1 walk-forward model and its draft-capital-only comparator (PG-009)."""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import SplineTransformer

from prospect_grades.baseline import MIN_TRAINING_CLASSES, brier, training_classes


C_GRID = (0.03, 0.1, 0.3, 1.0, 3.0)
PRODUCTION = {
    "WR": ["rec_yards_share", "rec_td_share", "rec_yards_per_team_pass"],
    "TE": ["rec_yards_share", "rec_td_share", "rec_yards_per_team_pass"],
    "RB": ["scrimmage_yards_per_team_play", "rec_yards_share"],
    "QB": ["pass_yards_per_attempt", "rush_yards_per_game"],
}
SHARES = {"rec_yards_share", "rec_td_share"}
BLOCKS = {
    "age": ["age"],
    "size": ["weight_lb", "height_in"],
    "athletic": ["forty"],
}


class Design:
    """Inputs to a design matrix, with every statistic taken from training rows only."""

    def __init__(self, position, capital_only):
        self.capital_only = capital_only
        self.columns = [] if capital_only else [
            *BLOCKS["age"], *BLOCKS["size"], *BLOCKS["athletic"], *PRODUCTION[position],
        ]

    def fit(self, train):
        log_pick = np.log(train[["overall_pick"]].to_numpy(dtype=float))
        knots = np.quantile(log_pick, [0.0, 1 / 3, 2 / 3, 1.0]).reshape(-1, 1)
        self.spline = SplineTransformer(knots=knots, degree=3, extrapolation="linear").fit(log_pick)
        self.medians, self.clips, self.means, self.scales = {}, {}, {}, {}
        for column in self.columns:
            values = train[column].astype(float)
            self.medians[column] = values.median()
            if column in SHARES:
                self.clips[column] = (values.quantile(0.01), values.quantile(0.99))
            filled = self._clean(column, values)
            self.means[column], self.scales[column] = filled.mean(), filled.std() or 1.0
        return self

    def _clean(self, column, values):
        values = values.astype(float).fillna(self.medians[column])
        if column in self.clips:
            values = values.clip(*self.clips[column])
        return values

    def transform(self, frame):
        parts = [self.spline.transform(np.log(frame[["overall_pick"]].to_numpy(dtype=float)))]
        for column in self.columns:
            standardized = (self._clean(column, frame[column]) - self.means[column]) / self.scales[column]
            parts.append(standardized.to_numpy().reshape(-1, 1))
            if column in ("age", "forty") or column in PRODUCTION_ALL:
                parts.append(frame[column].isna().to_numpy(dtype=float).reshape(-1, 1))
        return np.hstack(parts)


PRODUCTION_ALL = {column for columns in PRODUCTION.values() for column in columns}


def _fit(train, label, position, capital_only, c_value):
    design = Design(position, capital_only).fit(train)
    if train[label].nunique() < 2:
        return design, None
    model = LogisticRegression(C=c_value, max_iter=2000).fit(design.transform(train), train[label])
    return design, model


def _predict(design, model, frame, base_rate):
    if model is None:
        return np.full(len(frame), base_rate)
    return model.predict_proba(design.transform(frame))[:, 1]


def choose_c(train, label, position, capital_only):
    """Leave-one-class-out Brier score on training classes only."""
    classes = sorted(train.draft_class.unique())
    scores = {}
    for c_value in C_GRID:
        predictions, outcomes = [], []
        for held_out in classes:
            inner = train[train.draft_class.ne(held_out)]
            design, model = _fit(inner, label, position, capital_only, c_value)
            fold = train[train.draft_class.eq(held_out)]
            predictions.append(_predict(design, model, fold, inner[label].mean()))
            outcomes.append(fold[label].to_numpy())
        scores[c_value] = brier(np.concatenate(predictions), np.concatenate(outcomes))
    return min(scores, key=scores.get)


def walk_forward(frame, label, format_id, positions):
    """Predict each class from mature earlier classes: full model and capital-only."""
    data = frame[frame.format_id.eq(format_id) & frame.position.isin(positions)]
    mature = data[~data.censored]
    mature_classes = set(mature.draft_class)
    rows = []
    for position in positions:
        group = data[data.position.eq(position)]
        for target in sorted(group.draft_class.unique()):
            classes = training_classes(target, mature_classes)
            if len(classes) < MIN_TRAINING_CLASSES:
                continue
            train = mature[mature.position.eq(position) & mature.draft_class.isin(classes)]
            test = group[group.draft_class.eq(target)]
            result = test.copy()
            for name, capital_only in (("p_model", False), ("p_capital_only", True)):
                c_value = choose_c(train, label, position, capital_only)
                design, model = _fit(train, label, position, capital_only, c_value)
                result[name] = _predict(design, model, test, train[label].mean())
                result[f"{name}_c"] = c_value
            rows.append(result)
    return pd.concat(rows, ignore_index=True)
