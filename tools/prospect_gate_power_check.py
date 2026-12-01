"""Gate power on synthetic outcomes only (no real label is read).

Synthetic truth per player:
  logit = -log(pick) + effect * z + 2.5
where z is rec_yards_share standardized within position (RB and WR designs
both contain it). Reports, per effect, the pass rate (class-bootstrap win
share >= 0.9) and the mean paired Brier difference over seeds.
"""
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
from prospect_grades import baseline, model  # noqa: E402
from prospect_grades.paths import derived_dir  # noqa: E402

seeds = int(sys.argv[1]) if len(sys.argv) > 1 else 20
inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
base = inputs[inputs.position.isin(["RB", "WR"]) & inputs.draft_class.le(2022)].copy()
base["format_id"] = "synthetic"
base["censored"] = False
share = base.rec_yards_share.fillna(base.groupby("position").rec_yards_share.transform("median"))
z = share.groupby(base.position).transform(lambda s: (s.clip(upper=s.quantile(0.99)) - s.mean()) / s.std())
for effect in (0.0, 0.2, 0.4, 0.6):
    wins, diffs = [], []
    for seed in range(seeds):
        rng = np.random.default_rng(1000 + seed)
        frame = base.copy()
        frame["hit"] = (rng.random(len(frame)) < 1 / (1 + np.exp(-(-np.log(frame.overall_pick) + effect * z + 2.5)))).astype(int)
        out = model.walk_forward(frame, "hit", "synthetic", ["RB", "WR"])
        out = out[out.draft_class.between(2014, 2022)]
        wins.append(baseline.class_bootstrap(out, "hit", "p_model", "p_capital_only", resamples=500))
        diffs.append(model.brier(out.p_model, out.hit) - model.brier(out.p_capital_only, out.hit))
    wins = np.array(wins)
    print(f"effect {effect}: pass rate {np.mean(wins >= 0.9):.2f}, median win share {np.median(wins):.2f}, "
          f"mean Brier diff {np.mean(diffs):+.5f}", flush=True)
