"""Combine bundle: RB and TE speed score, WR vertical jump (data search round 1, judge: Claude Opus 5.5).

Sources and definitions as `rb_speed_score.py`, `te_speed_score.py`, and
`wr_vertical.py`, all three together in one model. The contents were fixed
before any of the three was scored.
"""

from prospect_grades import predraft_measures
from prospect_grades.value_model import PROFILE

ADDED = {"RB": ["speed_score"], "TE": ["speed_score"], "WR": ["vertical"]}
SPEC = {"profile": {position: [*columns, *ADDED.get(position, [])] for position, columns in PROFILE.items()}}


def add_features(frame):
    drills = predraft_measures.combine_drills(frame, predraft_measures.combine_results(), ["vertical"])
    return frame.assign(
        speed_score=predraft_measures.speed_score(frame.weight_lb.astype(float), frame.forty.astype(float)),
        vertical=drills.vertical.astype(float))
