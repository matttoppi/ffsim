"""Projected NFL pick range from a pre-draft ranking (PG-012).

The calibration pairs are ESPN's final pre-draft overall rank
(CollegeFootballData `preDraftRanking`) and the actual overall pick of
drafted QB, RB, WR, and TE. Only drafted players have a pick, so the model is
a normal regression on log(pick) truncated at the last pick:

    log(pick) ~ Normal(a + a_position + b * log(rank), sigma(rank)),
    sigma(rank) = exp(c + d * log(rank)), observed only if pick <= last pick.

A draw above the last pick is "undrafted". The rank is a regressor, so
keeping ranks up to MAX_RANK selects on the regressor and does not bias the
conditional model.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.stats import norm


POSITIONS = ("QB", "RB", "WR", "TE")
FIRST_CALIBRATION_CLASS = 2014  # ESPN ranks cover 85% or more of skill picks from 2014.
MAX_RANK = 300
LAST_PICK = 262
DRAWS = 4000
SEED = 2027


@dataclass(frozen=True)
class PickDistribution:
    """Monte Carlo draft slots for one prospect.

    `picks` holds the overall pick of each draw; an undrafted draw holds
    LAST_PICK and is marked in `undrafted`.
    """

    picks: np.ndarray
    undrafted: np.ndarray

    @classmethod
    def fixed(cls, pick):
        return cls(np.array([int(pick)]), np.array([False]))

    def summary(self):
        drafted = self.picks[~self.undrafted]
        quantiles = np.quantile(self.picks, [0.1, 0.5, 0.9])
        return {
            "pick_p10": int(round(quantiles[0])),
            "pick_median": int(round(quantiles[1])),
            "pick_p90": int(round(quantiles[2])),
            "p_undrafted": float(self.undrafted.mean()),
            "p_round_1": float((drafted <= 32).sum() / len(self.picks)),
        }


def calibration_pairs(inputs):
    """(draft_class, position, rank, pick, last_pick) for drafted skill players with a rank."""
    last_pick = inputs.groupby("draft_class").overall_pick.max().rename("class_last_pick")
    pairs = inputs[
        inputs.position.isin(POSITIONS)
        & inputs.draft_class.ge(FIRST_CALIBRATION_CLASS)
        & inputs.espn_pre_draft_ranking.between(1, MAX_RANK)
    ][["draft_class", "position", "player_name", "espn_pre_draft_ranking", "overall_pick"]]
    pairs = pairs.rename(columns={"espn_pre_draft_ranking": "rank", "overall_pick": "pick"})
    return pairs.join(last_pick, on="draft_class").reset_index(drop=True)


class PickRangeModel:
    def fit(self, pairs):
        self.classes = sorted(pairs.draft_class.unique())
        log_rank = np.log(pairs["rank"].to_numpy(dtype=float))
        log_pick = np.log(pairs.pick.to_numpy(dtype=float))
        log_last = np.log(pairs.class_last_pick.to_numpy(dtype=float) + 0.5)
        offsets = self._position_matrix(pairs.position)

        def negative_log_likelihood(params):
            mean, sigma = self._mean_sigma(params, log_rank, offsets)
            return -np.sum(norm.logpdf(log_pick, mean, sigma) - norm.logcdf(log_last, mean, sigma))

        start = np.array([0.0, 0.0, 0.0, 0.0, 1.0, -1.0, 0.0])
        result = minimize(negative_log_likelihood, start, method="L-BFGS-B")
        if not result.success:
            raise RuntimeError(f"pick range fit failed: {result.message}")
        self.params = result.x
        return self

    @staticmethod
    def _position_matrix(positions):
        # QB is the reference level.
        return np.column_stack([np.asarray(positions) == p for p in POSITIONS[1:]]).astype(float)

    @staticmethod
    def _mean_sigma(params, log_rank, offsets):
        mean = params[0] + offsets @ params[1:4] + params[4] * log_rank
        sigma = np.exp(params[5] + params[6] * log_rank)
        return mean, sigma

    def mean_sigma(self, position, rank):
        log_rank = np.log(np.atleast_1d(np.asarray(rank, dtype=float)))
        offsets = self._position_matrix(np.repeat(position, len(log_rank)))
        return self._mean_sigma(self.params, log_rank, offsets)

    def distribution(self, position, rank, standard_normals):
        """Draft slots from common standard-normal draws (one set for every prospect)."""
        mean, sigma = self.mean_sigma(position, rank)
        picks = np.exp(mean[0] + sigma[0] * standard_normals)
        undrafted = picks > LAST_PICK + 0.5
        picks = np.clip(np.rint(picks), 1, LAST_PICK).astype(int)
        return PickDistribution(picks, undrafted)

    def interval(self, position, rank, last_pick, coverage=0.8):
        """Central interval of the pick given that the player is drafted (truncated normal)."""
        mean, sigma = self.mean_sigma(position, rank)
        upper = norm.cdf(np.log(last_pick + 0.5), mean, sigma)
        tail = (1 - coverage) / 2
        return (np.exp(norm.ppf(upper * tail, mean, sigma)),
                np.exp(norm.ppf(upper * (1 - tail), mean, sigma)))

    def p_drafted(self, position, rank, last_pick=LAST_PICK):
        mean, sigma = self.mean_sigma(position, rank)
        return norm.cdf(np.log(last_pick + 0.5), mean, sigma)


def standard_normals(draws=DRAWS, seed=SEED):
    return np.random.default_rng(seed).standard_normal(draws)


def leave_one_class_out(pairs, coverage=0.8):
    """Share of held-out picks inside the drafted-only interval, by class."""
    rows = []
    for held_out in sorted(pairs.draft_class.unique()):
        model = PickRangeModel().fit(pairs[pairs.draft_class.ne(held_out)])
        test = pairs[pairs.draft_class.eq(held_out)]
        inside = []
        for row in test.itertuples(index=False):
            low, high = model.interval(row.position, row.rank, row.class_last_pick, coverage)
            inside.append(low[0] <= row.pick <= high[0])
        rows.append({"draft_class": held_out, "players": len(test), "inside_share": float(np.mean(inside))})
    return pd.DataFrame(rows)
