# Prospect grades: decisions

Durable decisions only. Each entry states the rule, the reason, and what would
change it. PG-004 through PG-007 were fixed on 2026-12-01, before any outcome
label or hit rate was computed.

## PG-001 Package boundary

`prospect_grades/` is a package beside `ffsim`. It may import `ffsim.scoring`.
`ffsim` must not import `prospect_grades`. Grades are offline research and do
not enter the redraft draft engine or its completed-roster objective. A later
dynasty integration needs its own decision.

## PG-002 Data terms and storage

- Use is private. Pro Football Reference data reaches us through nflverse
  (`draft_picks`, `combine`). Sports Reference terms restrict machine-learning
  use of its data; the owner accepted private use on 2026-12-01. Any public
  release of grades needs a new decision and a licence-clean source for draft
  picks (CollegeFootballData has picks from 1967) and athletic testing.
- Raw source files are never committed. The data root is `data/prospect_grades/`
  (ignored) or `PROSPECT_GRADES_DATA_DIR`. A manifest in the data root records
  each file's URL, SHA-256, size, and download time.
- Play-by-play is reduced to per-season counts at download time; the raw files
  are not kept.

## PG-003 League scoring

- Each NFL regular season is re-scored with `ffsim.scoring.score_raw_stats`
  under each league's Sleeper settings in `prospect_grades/formats.json`.
- nflverse season fields map as in `ffsim/simulation/empirical.py`
  (`fumbles_total`, `fumbles_lost_total`, `special_teams_tds`, return yards,
  summed two-point conversions, `fumble_recovery_tds`).
- 40+ and 50+ yard touchdowns and pick-sixes come from play-by-play with the
  rules of `tools/extract_scoring_events.py`.
- `st_ff` and `st_fum_rec` (special-teams fumbles forced and recovered by an
  offensive player) have no source and score zero. Any other nonzero league
  key that the season data cannot supply stops the build.
- Rows with no player identifier (team totals) are dropped. `FB` counts as `RB`.

## PG-004 Season tiers

- Players are ranked by points per game in the regular season. A season
  qualifies with at least 8 games. A season that does not qualify, or has no
  statistics, has no tier and zero value.
- The pool is every qualifying NFL player-season at QB, RB, WR, and TE in that
  season, drafted or not.
- Starting slots are `teams` times each roster slot. Dedicated slots (QB, RB,
  WR, TE) fill first by points per game. Flex slots then fill from the best
  remaining eligible players, most restrictive slot type first, `SUPER_FLEX`
  last. `starters[p]` is the number of position-`p` players who start.
- Tiers, by points-per-game rank `r` at the position:
  - elite: `r <= ceil(teams * dedicated_slots[p] / 2)`;
  - starter: `r <= starters[p]`;
  - contributor: `r <= ceil(1.5 * starters[p])`;
  - otherwise none.
- Replacement points per game is the value of rank `starters[p]`. Season value
  is `max(0, points_per_game - replacement)`.

## PG-005 Player outcome label

- Years 1-4 are the NFL seasons from the draft year to the draft year + 3.
- Label tier: the tier of the second-best season in years 1-4, that is, at least
  two seasons at that tier or better. Binary labels: `starter_hit`,
  `elite_hit`. The value label is the mean of the two highest season values.
- A class is mature when its fourth season is complete. A season `s` is
  complete when the as-of date is on or after 15 February of `s + 1`. A season
  that is not complete is `pending` and does not count. Classes that are not
  mature keep their partial outcome, are marked `censored`, and are not used to
  train or test.

## PG-006 Sample and identity

- The sample starts from nflverse draft picks: classes 2005 and later, drafted
  as QB, RB, WR, or TE (FB excluded).
- The NFL identifier is the pick's `gsis_id`, else the `players` table matched on
  `pfr_id`. A pick with no identifier and zero career games is a true zero
  outcome. A pick with career games but no joined statistics is an identity
  failure: it is listed in the report and must be resolved before a model
  claim.

