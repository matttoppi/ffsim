"""WR vertical jump, WR only (data search round 1, judge: Claude Opus 5.5).

Source: nflverse combine (`vertical`, inches), cached by `sources.snapshot`;
joined by `predraft_measures.combine_drills` on combine year = draft class and
a normalized name unique in that year. No jump gives a gap, filled by the
model with the training median. Added to the WR profile. Fixed before any
score. Fills a gap that the researcher (GPT-6.2 Astra) named: single combine
measures (the researcher cited a study with a WR vertical signal).
"""

from prospect_grades import predraft_measures
from prospect_grades.value_model import PROFILE

SPEC = {"profile": {position: [*columns, *(["vertical"] if position == "WR" else [])]
                    for position, columns in PROFILE.items()}}


def add_features(frame):
    drills = predraft_measures.combine_drills(frame, predraft_measures.combine_results(), ["vertical"])
    return frame.assign(vertical=drills.vertical.astype(float))
