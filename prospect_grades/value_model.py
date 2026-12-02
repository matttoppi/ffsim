"""League-free prospect grade model (PG-015, PG-016).

Scout prior (ESPN rank, monotone) + capped, penalized college adjustment ->
expected position-relative value `E` -> grade out of 4 and tier chances.

An experiment can also set the two-part form (`ModelSpec.two_part`): the chance
of a positive outcome times its size, each fit on the rank and the college
profile. The defaults keep PG-016.
"""

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import lsq_linear, minimize
from scipy.special import expit

from prospect_grades.baseline import MIN_TRAINING_CLASSES, training_classes
from prospect_grades.value_target import POSITIONS, TIERS


RANK_CAP = 100
PICK_CAP = 262
SLOPE_PENALTY = 50.0
PROFILE_PENALTIES = (1.0, 3.0, 10.0, 30.0, 100.0, 300.0)
ADJUSTMENT_CAP = 0.25
GRADE_ANCHOR_QUANTILE = 0.99  # PG-015 amendments: one anchor, the top 1% scout expectation over all positions
PROFILE = {
    "QB": ["rush_yards_per_game", "age"],
    "RB": ["scrimmage_yards_per_team_play", "rec_yards_share", "age"],
    "WR": ["rec_yards_per_team_pass", "age"],
    "TE": ["rec_yards_per_team_pass", "age"],
}
PROFILE_COLUMNS = sorted({column for columns in PROFILE.values() for column in columns})
GRADE_TIERS = (
    ("Generational", 3.55),
    ("Elite", 3.00),
    ("Upside", 2.35),
    ("Draftable", 1.50),
    ("Avoid", 0.80),
    ("Undraftable", -np.inf),
)


SCALE_FLOOR = 0.15  # PG-016: weight of the college adjustment for the lowest-ranked prospects
TWO_PART_DEFAULTS = {
    "missing_rank": 180.0,    # rank given to a prospect with no ESPN rank, before the clip to `rank_cap`
    "logit_penalty": 3.0,     # ridge penalty of the positive-outcome logistic fit (scikit-learn C = 1/3)
    "size_penalty": 30.0,     # ridge penalty of the size fit on positive outcomes
    "profile_weight": 0.5,    # scale of the standardized college inputs in both fits
    "slope_split": 4.0,       # per-position rank slope = shared slope + deviation / slope_split
}


@dataclass(frozen=True)
class ModelSpec:
    """Settings of the grade model. The defaults are PG-016; an experiment candidate overrides some of them."""

    profile: dict = field(default_factory=lambda: {position: list(columns) for position, columns in PROFILE.items()})
    rank_cap: int = RANK_CAP
    slope_penalty: float = SLOPE_PENALTY
    profile_penalties: tuple = PROFILE_PENALTIES
    adjustment_cap: float = ADJUSTMENT_CAP
    scale_floor: float = SCALE_FLOOR
    # College inputs whose position blocks share one coefficient (each block is still standardized within its
    # position). Empty keeps one coefficient for each position and input (PG-016).
    shared_profile_columns: tuple = ()
    # None keeps the PG-016 form. A dict selects the two-part form; its keys override `TWO_PART_DEFAULTS`.
    two_part: dict = None

    def rank_basis(self, frame):
        return rank_basis(frame, self.rank_cap)

    def two_part_settings(self):
        unknown = set(self.two_part) - set(TWO_PART_DEFAULTS)
        if unknown:
            raise ValueError(f"unknown two_part settings {sorted(unknown)}")
        return {**TWO_PART_DEFAULTS, **self.two_part}


DEFAULT_SPEC = ModelSpec()


def rank_basis(frame, cap=RANK_CAP):
    rank = pd.to_numeric(frame.espn_pre_draft_ranking, errors="coerce").astype(float)
    outside = (rank.isna() | (rank > cap)).to_numpy(dtype=float)
    capped = rank.where(outside == 0, cap).clip(1, cap).to_numpy()
    return np.log((cap + 5) / (capped + 5)), np.maximum(0, np.log(35 / (capped + 5))), outside


def pick_basis(frame):
    pick = pd.to_numeric(frame.overall_pick, errors="coerce").astype(float).clip(1, PICK_CAP).to_numpy()
    return np.log(267 / (pick + 5)), np.maximum(0, np.log(37 / (pick + 5))), np.zeros(len(pick))