## PG-007 Draft-capital baseline and the Phase 1 gate

- Baseline: for each position, format, and label, a logistic regression on the
  log of the overall pick.
- Walk-forward: class `v` is predicted by a model trained only on mature classes
  `2005 <= c <= v - 4` (outcomes known before the `v` draft). At least six
  training classes are required, so the first predicted class is 2014. The
  comparator is the training-class base rate.
- Phase 1 gate (predeclared; one primary comparison):
  - Label `starter_hit`, format `duck_10t_1qb`, positions RB and WR pooled
    (each position keeps its own model).
  - Test classes: every mature class from 2014 at evaluation time (2014-2022
    before 15 February 2027).
  - Metric: Brier score, paired by player, model minus draft-capital baseline.
  - Uncertainty: 2,000 bootstrap resamples of draft classes, seed 2027.
  - Pass: the model's Brier score is lower in at least 90% of resamples.
  - All other positions, formats, and labels are descriptive only. The three
    formats score the same careers and are not independent evidence.

### PG-007 amendment (2026-12-01, before any Phase 1 fit)

The Phase 0 baseline is a straight line in log(pick), and it is poorly
calibrated: on the Duck test classes it predicts 0.29 for round-2 RBs that
hit at 0.64, and 0.22 for round-2 WRs that hit at 0.42. Part of the gap is
the curve shape, and part is era variation: round-2 RBs hit at 0.21 in the
2010-2013 classes (training) and 0.75 in 2014-2017 (test), with no steady
trend across eras and small cells. A Phase 1 model could pass the gate only by
fitting the pick curve better, with no college information. So the gate's
comparator is now the Phase 1 model restricted to
its draft-capital terms (the same functional form and fitting procedure,
without the college, age, and athletic inputs). The log-pick baseline stays as
a descriptive reference. This change only raises the bar.

## PG-008 Market snapshots

- Old market rankings cannot be downloaded later, so a daily job saves the
  current market under the run date: FantasyPros dynasty and rookie rankings
  (1QB `ALL` and superflex `OP`) for this rankings season and the next (a list
  is saved once FantasyPros publishes it), and FantasyCalc dynasty values
  (10-team 1QB and 12-team superflex). The rankings season starts in March.
- Files are gzip JSON in `PROSPECT_GRADES_MARKET_DIR`, default
  `~/.local/share/prospect_grades/market/<date>/`, with a manifest written
  after each file. They live outside the repository and its worktrees. The
  FantasyPros API key is never written to a file.
- Each file is saved on its own. A failed source is logged and retried at the
  next run; the job then exits non-zero. An empty list counts as not published.
- `prospect_grades/market.py` uses the standard library only. The Mac launch
  agent `com.matt.prospect-grades.market-snapshot` (09:15 daily, and at load)
  runs an installed copy, `~/.local/share/prospect_grades/bin/market_snapshot.py`,
  with `/usr/bin/python3`, so work in a worktree cannot break the job. Copy
  the module there again after a change.
- Use: the market baseline (rookie ADP proxy) for Phase 2 and 3 tests, and the
  "model minus market" view. Private use only (PG-002).

## PG-009 Phase 1 model specification (frozen 2026-12-01, before any fit)

Everything below is fixed before the first model fit. The gate (PG-007 and its
amendment) is scored once. A change after that score is a new specification
and needs a new, later test class.

### College source and identity

