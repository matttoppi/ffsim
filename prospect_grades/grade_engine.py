"""Grade engines for the pre-draft board (PG-013).

An engine takes one prospect's pre-draft inputs and a projected-pick
distribution and returns, for each league format, the chance to be a starter
and an elite player. The board calls engines only through `grade`, so a model
can change without a change to the board.

The prospect mapping carries every pre-draft input the board has: position,
`espn_pre_draft_ranking` (the board rank on the ESPN scale) with its source
and date, age at the draft, the production inputs, `college_athlete_id`,
height, weight, and 40-yard time. Missing values are None.
"""

from typing import Mapping, Protocol

import numpy as np
import pandas as pd

from prospect_grades import model
from prospect_grades.pick_range import LAST_PICK, PickDistribution


LABELS = {"starter": "starter_hit", "elite": "elite_hit"}
MODEL_INPUTS = ["espn_pre_draft_ranking", "age", "college_athlete_id", *sorted(model.PRODUCTION_COLUMNS)]


class GradeEngine(Protocol):
    identifier: str
    placeholder: bool

    def grade(self, prospect: Mapping, picks: PickDistribution) -> dict:
        """{format_id: {"starter": probability, "elite": probability}}"""


def training_frame(labels, inputs):
    """Mature labelled picks joined to their pre-draft inputs."""
    mature = labels.loc[~labels.censored, ["draft_class", "overall_pick", "position", "format_id", *LABELS.values()]]
    return mature.merge(inputs[["draft_class", "overall_pick", *MODEL_INPUTS]],
                        on=["draft_class", "overall_pick"], how="left", validate="m:1")


def _class_span(frame):
    classes = sorted(frame.draft_class.unique())
    return f"classes_{classes[0]}-{classes[-1]}"


class PreDraftModel:
    """PG-011: projected rank (capped at 100, with a flag) plus penalized college inputs.

    It reads the board rank, age, and production, not the pick distribution:
    the model was fit on pre-draft ranks, so the spread between rank and pick
    is already in it.
    """

    placeholder = False

    def fit(self, train):
        self.identifier = f"predraft_pg011:{_class_span(train)}"
        self.format_ids = sorted(train.format_id.unique())
        self.models, self.penalties = {}, {}
        for (format_id, position), group in train.groupby(["format_id", "position"]):
            for name, label in LABELS.items():
                rank_c = model.choose_capital_c(group, label, model.projected_rank_inputs)
                extra_c = model.choose_extra_c(group, label, position, rank_c, model.CapitalModel,
                                               model.projected_rank_inputs)
                self.penalties[f"{format_id}/{position}/{name}"] = {"rank_c": rank_c, "college_c": extra_c}
                self.models[(format_id, position, name)] = model.FullModel(
                    position, rank_c, extra_c, model.CapitalModel, model.projected_rank_inputs,
                ).fit(group, label)
        return self

    def grade(self, prospect, picks=None):
        frame = pd.DataFrame([{column: prospect.get(column) for column in MODEL_INPUTS}])
        for column in MODEL_INPUTS:
            if column != "college_athlete_id":
                frame[column] = frame[column].astype(float)
        return {
            format_id: {
                name: float(model.probability(self.models[(format_id, prospect["position"], name)].logit(frame))[0])
                for name in LABELS
            }
            for format_id in self.format_ids
        }


class DraftCapitalModel:
    """Post-draft model (PG-010): draft capital alone, averaged over the pick distribution.

    Used for "grade if picked at X" and as a cross-check over the projected
    range. An undrafted draw is graded as the last pick, which overstates it.
    """

    placeholder = False

    def fit(self, train):
        self.identifier = f"draft_capital:{_class_span(train)}"
        self.format_ids = sorted(train.format_id.unique())
        all_picks = pd.DataFrame({"overall_pick": np.arange(1, LAST_PICK + 1)})
        self.tables = {}
        for (format_id, position), group in train.groupby(["format_id", "position"]):
            for name, label in LABELS.items():
                capital = model.CapitalModel(model.choose_capital_c(group, label)).fit(group, label)
                self.tables[(format_id, position, name)] = model.probability(capital.logit(all_picks))
        return self

    def grade(self, prospect, picks):
        index = picks.picks - 1
        return {
            format_id: {
                name: float(self.tables[(format_id, prospect["position"], name)][index].mean())
                for name in LABELS
            }
            for format_id in self.format_ids
        }
