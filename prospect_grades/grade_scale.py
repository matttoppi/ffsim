"""Grade out of 4 and tiers (PG-014).

The score is `p_starter + p_elite` (an elite player counts twice). The grade
is 4 times the share of past drafted QB/RB/WR/TE in the same league whose
as-issued score is lower (ties count half), so 4.0 is above every past
prospect. Positions share one scale per league, so a QB in a 1QB league
grades lower than in Superflex. Tiers are fixed bands of that share; each
tier reports how often past players in it became starters and elite players.
"""

import numpy as np
import pandas as pd


# (tier, lowest share of past prospects below). About 80 drafted QB/RB/WR/TE per class.
TIERS = (
    ("Generational", 0.99),  # about 1 a class
    ("Elite", 0.92),         # about 6 a class
    ("Upside", 0.80),        # about 10 more: first-round rookie picks
    ("Draftable", 0.55),     # about 20 more: rookie rounds 2-4
    ("Avoid", 0.25),
    ("Undraftable", 0.0),
)
FIRST_REFERENCE_CLASS = 2014


def score(p_starter, p_elite):
    return np.asarray(p_starter, dtype=float) + np.asarray(p_elite, dtype=float)


class GradeScale:
    def fit(self, history):
        """`history`: as-issued grades with format_id, draft_class, p_starter, p_elite."""
        reference = history[history.draft_class.ge(FIRST_REFERENCE_CLASS)]
        self.reference = {
            format_id: np.sort(score(group.p_starter, group.p_elite))
            for format_id, group in reference.groupby("format_id")
        }
        self.classes = f"{reference.draft_class.min()}-{reference.draft_class.max()}"
        return self

    def share_below(self, format_id, value):
        values = self.reference[format_id]
        below = np.searchsorted(values, value, side="left")
        equal = np.searchsorted(values, value, side="right") - below
        return (below + 0.5 * equal) / len(values)

    def grade(self, format_id, p_starter, p_elite):
        """(grade out of 4, tier) for one prospect in one league."""
        share = float(self.share_below(format_id, float(score(p_starter, p_elite))))
        return round(4 * share, 1), tier_for(share)


def tier_for(share):
    return next(name for name, lowest in TIERS if share >= lowest)


def tier_table(graded):
    """Past hit rates by tier and league, mature classes only.

    `graded` holds format_id, tier, censored, p_starter, p_elite, starter_hit, elite_hit.
    """
    mature = graded[~graded.censored]
    rows = []
    for format_id, group in mature.groupby("format_id"):
        for name, _ in TIERS:
            members = group[group.tier.eq(name)]
            rows.append({
                "format_id": format_id,
                "tier": name,
                "players": int(len(members)),
                "predicted_starter": _mean(members.p_starter),
                "starter_rate": _mean(members.starter_hit),
                "predicted_elite": _mean(members.p_elite),
                "elite_rate": _mean(members.elite_hit),
            })
    return pd.DataFrame(rows)


def grade_history(history, scale):
    """Add grade and tier to every as-issued past grade."""
    graded = history.copy()
    pairs = [scale.grade(f, s, e) for f, s, e in zip(graded.format_id, graded.p_starter, graded.p_elite)]
    graded["grade"] = [grade for grade, _ in pairs]
    graded["tier"] = [tier for _, tier in pairs]
    return graded


def _mean(values):
    values = pd.Series(values, dtype=float)
    return round(float(values.mean()), 3) if len(values) else None
