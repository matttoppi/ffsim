import argparse
from datetime import date

import pandas as pd

from ffsim.paths import PROJECT_ROOT

from prospect_grades import baseline, market, sources
from prospect_grades.formats import load_formats
from prospect_grades.labels import build_labels, drafted_sample
from prospect_grades.paths import OUTPUT_DIR, derived_dir, raw_dir
from prospect_grades.season_scoring import score_seasons, skill_season_rows
from prospect_grades.tiers import assign_season_tiers


GATE_FORMAT = "duck_10t_1qb"
GATE_POSITIONS = ("RB", "WR")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m prospect_grades")
    parser.add_argument("command", choices=("snapshot", "labels", "baseline", "market-snapshot"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    {
        "snapshot": run_snapshot,
        "labels": run_labels,
        "baseline": run_baseline,
        "market-snapshot": run_market_snapshot,
    }[args.command](args.as_of)


def run_snapshot(as_of):
    sources.snapshot(as_of)


def run_market_snapshot(as_of):
    failures = market.snapshot_market(as_of, market.read_env_file(PROJECT_ROOT / ".env", "FANTASYPROS_API_KEY"))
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


def markdown_table(frame):
    lines = ["| " + " | ".join(map(str, frame.columns)) + " |", "|" + "---|" * len(frame.columns)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
