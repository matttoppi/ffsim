"""Recruit national-rank score, every position (data search round 1, judge: Claude Opus 5.5).

Source: CollegeFootballData high-school recruit lists (247Sports composite),
cached by `college_sources`; linked by `predraft_measures.recruit_matches`.
Definition: log(101 / min(national ranking, 101)); 0 for a recruit ranked
outside the top 100 or with no match. Rank 1 gives 4.6, rank 10 gives 2.3,
rank 50 gives 0.7. Only ranks 1-100 count, because the 2000 and 2001 lists
hold only the top 119-130 recruits. Added to the QB, RB, WR, and TE profiles.
Fixed before any score.
"""

import numpy as np

from prospect_grades import predraft_measures
from prospect_grades.value_model import PROFILE

RANK_LIMIT = 101
SPEC = {"profile": {position: [*columns, "recruit_rank_score"] for position, columns in PROFILE.items()}}


def add_features(frame):
    matches = predraft_measures.recruit_matches(frame, predraft_measures.high_school_recruits(),
                                                predraft_measures.team_schools())
    ranking = matches.recruit_ranking.astype(float).fillna(RANK_LIMIT).clip(1, RANK_LIMIT)
    return frame.assign(recruit_rank_score=np.log(RANK_LIMIT / ranking))
