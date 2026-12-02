"""Two-part form, PG-016 college profile, ESPN rank clipped to 1-250 (missing rank 180).

Source: round 1 of the model search, researcher proposal 1 (GPT-6.2 Astra),
without the shared coefficients of proposal 2. E = P(y > 0) * clip(size, 0, 2):
a ridge logistic fit for the chance of a positive outcome and a ridge fit of
the size on positive outcomes, both on position offsets, non-negative
per-position slopes on log(105 / (rank + 5)), and the college profile. The
scout value is E with the profile at zero; the college adjustment is capped at
0.25 times the rank-1 scout value. Settings are the researcher's, fixed before
the logged run.
"""

SPEC = {
    "rank_cap": 250,
    "two_part": {"missing_rank": 180.0, "logit_penalty": 3.0, "size_penalty": 30.0, "profile_weight": 0.5,
                 "slope_split": 4.0},
}