- Production comes from one source for every class: ESPN college player box
  scores (sportsdataverse release `espn_cfb_player_box`, CC BY 4.0), seasons
  2004-2025, summed to athlete-season totals. Team totals come from the same
  files (sum over the team's players per season). CollegeFootballData season
  statistics agree with these on 98% of receiving seasons (2012-2019) but cover
  almost nothing before 2008, so they are not used for features.
- A pick links to an ESPN college athlete by, in order: (1) the
  CollegeFootballData draft record's `collegeAthleteId`, if that identifier has
  a box-score season in the four seasons before the draft; (2) a unique
  normalized-name match among athletes of the record's `collegeId` team in the
  four seasons before the draft. No match, or more than one, is "no college
  statistics". Only the draft class, pick, name, and college are used.
- Seasons used: the two seasons before the draft year (`d-1`, `d-2`), on any
  team. Class 2005 has only 2004.

### Inputs (allow-list)

Only these inputs enter the model. Nothing else from the label table does.

- Draft capital: `log(overall_pick)` expanded with a cubic spline
  (`SplineTransformer`, 4 knots at training-class quantiles).
- Age: nflverse draft age (years), median-imputed with an indicator.
- Size: weight and height from the CollegeFootballData draft record.
- Athletic: 40-yard time from nflverse combine, joined on draft class and
  pick; missing gets the training median and an indicator.
- Production, best of the used seasons, by position:
  - WR and TE: share of team receiving yards; share of team receiving
    touchdowns; receiving yards per team pass attempt.
  - RB: scrimmage yards per team play (team rushes plus team passes); share of
    team receiving yards.
  - QB: yards per pass attempt (seasons with 100 or more attempts); rushing
    yards per game.
  - No college statistics: training median and an indicator.
- Shares are clipped at the training 1st and 99th percentiles. All inputs are
  standardized with training-class statistics.
- Excluded from the gate model: recruiting ratings (no coverage before the
  2009 class, so the definition would change at the train/test boundary) and
  ESPN `preDraftRanking`/`preDraftGrade` (kept for the pre-draft pick range).

### Model and comparator

- Per position and format: L2 logistic regression. `C` is chosen from
  {0.03, 0.1, 0.3, 1, 3} by leave-one-class-out Brier score on the training
  classes only.
- The comparator is the same procedure with the draft-capital spline only.
- Walk-forward, training classes, test classes, gate, bootstrap, and seed are
  those of PG-007.

### Result rule

- Pass: the full model becomes the headline grade, with sub-grades from its
  fitted blocks (capital, age, size, athletic, production).
- Fail: the headline grade is the capital-only model. College blocks are shown
  only as descriptive percentiles against past prospects, without a claim of
  predictive value.

### PG-009 amendment (2026-12-01, before any real fit)

This amendment rests on synthetic outcomes and on the coverage-by-outcome
table only. No college model has been fit to real outcomes.

- **Nesting.** The first estimator shared one L2 penalty between the pick
  spline and the college inputs. On synthetic data with no college effect it
  lost to its own comparator (bootstrap win share 0-8%), because a strong
  penalty flattened the pick curve. The full model now nests the comparator:
  the comparator's fitted logit is an unpenalized offset, the intercept is
  free, and only the college inputs carry the L2 penalty (`C` from
  {0.01, 0.03, 0.1, 0.3, 1, 3}, leave-one-class-out on training classes).
  The comparator's own `C` is chosen as before.
- **Fewer inputs.** Penalized inputs are age, two production inputs per
  position (WR/TE: share of team receiving yards, receiving yards per team
  pass attempt; RB: scrimmage yards per team play, share of team receiving
  yards; QB: yards per pass attempt, rushing yards per game), and one
  "no college statistics" indicator.
- **Moved out of the gate model:** size (weight, height) and the 40-yard time.
  40-yard coverage falls from 89% (2005-2008 classes) to 75% (2017-2020) and
  52% (2021-2026), so its missing indicator changes meaning between training
  and test classes. Size and athletic results stay descriptive.
- **Power** (`tools/prospect_gate_power_check.py`, 20 seeds, synthetic truth
  `-log(pick) + effect * z + 2.5` with `z` the within-position standardized
  share of team receiving yards, RB and WR, test classes 2014-2022):

  | Effect per SD | Pass rate | Median win share | Mean Brier difference |
  |---|---|---|---|
  | 0.0 | 0.10 | 0.39 | +0.00017 |
  | 0.2 | 0.20 | 0.54 | -0.00008 |
  | 0.4 | 0.25 | 0.78 | -0.00077 |
  | 0.6 | 0.55 | 0.95 | -0.00262 |

  The false-pass rate at no effect is 10%, as the 90% bar intends. Power is
  low below an effect of 0.6 per standard deviation, so a fail means "not
  shown with nine test classes", not "no college value". The label, the
  metric, the 90% bar, and the test classes do not change. The gate report
  includes the paired Brier difference with its 80% class-bootstrap interval.

## PG-010 Phase 1 result: what the gate shows, and what it does not

- The Phase 1 gate failed on 2026-12-01 (record in the ledger and in
  `output/prospect_grades/phase1_gate.json`). The gate asked one question:
  once the ACTUAL NFL pick is known, do college production and age improve
  the forecast? With nine test classes, the answer is "not shown".
- The gate does not show that college production is unrelated to NFL
  outcomes. On its own it is related (mature classes, starter label, Duck
  format; AUC 0.65 WR, 0.67 RB, 0.73 TE, 0.69 QB, against 0.81-0.87 for the
  pick alone). It also correlates with the pick (Spearman 0.25 WR to 0.44
  RB), which means NFL teams already price much of it into the pick.
- Post-draft grade (actual pick known): the draft-capital model, under the
  PG-009 result rule. College results are shown beside it as percentiles.
- Pre-draft grade (pick not known): a separate model with the projected pick
  and college production (PG-011). The PG-009 gate does not apply to it.
- The PG-009 gate may be run again only with a new specification and a test
  class that was not mature on 2026-12-01 (the 2023 class matures on
  15 February 2027). The gate code refuses to overwrite the record.

## PG-011 Pre-draft model (frozen 2026-12-01, before any fit)

The owner decided on 2026-12-01 that the pre-draft grade uses the projected
pick and college production. This entry fixes how, before any fit.

### Projected pick

- Past classes: ESPN's overall pre-draft rank (`preDraftRanking` in the
  CollegeFootballData draft records). Evidence that it is set before the
  draft: Spearman 0.84 with the actual pick and a median gap of 24 picks; a
  rank updated after the draft would sit much closer. This is not proven.