def grade_value(expected, anchor):
    return 4 * (1 - np.exp(-2 * np.maximum(np.asarray(expected, dtype=float), 0) / anchor))


def grade_tier(grade):
    return next(name for name, lowest in GRADE_TIERS if grade >= lowest)


class ScoutPrior:
    """y ~ position intercept + non-negative per-position slopes (pulled to pooled) on a monotone basis."""

    def __init__(self, basis=rank_basis, slope_penalty=SLOPE_PENALTY):
        self.basis = basis
        self.slope_penalty = slope_penalty

    def _columns(self, frame, pooled):
        b1, b2, outside = self.basis(frame)
        onehot = np.column_stack([frame.position.to_numpy() == p for p in POSITIONS]).astype(float)
        if pooled:
            return np.column_stack([onehot, b1, b2, outside])
        return np.column_stack([onehot, onehot * b1[:, None], onehot * b2[:, None], outside])

    def fit(self, train):
        y = train.y.to_numpy(dtype=float)
        n = len(POSITIONS)
        pooled = lsq_linear(self._columns(train, True), y,
                            bounds=([-np.inf] * n + [0, 0, -np.inf], [np.inf] * (n + 3))).x
        design = self._columns(train, False)
        weight = np.sqrt(self.slope_penalty)
        penalty_rows = np.zeros((2 * n, design.shape[1]))
        targets = np.zeros(2 * n)
        for index in range(2 * n):
            penalty_rows[index, n + index] = weight
            targets[index] = weight * pooled[n + index // n]
        lower = [-np.inf] * n + [0] * (2 * n) + [-np.inf]
        self.params = lsq_linear(np.vstack([design, penalty_rows]), np.concatenate([y, targets]),
                                 bounds=(lower, [np.inf] * design.shape[1])).x
        return self

    def predict(self, frame):
        return self._columns(frame, False) @ self.params

    def anchor(self, position):
        """Expected value at rank (or pick) 1 for a position."""
        return float(self.predict(pd.DataFrame({"position": [position], "espn_pre_draft_ranking": [1.0],
                                                "overall_pick": [1]}))[0])


class ProfileInputs:
    """Position blocks of standardized profile inputs plus one "no college statistics" flag.

    The blocks of a shared column (one for each position that uses it) are added into one column, so the column
    gets one coefficient for all positions. The blocks do not overlap, because each row has one position.
    """

    def __init__(self, profile=None, shared=()):
        self.profile = PROFILE if profile is None else profile
        self.shared = tuple(shared)
        unused = set(self.shared) - {column for columns in self.profile.values() for column in columns}
        if unused:
            raise ValueError(f"shared profile columns {sorted(unused)} are not in the profile")

    def fit(self, train):
        self.stats = {}
        for position, columns in self.profile.items():
            group = train[train.position.eq(position)]
            for column in columns:
                values = pd.to_numeric(group[column], errors="coerce").astype(float)
                low, high = values.quantile(0.01), values.quantile(0.99)
                median = values.median()
                cleaned = values.fillna(median).clip(low, high)
                self.stats[(position, column)] = (median, low, high, cleaned.mean(), cleaned.std() or 1.0)
        return self

    def transform(self, frame):
        blocks = []
        shared = {column: np.zeros(len(frame)) for column in self.shared}
        for position, columns in self.profile.items():
            mask = frame.position.eq(position).to_numpy()
            for column in columns:
                median, low, high, mean, scale = self.stats[(position, column)]
                values = pd.to_numeric(frame[column], errors="coerce").astype(float).fillna(median).clip(low, high)
                block = np.where(mask, (values.to_numpy() - mean) / scale, 0.0)
                if column in shared:
                    shared[column] += block
                else:
                    blocks.append(block)
        blocks.extend(shared.values())
        blocks.append(frame.college_athlete_id.isna().to_numpy(dtype=float))
        return np.column_stack(blocks)


def scout_scale(scout, anchors, floor=SCALE_FLOOR):
    """PG-016: the college adjustment grows with the scout expectation (more for highly ranked prospects)."""
    return floor + (1 - floor) * np.clip(np.asarray(scout, dtype=float) / anchors, 0, 1)


def _scaled_profile(profile, frame, scout, anchors, floor=SCALE_FLOOR):
    return profile.transform(frame) * scout_scale(scout, anchors, floor)[:, None]


def _ridge(features, target, penalty):
    gram = features.T @ features + penalty * np.eye(features.shape[1])
    return np.linalg.solve(gram, features.T @ target)


def _slope_penalty_matrix(split):
    """Ridge penalty on the per-position rank slopes `s`, written for slopes that are fit directly.

    The penalty is the one of slopes written as `s_p = c + d_p / split` with `c**2 + sum(d_p**2)` penalized,
    minimized over the shared slope `c`. Fitting `s` directly lets each slope have the bound `s_p >= 0`.
    """
    count = len(POSITIONS)
    share = split ** 2 / (1 + count * split ** 2)
    ones = np.ones((count, count))
    deviation = np.eye(count) - share * ones
    return share ** 2 * ones + split ** 2 * deviation.T @ deviation


def _penalty_root(penalty_matrix):
    values, vectors = np.linalg.eigh(penalty_matrix)
    return np.sqrt(np.clip(values, 0, None))[:, None] * vectors.T


class TwoPartModel:
    """Two-part form: E = P(y > 0) * clip(size, 0, 2).

    - P(y > 0): ridge logistic regression on all training rows.
    - size: ridge least squares on the rows with y > 0.
    Both use one intercept (not penalized), position offsets, per-position slopes on
    `log(105 / (rank + 5))` that are never negative, and the scaled college profile. With the profile at zero,
    both parts never fall as the rank improves, so the scout value is monotone in the rank.
    """

    def __init__(self, spec):
        self.spec = spec
        self.settings = spec.two_part_settings()

    def _rank_term(self, frame):
        rank = pd.to_numeric(frame.espn_pre_draft_ranking, errors="coerce").astype(float)
        rank = rank.fillna(self.settings["missing_rank"]).clip(1, self.spec.rank_cap).to_numpy()
        return np.log(105 / (rank + 5))

    def _design(self, frame, profile):
        onehot = np.column_stack([frame.position.to_numpy() == p for p in POSITIONS]).astype(float)
        return np.column_stack([np.ones(len(frame)), onehot, onehot * self._rank_term(frame)[:, None],
                                profile * self.settings["profile_weight"]])

    def _penalty(self, width):
        count = len(POSITIONS)
        matrix = np.eye(width)
        matrix[0, 0] = 0
        matrix[1 + count:1 + 2 * count, 1 + count:1 + 2 * count] = _slope_penalty_matrix(self.settings["slope_split"])
        return matrix

    def _bounds(self, width):
        count = len(POSITIONS)
        lower = np.full(width, -np.inf)
        lower[1 + count:1 + 2 * count] = 0
        return lower

    def fit(self, train, profile):
        design = self._design(train, profile)
        y = train.y.to_numpy(dtype=float)
        width = design.shape[1]
        penalty, lower = self._penalty(width), self._bounds(width)
        positive = (y > 0).astype(float)
        strength = self.settings["logit_penalty"]

        def loss(params):
            z = design @ params
            value = np.sum(np.logaddexp(0, z) - positive * z) + strength / 2 * params @ penalty @ params
            gradient = design.T @ (expit(z) - positive) + strength * penalty @ params
            return value, gradient

        bounds = [(None if np.isinf(low) else low, None) for low in lower]
        result = minimize(loss, np.zeros(width), jac=True, method="L-BFGS-B", bounds=bounds,
                          options={"maxiter": 2000, "ftol": 1e-13, "gtol": 1e-9})
        self.chance_params = result.x
        rows = y > 0
        root = np.sqrt(self.settings["size_penalty"]) * _penalty_root(penalty)
        self.size_params = lsq_linear(np.vstack([design[rows], root]), np.concatenate([y[rows], np.zeros(width)]),
                                      bounds=(lower, np.full(width, np.inf)), tol=1e-12).x
        self.profile_width = profile.shape[1]
        return self

    def mean(self, frame, profile):
        design = self._design(frame, profile)
        return expit(design @ self.chance_params) * np.clip(design @ self.size_params, 0, 2)

    def predict(self, frame):
        """Scout value: the mean with every college input at zero (the position average, college statistics known)."""
        return self.mean(frame, np.zeros((len(frame), self.profile_width)))

    def anchor(self, position):
        return float(self.predict(pd.DataFrame({"position": [position], "espn_pre_draft_ranking": [1.0]}))[0])


class TierLink:
    """Cumulative logit: P(tier >= k) = sigmoid(a_k + b * E), k = contributor, starter, elite."""

    def fit(self, expected, tiers):
        levels = np.array([TIERS.index(t) for t in tiers])
        expected = np.asarray(expected, dtype=float)

        def loss(params):
            cuts, slope = np.sort(params[:3])[::-1], params[3]
            probabilities = self._cumulative(cuts, slope, expected)
            bounds = np.column_stack([np.ones(len(expected)), probabilities, np.zeros(len(expected))])
            chosen = bounds[np.arange(len(levels)), levels] - bounds[np.arange(len(levels)), levels + 1]
            return -np.sum(np.log(np.clip(chosen, 1e-12, 1)))

        result = minimize(loss, np.array([-1.0, -2.0, -3.0, 3.0]), method="Nelder-Mead",
                          options={"maxiter": 5000, "xatol": 1e-6, "fatol": 1e-8})
        self.cuts, self.slope = np.sort(result.x[:3])[::-1], result.x[3]
        return self

    @staticmethod
    def _cumulative(cuts, slope, expected):
        return 1 / (1 + np.exp(-(cuts[None, :] + slope * expected[:, None])))

    def chances(self, expected):
        cumulative = self._cumulative(self.cuts, self.slope, np.asarray(expected, dtype=float))
        return {"contributor": cumulative[:, 0], "starter": cumulative[:, 1], "elite": cumulative[:, 2]}


class ValueModel:
    def __init__(self, spec=DEFAULT_SPEC):
        self.spec = spec

    def _scout_prior(self):
        return ScoutPrior(self.spec.rank_basis, self.spec.slope_penalty)

    def _profile_inputs(self):
        return ProfileInputs(self.spec.profile, self.spec.shared_profile_columns)

    def fit(self, train, penalty=None):
        spec = self.spec
        if spec.two_part is not None:
            return self._fit_two_part(train)
        self.scout = self._scout_prior().fit(train)
        self.anchors = {p: self.scout.anchor(p) for p in POSITIONS}
        # `y` is already measured against each position's own elite line, so one anchor gives a tier the same
        # meaning at every position (a per-position anchor graded top TEs above their record).
        shared = float(np.quantile(self.scout.predict(train), GRADE_ANCHOR_QUANTILE))
        self.grade_anchors = {p: shared for p in POSITIONS}
        self.penalty = penalty if penalty is not None else self._choose_penalty(train)
        self.profile = self._profile_inputs().fit(train)
        residual = train.y.to_numpy(dtype=float) - self.scout.predict(train)
        train_anchors = np.array([self.anchors[p] for p in train.position])
        self.weights = _ridge(_scaled_profile(self.profile, train, self.scout.predict(train), train_anchors,
                                              spec.scale_floor), residual, self.penalty)
        return self._fit_links(train, "value_pg016")

    def _fit_two_part(self, train):
        settings = self.spec.two_part_settings()
        self.profile = self._profile_inputs().fit(train)
        self.scout = TwoPartModel(self.spec).fit(train, self.profile.transform(train))
        self.anchors = {p: self.scout.anchor(p) for p in POSITIONS}
        shared = float(np.quantile(self.scout.predict(train), GRADE_ANCHOR_QUANTILE))
        self.grade_anchors = {p: shared for p in POSITIONS}
        self.penalty = f"two-part: logit {settings['logit_penalty']:g}, size {settings['size_penalty']:g}"
        return self._fit_links(train, "value_two_part")

    def _fit_links(self, train, form):
        fitted = self._expected(train)
        self.link = TierLink().fit(fitted["expected"], train.outcome_tier)
        self.scout_link = TierLink().fit(np.maximum(fitted["scout"], 0), train.outcome_tier)
        self.capital = ScoutPrior(pick_basis, self.spec.slope_penalty).fit(train)
        classes = sorted(train.draft_class.unique())
        self.identifier = f"{form}:classes_{classes[0]}-{classes[-1]}"
        return self

    def _choose_penalty(self, train):
        spec = self.spec
        scores = {}
        classes = sorted(train.draft_class.unique())
        for penalty in spec.profile_penalties:
            errors = []
            for held_out in classes:
                inner, fold = train[train.draft_class.ne(held_out)], train[train.draft_class.eq(held_out)]
                scout = self._scout_prior().fit(inner)
                profile = self._profile_inputs().fit(inner)
                inner_anchors = {p: scout.anchor(p) for p in POSITIONS}
                inner_scout = scout.predict(inner)
                inner_scaled = _scaled_profile(profile, inner, inner_scout, np.array([inner_anchors[p] for p in inner.position]),
                                               spec.scale_floor)
                weights = _ridge(inner_scaled, inner.y.to_numpy(dtype=float) - inner_scout, penalty)
                anchors = np.array([inner_anchors[p] for p in fold.position])
                fold_scout = scout.predict(fold)
                adjustment = np.clip(_scaled_profile(profile, fold, fold_scout, anchors, spec.scale_floor) @ weights,
                                     -spec.adjustment_cap * anchors, spec.adjustment_cap * anchors)
                errors.append((np.maximum(fold_scout + adjustment, 0) - fold.y.to_numpy(dtype=float)) ** 2)
            scores[penalty] = float(np.mean(np.concatenate(errors)))
        return min(scores, key=scores.get)

    def _expected(self, frame):
        scout = self.scout.predict(frame)
        anchors = np.array([self.anchors[p] for p in frame.position])
        cap = self.spec.adjustment_cap
        if self.spec.two_part is not None:
            change = self.scout.mean(frame, self.profile.transform(frame)) - scout
        else:
            change = _scaled_profile(self.profile, frame, scout, anchors, self.spec.scale_floor) @ self.weights
        adjustment = np.clip(change, -cap * anchors, cap * anchors)
        return {"scout": scout, "adjustment": adjustment, "expected": np.maximum(scout + adjustment, 0),
                "anchor": np.array([self.grade_anchors[p] for p in frame.position])}

    def predict(self, frame):
        parts = self._expected(frame)
        chances = self.link.chances(parts["expected"])
        out = pd.DataFrame({
            "scout_value": parts["scout"],
            "adjustment": parts["adjustment"],
            "expected": parts["expected"],
            "scout_grade": grade_value(parts["scout"], parts["anchor"]),
            "grade": grade_value(parts["expected"], parts["anchor"]),
            "p_contributor": chances["contributor"],
            "p_starter": chances["starter"],
            "p_elite": chances["elite"],
        }, index=frame.index)
        out["tier"] = [grade_tier(g) for g in out.grade]
        return out

    def capital_grade(self, position, picks):
        """Grade if drafted at each pick (draft-capital view)."""
        frame = pd.DataFrame({"position": position, "overall_pick": np.asarray(picks)})
        return grade_value(self.capital.predict(frame), self.grade_anchors[position])


def walk_forward(frame, first_class=None, log=print, spec=DEFAULT_SPEC, last_class=None):
    """As-issued predictions: each class from mature classes known before its draft (PG-007)."""
    mature = frame[~frame.censored]
    mature_classes = set(mature.draft_class)
    rows = []
    for target in sorted(frame.draft_class.unique()):
        if (first_class and target < first_class) or (last_class and target > last_class):
            continue
        classes = training_classes(target, mature_classes)
        if len(classes) < MIN_TRAINING_CLASSES:
            continue
        fitted = ValueModel(spec).fit(mature[mature.draft_class.isin(classes)])
        test = frame[frame.draft_class.eq(target)]
        predicted = fitted.predict(test)
        scout_chances = fitted.scout_link.chances(np.maximum(predicted.scout_value, 0))
        rows.append(pd.concat([test, predicted], axis=1).assign(
            scout_p_starter=scout_chances["starter"], scout_p_elite=scout_chances["elite"],
            profile_penalty=fitted.penalty, training_classes=f"{classes[0]}-{classes[-1]}"))
        log(f"as-issued {target}: trained on {classes[0]}-{classes[-1]}, penalty {fitted.penalty}")
    return pd.concat(rows, ignore_index=True)
