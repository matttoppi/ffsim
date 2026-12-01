"""Walk-forward prospect models (PG-009 amended, PG-011).

The comparator is a logistic regression on a cubic spline of log(pick). The
full model nests it: the comparator's fitted logit enters as an unpenalized
offset, and only the college inputs carry the L2 penalty. With the strongest
penalty the full model equals the comparator plus a free intercept.
"""

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import SplineTransformer

from prospect_grades.baseline import MIN_TRAINING_CLASSES, brier, training_classes


CAPITAL_C_GRID = (0.03, 0.1, 0.3, 1.0, 3.0)
EXTRA_C_GRID = (0.01, 0.03, 0.1, 0.3, 1.0, 3.0)
PRODUCTION = {
    "WR": ["rec_yards_share", "rec_yards_per_team_pass"],
    "TE": ["rec_yards_share", "rec_yards_per_team_pass"],
    "RB": ["scrimmage_yards_per_team_play", "rec_yards_share"],
    "QB": ["pass_yards_per_attempt", "rush_yards_per_game"],
}
SHARES = {"rec_yards_share"}
PRODUCTION_COLUMNS = {column for columns in PRODUCTION.values() for column in columns}


PROJECTED_RANK_CAP = 100


def actual_pick_inputs(frame):
    """Capital inputs after the draft: the actual overall pick."""
    return frame[["overall_pick"]].to_numpy(dtype=float), None


def projected_rank_inputs(frame):
    """Capital inputs before the draft (PG-011): min(rank, 100) and a "not in the top 100" flag."""
    rank = frame.espn_pre_draft_ranking.astype(float)
    outside = rank.isna() | (rank > PROJECTED_RANK_CAP)
    capped = rank.where(~outside, PROJECTED_RANK_CAP).clip(lower=1, upper=PROJECTED_RANK_CAP)
    return capped.to_numpy().reshape(-1, 1), outside.to_numpy(dtype=float).reshape(-1, 1)


class CapitalModel:
    """Logistic regression on a cubic spline of log(capital), plus an optional flag column."""

    def __init__(self, c_value, capital_inputs=actual_pick_inputs):
        self.c_value = c_value
        self.capital_inputs = capital_inputs

    def fit(self, train, label):
        values, flag = self.capital_inputs(train)
        log_values = np.log(values)
        # Knots come from players inside the capped range, so the cap value is not repeated.
        inside = log_values if flag is None else log_values[flag.ravel() == 0]
        knots = np.quantile(inside, [0.0, 1 / 3, 2 / 3, 1.0]).reshape(-1, 1)
        self.spline = SplineTransformer(knots=knots, degree=3, extrapolation="linear").fit(log_values)
        self.base_rate = train[label].mean()
        self.model = None
        if train[label].nunique() == 2:
            self.model = LogisticRegression(C=self.c_value, max_iter=2000).fit(self._design(train), train[label])
        return self

    def _design(self, frame):
        values, flag = self.capital_inputs(frame)
        design = self.spline.transform(np.log(values))
        return design if flag is None else np.hstack([design, flag])

    def logit(self, frame):
        if self.model is None:
            rate = np.clip(self.base_rate, 1e-6, 1 - 1e-6)
            return np.full(len(frame), np.log(rate / (1 - rate)))
        return self.model.decision_function(self._design(frame))


class BaseRateModel:
    """The training base rate; the offset for "college inputs alone"."""

    def __init__(self, *_args, **_kwargs):
        pass

    def fit(self, train, label):
        rate = np.clip(train[label].mean(), 1e-6, 1 - 1e-6)
        self.value = np.log(rate / (1 - rate))
        return self

    def logit(self, frame):
        return np.full(len(frame), self.value)


class CollegeInputs:
    """Age, production, and one "no college statistics" indicator; training statistics only."""

    def __init__(self, position):
        self.columns = ["age", *PRODUCTION[position]]

    def fit(self, train):
        self.medians, self.clips, self.means, self.scales = {}, {}, {}, {}
        for column in self.columns:
            values = train[column].astype(float)
            self.medians[column] = values.median()
            if column in SHARES:
                self.clips[column] = (values.quantile(0.01), values.quantile(0.99))
            cleaned = self._clean(column, values)
            self.means[column], self.scales[column] = cleaned.mean(), cleaned.std() or 1.0
        return self

    def _clean(self, column, values):
        values = values.astype(float).fillna(self.medians[column])
        return values.clip(*self.clips[column]) if column in self.clips else values

    def transform(self, frame):
        parts = [((self._clean(c, frame[c]) - self.means[c]) / self.scales[c]).to_numpy() for c in self.columns]
        parts.append(frame.college_athlete_id.isna().to_numpy(dtype=float))
        return np.column_stack(parts)