- Some years rank only about the top 100-150 players (2006, 2008, 2010), so
  the input is `min(rank, 100)` with one indicator for "not in the top 100 or
  not ranked". This has the same meaning in every class.
- 2027: the projected rank comes from a dated mock-draft or big-board
  consensus, mapped to the same scale (Phase 2).

### Models

- Projected-pick comparator: L2 logistic regression on a cubic spline of
  `log(min(rank, 100))` (4 knots at training quantiles of the players inside
  the top 100; added after the first run stopped on duplicate knots, before
  any result) plus the indicator.
  `C` from {0.03, 0.1, 0.3, 1, 3} by leave-one-class-out Brier on the
  training classes.
- Pre-draft model: the PG-009 nested form with the projected-pick comparator
  as the unpenalized offset, plus the penalized college inputs of the PG-009
  amendment (age, two production inputs per position, one no-statistics
  indicator).
- The pre-draft model gives the starter and elite chances directly for a
  projected rank; it already includes the historical spread between projected
  and actual picks, so no Monte Carlo over slots is needed for the headline
  grade. The "grade if picked at X" view still uses the post-draft model.

### Evaluation (reported, not a gate)

- Walk-forward as PG-007 (classes `<= v-4`, at least six, test classes
  2014-2022), per position and format, label `starter_hit`.
- Report Brier scores for: the pre-draft model; the projected-pick comparator;
  college inputs alone (age and production on the base rate, same penalty
  rule); and the actual-pick model (a ceiling that is not available before the
  draft).
- Primary comparison: pre-draft model against the projected-pick comparator,
  Duck format, RB and WR, 2,000 class resamples, seed 2027: the share of
  resamples in which the pre-draft model is better and the 80% interval of the
  Brier difference.
- Product rule (owner decision): the pre-draft grade is the pre-draft model.
  The penalty chosen on training classes sets how much weight college
  production gets, so a weak signal shrinks toward the comparator. The report
  states the measured gain or loss; the grade makes no claim beyond it.
