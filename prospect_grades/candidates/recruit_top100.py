"""Top-100 high-school recruit flag, every position (data search round 1, judge: Claude Opus 5.5).

Source: CollegeFootballData high-school recruit lists (247Sports composite),
cached by `college_sources`; linked by `predraft_measures.recruit_matches`.
Definition: 1 when the matched recruit's national ranking is 100 or better,
else 0 (also 0 when no recruit matches). The 2000 and 2001 lists hold only the
top 119-130 recruits, so a cutoff inside that range means the same in every
class. Added to the QB, RB, WR, and TE profiles. Fixed before any score.
Fills a gap that the researcher (GPT-6.2 Astra) named: the recruiting rating
itself was not tested.
"""

from prospect_grades import predraft_measures
from prospect_grades.value_model import PROFILE

TOP_RANKING = 100
SPEC = {"profile": {position: [*columns, "recruit_top100"] for position, columns in PROFILE.items()}}


def add_features(frame):
    matches = predraft_measures.recruit_matches(frame, predraft_measures.high_school_recruits(),
                                                predraft_measures.team_schools())
    return frame.assign(recruit_top100=matches.recruit_ranking.le(TOP_RANKING).astype(float))
