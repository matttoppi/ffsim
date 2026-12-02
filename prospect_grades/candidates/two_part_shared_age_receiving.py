"""Two-part form with shared age and receiving coefficients, rank clipped to 1-250 (missing rank 180).

Source: round 1 of the model search, researcher proposal 1 as written
(GPT-6.2 Astra), which includes the shared coefficients of proposal 2. This is
the best setting of the researcher's screen of about 100 variants on the
practice set, so its practice score is optimistic. Settings are the
researcher's, fixed before the logged run.
"""

SPEC = {
    "rank_cap": 250,
    "two_part": {"missing_rank": 180.0, "logit_penalty": 3.0, "size_penalty": 30.0, "profile_weight": 0.5,
                 "slope_split": 4.0},
    "shared_profile_columns": ["age", "rec_yards_per_team_pass"],
}
