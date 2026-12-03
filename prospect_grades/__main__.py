import argparse
import json
import subprocess
from datetime import date
from pathlib import Path

import pandas as pd

from ffsim.paths import PROJECT_ROOT

import numpy as np

from prospect_grades import (baseline, board, board_view, college, college_sources, compare_view, experiment, history,
                             history_view, market, model, pick_range, private_site, sources, value_model)
from prospect_grades.formats import load_formats
from prospect_grades.labels import build_labels, drafted_sample
from prospect_grades.paths import OUTPUT_DIR, derived_dir, raw_dir
from prospect_grades.season_scoring import score_seasons, skill_season_rows
from prospect_grades.tiers import assign_season_tiers


SITE_DIR = Path.home() / ".local" / "share" / "prospect_grades" / "site"
GATE_FORMAT = "duck_10t_1qb"
GATE_POSITIONS = ("RB", "WR")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m prospect_grades")
    parser.add_argument("command", choices=("snapshot", "labels", "baseline", "market-snapshot", "college", "gate", "predraft", "board",
                                            "history", "experiment", "site", "serve-site"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--supplement", type=Path, help="board: CSV with extra prospect fields or ranked prospects")
    parser.add_argument("--freeze", action="store_true", help="board: also write a frozen copy that is never overwritten")
    parser.add_argument("--candidate", type=Path, default=experiment.BASELINE_CANDIDATE,
                        help="experiment: candidate file (default: PG-016 unchanged)")
    parser.add_argument("--stage", choices=experiment.STAGES, default="practice",
                        help="experiment: practice set (2005-2013) or the logged check set (2014-2022)")
    parser.add_argument("--site-dir", type=Path, default=SITE_DIR, help="site, serve-site: folder of the private pages")
    args = parser.parse_args(argv)
    if args.command == "site":
        run_site(args.as_of, args.site_dir)
        return
    if args.command == "serve-site":
        run_serve_site(args.as_of, args.site_dir)
        return
    if args.command == "board":
        run_board(args.as_of, args.supplement, args.freeze)
        return
    if args.command == "experiment":
        run_experiment(args.as_of, args.candidate, args.stage)
        return
    {
        "snapshot": run_snapshot,
        "labels": run_labels,
        "baseline": run_baseline,
        "market-snapshot": run_market_snapshot,
        "college": run_college,
        "gate": run_gate,
        "predraft": run_predraft,
        "history": run_history,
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


def run_board(as_of, supplement_path=None, freeze=False):
    """Build the pre-draft board from saved files (PG-012, PG-013); optionally freeze it."""
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    draft_year = market.next_draft_year(as_of)
    snapshot_path, snapshot_date = board.latest_espn_snapshot(as_of, draft_year)
    prospects = board.espn_prospects(snapshot_path, snapshot_date)
    sources_record = {"prospects": {"file": str(snapshot_path), "sha256": board.file_digest(snapshot_path),
                                    "snapshot_date": snapshot_date.isoformat(), "source": "ESPN draft rankings"}}
    if supplement_path:
        prospects = board.apply_supplement(prospects, pd.read_csv(supplement_path, dtype={"college_athlete_id": str}))
        sources_record["supplement"] = {"file": str(supplement_path), "sha256": board.file_digest(supplement_path)}
    box_files = {}
    for season in (draft_year - 2, draft_year - 1):
        box_files[season] = (college_sources.espn_box_file(season) if season <= college_sources.LAST_COLLEGE_SEASON
                             else board.current_box_file(season, as_of))
    sources_record["college_box_scores"] = {str(s): {"file": str(p), "sha256": board.file_digest(p)} for s, p in box_files.items()}
    for name in ("labels.parquet", "inputs.parquet"):
        sources_record[name] = {"sha256": board.file_digest(derived_dir() / name)}
    prospects = board.prospect_production(prospects, box_files, draft_year)

    past = load_current_history()
    sources_record[history.HISTORY_FILE] = {"sha256": board.file_digest(derived_dir() / history.HISTORY_FILE)}
    frame = history.value_frame(labels, inputs, as_of)
    grade_model = value_model.ValueModel().fit(frame[~frame.censored])
    pick_model = pick_range.PickRangeModel().fit(pick_range.calibration_pairs(inputs))
    document = board.build_board(as_of, draft_year, prospects, inputs, past, grade_model, pick_model, sources_record)
    html = board_view.render(document)
    target = OUTPUT_DIR / "board"
    target.mkdir(parents=True, exist_ok=True)
    (target / f"board_{as_of.isoformat()}.json").write_text(json.dumps(document, indent=2))
    (target / f"board_{as_of.isoformat()}.html").write_text(html.replace("__FROZEN_LABEL__", "Working copy, not frozen"))
    print(f"board: {len(document['prospects'])} prospects -> {target / f'board_{as_of.isoformat()}.html'}")
    if freeze:
        frozen_dir, digest = board.freeze(document, html, as_of)
        print(f"frozen: {frozen_dir} (board.json sha256 {digest})")


def run_site(as_of, site_dir):
    """Private pages: the board, the class comparison, and past classes, for a private server such as Tailscale."""
    board_dir = OUTPUT_DIR / "board"
    document_path = board_dir / f"board_{as_of.isoformat()}.json"
    past_page = OUTPUT_DIR / "history" / "past_classes.html"
    if not document_path.exists() or not past_page.exists():
        raise SystemExit(f"Run `board --as-of {as_of.isoformat()}` and `history` first.")
    document = json.loads(document_path.read_text())
    load_current_history()
    common = derived_dir() / history.COMMON_SCALE_FILE
    if not common.exists():
        raise SystemExit("Run `history` again: the common-scale grades are missing.")
    compare_page = compare_view.render(document, pd.read_parquet(common))
    (board_dir / f"compare_{as_of.isoformat()}.html").write_text(compare_page)
    pages = {
        "board.html": (board_dir / f"board_{as_of.isoformat()}.html").read_text(),
        "compare.html": compare_page,
        "past.html": past_page.read_text(),
        "index.html": compare_page,
    }
    site_dir.mkdir(parents=True, exist_ok=True)
    for name, html in pages.items():
        staging = site_dir / f".{name}.tmp"
        staging.write_text(html)
        staging.replace(site_dir / name)
    print(f"site: {len(pages)} pages -> {site_dir}")


def run_serve_site(as_of, site_dir):
    """Rebuild the board and the private pages, and serve them on the tailnet only (PG-002)."""
    if not (derived_dir() / "labels.parquet").exists():
        raise SystemExit(f"No prospect data in {derived_dir().parent}. Run `snapshot` and `labels`, "
                         "or set PROSPECT_GRADES_DATA_DIR.")
    try:
        load_current_history()
        current = (OUTPUT_DIR / "history" / "past_classes.html").exists() and (derived_dir() / history.COMMON_SCALE_FILE).exists()
    except (SystemExit, FileNotFoundError):
        current = False
    if not current:
        run_history(as_of)
    run_board(as_of)
    run_site(as_of, site_dir)
    print(f"private pages on the tailnet only: {private_site.serve(site_dir)}")


def _input_digests():
    return {name: board.file_digest(derived_dir() / name) for name in ("labels.parquet", "inputs.parquet")}


def run_history(as_of):
    """As-issued league-free grades for past classes, the tier table, and the past-classes page (PG-015)."""
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    frame = history.value_frame(labels, inputs, as_of)
    graded = value_model.walk_forward(frame)
    graded.to_parquet(derived_dir() / history.HISTORY_FILE, index=False)
    history.common_scale_grades(frame).to_parquet(derived_dir() / history.COMMON_SCALE_FILE, index=False)
    (derived_dir() / f"{history.HISTORY_FILE}.json").write_text(json.dumps(_input_digests(), indent=2))
    target = OUTPUT_DIR / "history"
    target.mkdir(parents=True, exist_ok=True)
    table = history.tier_table(graded)
    evaluation = history.exploratory_evaluation(graded)
    table.to_csv(target / "tier_outcomes.csv", index=False)
    (target / "exploratory_evaluation.json").write_text(json.dumps(evaluation, indent=2))
    (target / "past_classes.html").write_text(history_view.render(graded, table, as_of))
    print(markdown_table(table))
    print(json.dumps(evaluation, indent=2))
    print(f"past classes: {len(graded)} players -> {target / 'past_classes.html'}")


def run_experiment(as_of, candidate_path, stage):
    """Score one candidate against PG-016 and append the result to the experiment log (PG-018)."""
    labels = pd.read_parquet(derived_dir() / "labels.parquet")
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    columns = [column for column in inputs.columns if column not in ("draft_class", "overall_pick", "position", "player_name")]
    frame = history.value_frame(labels, inputs, as_of, input_columns=columns)
    candidate = experiment.load_candidate(candidate_path)
    entry = experiment.run(frame, candidate, stage, _input_digests(), _code_version())
    metrics = entry["metrics"]
    rows = [
        ("Error (RMSE), all positions", metrics["rmse_baseline"], metrics["rmse_candidate"]),
        ("WR error (RMSE)", metrics["wr_rmse_baseline"], metrics["wr_rmse_candidate"]),
        ("WR rank correlation", metrics["wr_spearman_baseline"], metrics["wr_spearman_candidate"]),
        ("WR starter AUC", metrics["wr_starter_auc_baseline"], metrics["wr_starter_auc_candidate"]),
    ]
    print(f"{candidate.name}, {stage} set {entry['classes']}, {metrics['players']} players (try {entry['try_number']}"
          + (f", check {entry['check_number']}" if entry["check_number"] else "") + ")")
    print(markdown_table(pd.DataFrame(rows, columns=["Measure", "PG-016", candidate.name])))
    print(f"ESPN rank alone: RMSE {metrics['rmse_scout']}")
    if not candidate.overrides and candidate.add_features is None:
        print("This candidate is PG-016 unchanged: these are the reference numbers.")
        return
    print(f"Candidate wins {metrics['candidate_wins_share']:.1%} of class resamples and {metrics['classes_won']} of "
          f"{metrics['classes']} classes. {'Passed' if entry['passed'] else 'Not passed'}"
          f" (rule: wins in {entry['win_share_needed']:.1%} of resamples or more).")
    if stage == "check":
        print(f"Checks used: {entry['check_number']} of {experiment.CHECK_BUDGET}.")


def _code_version():
    """Commit of the code, marked "-modified" when files other than the experiment log are changed."""
    def git(*command):
        return subprocess.run(["git", *command], cwd=PROJECT_ROOT, capture_output=True, text=True).stdout.strip()
    log = experiment.LOG_FILE.relative_to(PROJECT_ROOT)
    changed = git("status", "--porcelain", "--", ".", f":(exclude){log}")
    return git("rev-parse", "--short", "HEAD") + ("-modified" if changed else "")


def load_current_history():
    """As-issued grades, refused if labels or inputs changed since they were computed."""
    past = history.load_history()
    record = derived_dir() / f"{history.HISTORY_FILE}.json"
    if not record.exists() or json.loads(record.read_text()) != _input_digests():
        raise SystemExit("labels or inputs changed since the past-class grades were made; run `history` again.")
    return past


def markdown_table(frame):
    lines = ["| " + " | ".join(map(str, frame.columns)) + " |", "|" + "---|" * len(frame.columns)]
    lines += ["| " + " | ".join(map(str, row)) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines)


if __name__ == "__main__":
    main()
