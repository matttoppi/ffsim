"""Recruit rank score at every position plus the combine bundle (data search round 1, judge: Claude Opus 5.5).

Definitions as `recruit_rank_score.py` and `combine_bundle.py`, together in one
model. The judge's own idea 2 of 3. The contents were fixed before any of the
parts was scored.
"""

import numpy as np

from prospect_grades import predraft_measures
from prospect_grades.value_model import PROFILE

RANK_LIMIT = 101
ADDED = {"RB": ["speed_score"], "TE": ["speed_score"], "WR": ["vertical"]}
SPEC = {"profile": {position: [*columns, "recruit_rank_score", *ADDED.get(position, [])]
                    for position, columns in PROFILE.items()}}


def add_features(frame):
    matches = predraft_measures.recruit_matches(frame, predraft_measures.high_school_recruits(),
                                                predraft_measures.team_schools())
    ranking = matches.recruit_ranking.astype(float).fillna(RANK_LIMIT).clip(1, RANK_LIMIT)
    drills = predraft_measures.combine_drills(frame, predraft_measures.combine_results(), ["vertical"])
    return frame.assign(
        recruit_rank_score=np.log(RANK_LIMIT / ranking),
        speed_score=predraft_measures.speed_score(frame.weight_lb.astype(float), frame.forty.astype(float)),
        vertical=drills.vertical.astype(float))
