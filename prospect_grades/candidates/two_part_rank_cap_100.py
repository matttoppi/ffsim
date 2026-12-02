"""Two-part form, PG-016 college profile, PG-016 rank cap 100 (a missing rank is clipped to 100).

Source: round 1 of the model search, researcher proposal 1 (GPT-6.2 Astra),
with the PG-016 rank cap kept. Proposal 1 also raises the rank cap to 250,
which is frozen PG-016 candidate 3 on its own; this file separates the gain of
the two-part form from the gain of the higher cap. Settings fixed before the
logged run.
"""

SPEC = {
    "rank_cap": 100,
    "two_part": {"missing_rank": 180.0, "logit_penalty": 3.0, "size_penalty": 30.0, "profile_weight": 0.5,
                 "slope_split": 4.0},
}
