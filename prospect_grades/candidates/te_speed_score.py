"""TE weight-adjusted speed (speed score), TE only (data search round 1, judge: Claude Opus 5.5).

Source: nflverse combine 40-yard time (already the `forty` input column, joined
by the inputs build) and the pre-draft weight `weight_lb`. Definition:
weight_lb * 200 / forty ** 4. No 40 time gives a gap, filled by the model
with the training median. Added to the TE profile. Fixed before any score.
Fills a gap that the researcher (GPT-6.2 Astra) named: single combine measures.
"""

from prospect_grades.predraft_measures import speed_score
from prospect_grades.value_model import PROFILE

POSITIONS = ("TE",)
SPEC = {"profile": {position: [*columns, *(["speed_score"] if position in POSITIONS else [])]
                    for position, columns in PROFILE.items()}}


def add_features(frame):
    return frame.assign(speed_score=speed_score(frame.weight_lb.astype(float), frame.forty.astype(float)))
