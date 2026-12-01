import argparse
import json
from datetime import date

import pandas as pd

from ffsim.paths import PROJECT_ROOT

import numpy as np

from prospect_grades import baseline, college, college_sources, market, model, sources
from prospect_grades.formats import load_formats
from prospect_grades.labels import build_labels, drafted_sample
from prospect_grades.paths import OUTPUT_DIR, derived_dir, raw_dir
from prospect_grades.season_scoring import score_seasons, skill_season_rows
from prospect_grades.tiers import assign_season_tiers


GATE_FORMAT = "duck_10t_1qb"
GATE_POSITIONS = ("RB", "WR")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m prospect_grades")
    parser.add_argument("command", choices=("snapshot", "labels", "baseline", "market-snapshot", "college", "gate", "predraft"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    {
        "snapshot": run_snapshot,
        "labels": run_labels,
        "baseline": run_baseline,
        "market-snapshot": run_market_snapshot,
        "college": run_college,
        "gate": run_gate,
        "predraft": run_predraft,
    }[args.command](args.as_of)


def run_snapshot(as_of):
    sources.snapshot(as_of)


def run_market_snapshot(as_of):
    failures = market.snapshot_market(as_of, market.read_env_file(PROJECT_ROOT / ".env", "FANTASYPROS_API_KEY"))
    failures += market.snapshot_draft_prospects(as_of)
    if failures:
        raise SystemExit(f"market snapshot failed for {failures}")


def run_labels(as_of):
    nflverse = raw_dir() / "nflverse"
    rows = pd.concat([
        skill_season_rows(pd.read_parquet(sources.stats_file(season)), pd.read_parquet(sources.events_file(season)))
        for season in range(sources.FIRST_SEASON, sources.current_season(as_of) + 1)
    ], ignore_index=True)
    tiered = pd.concat(
        [assign_season_tiers(score_seasons(rows, league_format), league_format) for league_format in load_formats()],
        ignore_index=True,
    )
    sample = drafted_sample(pd.read_parquet(nflverse / "draft_picks.parquet"), pd.read_parquet(nflverse / "players.parquet"))
    labels = build_labels(sample, tiered, as_of)
    derived_dir().mkdir(parents=True, exist_ok=True)
    tiered.to_parquet(derived_dir() / "season_tiers.parquet", index=False)
    labels.to_parquet(derived_dir() / "labels.parquet", index=False)
    print(sample.identity.value_counts().to_string())
    print(f"labels: {len(labels)} rows, censored classes: {sorted(labels[labels.censored].draft_class.unique())}")


def run_baseline(as_of):
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    pick_ranges = baseline.pick_range_table(labels)
    summaries, predictions = [], []
    for label in ("starter_hit", "elite_hit"):
        predicted = baseline.walk_forward(labels, label).assign(label=label)
        predictions.append(predicted)
        summaries.append(baseline.evaluation_summary(predicted, label))
    predictions = pd.concat(predictions, ignore_index=True)
    summary = pd.concat(summaries, ignore_index=True)

    gate_rows = predictions[
        predictions.label.eq("starter_hit") & predictions.format_id.eq(GATE_FORMAT)
        & predictions.position.isin(GATE_POSITIONS) & ~predictions.censored
    ]
    capital_share = baseline.class_bootstrap(gate_rows, "starter_hit", "p_capital", "p_base_rate")

    pick_ranges.to_csv(OUTPUT_DIR / "pick_range_hit_rates.csv", index=False)
    summary.to_csv(OUTPUT_DIR / "baseline_summary.csv", index=False)
    predictions.to_csv(OUTPUT_DIR / "baseline_predictions.csv", index=False)
    report = [
        f"# Draft-capital baseline (as of {as_of.isoformat()})",
        "",
        "## Hit rates by pick range (mature classes)",
        "",
        markdown_table(pick_ranges.round(3)),
        "",
        "## Walk-forward evaluation",
        "",
        markdown_table(summary.round(4)),
        "",
        f"Draft capital beats the base rate on the gate comparison ({GATE_FORMAT}, RB+WR, "
        f"starter_hit) in {capital_share:.1%} of class resamples.",
    ]
    (OUTPUT_DIR / "baseline_report.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


def run_college(as_of):
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    college_sources.download(int(labels.draft_class.max()))
    college_sources.download_espn_box()
    inputs = college.build_inputs(labels)
    inputs.to_parquet(derived_dir() / "inputs.parquet", index=False)
    print(inputs.college_link.value_counts().to_string())


GATE_RECORD = "phase1_gate.json"


def run_gate(as_of):
    """Score the PG-009 gate once; a second run refuses to overwrite the record."""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    record_path = OUTPUT_DIR / GATE_RECORD
    if record_path.exists():
        raise SystemExit(f"The gate was already scored: {record_path}")
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    allowed = ["draft_class", "overall_pick", "age", "college_athlete_id", *sorted(model.PRODUCTION_COLUMNS)]
    frame = labels[["draft_class", "overall_pick", "position", "player_name", "format_id", "censored", "starter_hit"]].merge(
        inputs[allowed], on=["draft_class", "overall_pick"], how="left", validate="m:1",
    )
    predicted = model.walk_forward(frame, "starter_hit", GATE_FORMAT, list(GATE_POSITIONS))
    tested = predicted[~predicted.censored & predicted.draft_class.ge(2014)]
    win_share = baseline.class_bootstrap(tested, "starter_hit", "p_model", "p_capital_only")
    differences = _bootstrap_differences(tested)
    record = {
        "as_of": as_of.isoformat(),
        "test_classes": f"{tested.draft_class.min()}-{tested.draft_class.max()}",
        "players": int(len(tested)),
        "brier_model": baseline.brier(tested.p_model, tested.starter_hit),
        "brier_capital_only": baseline.brier(tested.p_capital_only, tested.starter_hit),
        "model_wins_share": win_share,
        "brier_difference_80pct_interval": [float(np.quantile(differences, 0.1)), float(np.quantile(differences, 0.9))],
        "passed": bool(win_share >= 0.9),
        "by_position": {
            position: {
                "brier_model": baseline.brier(rows.p_model, rows.starter_hit),
                "brier_capital_only": baseline.brier(rows.p_capital_only, rows.starter_hit),
            }
            for position, rows in tested.groupby("position")
        },
    }
    predicted.to_csv(OUTPUT_DIR / "phase1_gate_predictions.csv", index=False)
    record_path.write_text(json.dumps(record, indent=2))
    print(json.dumps(record, indent=2))


PREDRAFT_MODELS = ("p_predraft", "p_projected_pick_only", "p_college_only", "p_actual_pick_only")


def run_predraft(as_of):
    """PG-011 evaluation: reported for every position and format, not a gate."""
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    allowed = ["draft_class", "overall_pick", "age", "college_athlete_id", "espn_pre_draft_ranking", *sorted(model.PRODUCTION_COLUMNS)]
    frame = labels[["draft_class", "overall_pick", "position", "player_name", "format_id", "censored", "starter_hit"]].merge(
        inputs[allowed], on=["draft_class", "overall_pick"], how="left", validate="m:1",
    )
    predictions, rows = [], []
    for format_id in sorted(frame.format_id.unique()):
        predicted = model.predraft_walk_forward(frame, "starter_hit", format_id, ["QB", "RB", "WR", "TE"])
        tested = predicted[~predicted.censored & predicted.draft_class.ge(2014)]
        predictions.append(predicted)
        for position, group in tested.groupby("position"):
            rows.append({"format_id": format_id, "position": position, "players": len(group),
                         **{name: baseline.brier(group[name], group.starter_hit) for name in PREDRAFT_MODELS}})
    summary = pd.DataFrame(rows)
    predictions = pd.concat(predictions, ignore_index=True)
    primary = predictions[predictions.format_id.eq(GATE_FORMAT) & predictions.position.isin(GATE_POSITIONS)
                          & ~predictions.censored & predictions.draft_class.ge(2014)]
    win_share = baseline.class_bootstrap(primary, "starter_hit", "p_predraft", "p_projected_pick_only")
    differences = _bootstrap_differences(primary, "p_predraft", "p_projected_pick_only")
    predictions.to_csv(OUTPUT_DIR / "predraft_predictions.csv", index=False)
    summary.to_csv(OUTPUT_DIR / "predraft_summary.csv", index=False)
    report = [
        f"# Pre-draft model evaluation (as of {as_of.isoformat()}, PG-011)",
        "",
        "Brier score by position and format, walk-forward test classes 2014-2022 (lower is better).",
        "",
        markdown_table(summary.round(4)),
        "",
        f"Primary comparison ({GATE_FORMAT}, RB+WR): the pre-draft model beats the projected-pick model in "
        f"{win_share:.1%} of class resamples; 80% interval of the Brier difference (pre-draft minus "
        f"projected pick): {np.quantile(differences, 0.1):+.4f} to {np.quantile(differences, 0.9):+.4f}.",
    ]
    (OUTPUT_DIR / "predraft_report.md").write_text("\n".join(report) + "\n")
    print("\n".join(report))


def _bootstrap_differences(tested, model_column="p_model", baseline_column="p_capital_only"):
    rng = np.random.default_rng(baseline.GATE_SEED)
    classes = np.array(sorted(tested.draft_class.unique()))
    by_class = {c: tested[tested.draft_class.eq(c)] for c in classes}
    differences = []
    for _ in range(baseline.GATE_RESAMPLES):
        sample = pd.concat([by_class[c] for c in rng.choice(classes, size=len(classes), replace=True)])
        differences.append(baseline.brier(sample[model_column], sample.starter_hit)
                           - baseline.brier(sample[baseline_column], sample.starter_hit))
    return np.array(differences)


def markdown_table(frame):
    lines = ["| " + " | ".join(map(str, frame.columns)) + " |", "|" + "---|" * len(frame.columns)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