def _penalized_logistic(offset, features, outcomes, c_value):
    """Intercept and coefficients for logit = offset + a + X b, with L2 on b only."""
    outcomes = np.asarray(outcomes, dtype=float)

    def loss(params):
        logit = offset + params[0] + features @ params[1:]
        probability = 1 / (1 + np.exp(-logit))
        value = np.sum(np.logaddexp(0, logit) - outcomes * logit) + np.sum(params[1:] ** 2) / (2 * c_value)
        gradient = np.concatenate([[np.sum(probability - outcomes)],
                                   features.T @ (probability - outcomes) + params[1:] / c_value])
        return value, gradient

    return minimize(loss, np.zeros(features.shape[1] + 1), jac=True, method="L-BFGS-B").x


class FullModel:
    def __init__(self, position, capital_c, extra_c, capital_model=CapitalModel, capital_inputs=actual_pick_inputs):
        self.position, self.capital_c, self.extra_c = position, capital_c, extra_c
        self.capital_model, self.capital_inputs = capital_model, capital_inputs

    def fit(self, train, label):
        self.capital = self.capital_model(self.capital_c, self.capital_inputs).fit(train, label)
        self.inputs = CollegeInputs(self.position).fit(train)
        self.params = _penalized_logistic(self.capital.logit(train), self.inputs.transform(train), train[label], self.extra_c)
        return self

    def logit(self, frame):
        return self.capital.logit(frame) + self.params[0] + self.inputs.transform(frame) @ self.params[1:]


def probability(logit):
    return 1 / (1 + np.exp(-logit))


def _leave_one_class_out(train, label, make_model):
    predictions, outcomes = [], []
    for held_out in sorted(train.draft_class.unique()):
        inner = train[train.draft_class.ne(held_out)]
        fold = train[train.draft_class.eq(held_out)]
        predictions.append(probability(make_model().fit(inner, label).logit(fold)))
        outcomes.append(fold[label].to_numpy())
    return brier(np.concatenate(predictions), np.concatenate(outcomes))


def choose_capital_c(train, label, capital_inputs=actual_pick_inputs):
    scores = {c: _leave_one_class_out(train, label, lambda c=c: CapitalModel(c, capital_inputs)) for c in CAPITAL_C_GRID}
    return min(scores, key=scores.get)


def choose_extra_c(train, label, position, capital_c, capital_model=CapitalModel, capital_inputs=actual_pick_inputs):
    scores = {
        c: _leave_one_class_out(train, label, lambda c=c: FullModel(position, capital_c, c, capital_model, capital_inputs))
        for c in EXTRA_C_GRID
    }
    return min(scores, key=scores.get)


def predraft_walk_forward(frame, label, format_id, positions):
    """PG-011: pre-draft model, projected-pick comparator, college alone, and the actual-pick ceiling."""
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
            test = group[group.draft_class.eq(target)].copy()
            rank_c = choose_capital_c(train, label, projected_rank_inputs)
            rank_extra_c = choose_extra_c(train, label, position, rank_c, CapitalModel, projected_rank_inputs)
            alone_c = choose_extra_c(train, label, position, None, BaseRateModel)
            pick_c = choose_capital_c(train, label)
            test["p_predraft"] = probability(
                FullModel(position, rank_c, rank_extra_c, CapitalModel, projected_rank_inputs).fit(train, label).logit(test))
            test["p_projected_pick_only"] = probability(CapitalModel(rank_c, projected_rank_inputs).fit(train, label).logit(test))
            test["p_college_only"] = probability(FullModel(position, None, alone_c, BaseRateModel).fit(train, label).logit(test))
            test["p_actual_pick_only"] = probability(CapitalModel(pick_c).fit(train, label).logit(test))
            test["predraft_extra_c"] = rank_extra_c
            rows.append(test)
    return pd.concat(rows, ignore_index=True)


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
            test = group[group.draft_class.eq(target)].copy()
            capital_c = choose_capital_c(train, label)
            extra_c = choose_extra_c(train, label, position, capital_c)
            test["p_capital_only"] = probability(CapitalModel(capital_c).fit(train, label).logit(test))
            test["p_model"] = probability(FullModel(position, capital_c, extra_c).fit(train, label).logit(test))
            test["capital_c"], test["extra_c"] = capital_c, extra_c
            rows.append(test)
    return pd.concat(rows, ignore_index=True)
