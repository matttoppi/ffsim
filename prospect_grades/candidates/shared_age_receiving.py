"""One shared coefficient for age (all positions) and for receiving yards per team pass (WR and TE).

Source: round 1 of the model search, researcher proposal 2 (GPT-6.2 Astra). The
PG-016 form is unchanged; each input is still standardized within its position,
then the position blocks of the two inputs are added into one column each, so
the ridge fits one weight per input instead of one per position. Settings fixed
before the logged run (the researcher's proposal as written).
"""

SPEC = {"shared_profile_columns": ["age", "rec_yards_per_team_pass"]}
