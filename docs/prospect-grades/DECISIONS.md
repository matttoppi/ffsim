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
- Raw source files are never committed. The data root is
  `~/.local/share/prospect_grades/data/` (outside the repository, since
  2026-12-03; before that `data/prospect_grades/` in each checkout) or
  `PROSPECT_GRADES_DATA_DIR`. A manifest in the data root records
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

## PG-012 Board rankings and the projected pick range (2026-12-01)

### Source

- The 2027 prospect list and the board rank come from ESPN's draft API
  (`sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/<year>/draft/athletes`):
  the `overall` rank (OVR RK), position rank, height, weight, college, and
  the ESPN college athlete identifier. It is public but undocumented, with no
  published terms for the API; ESPN's terms of use apply. Private use only
  (PG-002); the files are not committed.
- The daily market job (PG-008) saves the QB, RB, WR, and TE prospects for the
  next draft as `espn_draft_prospects_<year>.json.gz`, one file per day. These
  files are the dated snapshots; past days cannot be downloaded later. On
  2026-12-01 ESPN ranked 50 players for 2027, 21 of them at QB, RB, WR, or TE.
- The board reads rankings only from saved files; it never fetches a ranking.
  The one download during a build is the current college season's box-score
  file (PG-013), and only for a build dated today; a failed download or a
  build for a past date uses the newest box-score file saved on or before
  that date.
- A supplement CSV (`--supplement`) adds fields that ESPN does not give
  (birth date, 40-yard time) and adds ranked prospects from another dated big
  board. A supplement rank is used on the ESPN scale without conversion; the
  board shows its source and date.

### Same quantity as the training rank

- ESPN's `overall` rank is the CollegeFootballData `preDraftRanking`: for
  every 2025 and 2026 pick with a rank (245 and 246 players), the two are
  equal when joined on the ESPN draft-athlete identifier (CollegeFootballData
  `nflAthleteId`). So the PG-011 input `espn_pre_draft_ranking` and the 2027
  board rank are the same quantity; the mapping is the identity.
- Set before the draft: an archived ESPN draft tracker page from the evening
  of the 2025 draft shows the same overall ranks as CollegeFootballData for
  the six players it lists (ranks 1-8), and large rank-to-pick gaps remain
  (2025: Shedeur Sanders rank 35, pick 144; 2022: Malik Willis rank 21, pick
  86; 2024: Michael Penix Jr. rank 43, pick 8). Consistent for 2025; other
  classes are not verified against an archive. An ESPN "best available" page
  on 1 April 2025 showed a different order (Sanders 14th); it is not certain
  that this page used the same ranking, so the stored value is taken as the
  last pre-draft rank, not proven to be.

### Projected pick range

- Model: log(pick) is normal with mean `a + a_position + b log(rank)` and
  standard deviation `exp(c + d log(rank))`, truncated at the class's last
  pick, fit by maximum likelihood on drafted QB/RB/WR/TE with an ESPN rank of
  300 or better in classes 2014-2026 (rank coverage is 85% or more from 2014).
  Undrafted players have no record, so the truncation carries them; selecting
  on the rank (the regressor) does not bias the model.
- The board draws 4,000 slots per prospect from one shared set of standard
  normal draws (seed 2027). A draw beyond pick 262 is "undrafted".
- Checks (`tools/prospect_pick_range_check.py`): leave-one-class-out, 82% of
  picks fall inside the 80% drafted-only interval (75-91% by class). Drafted
  share by rank band against ESPN's full 2025 and 2026 lists (QB/RB/WR/TE):
  ranks 1-100 all drafted (model 0.99); 101-150 0.85 and 0.76 (model 0.90 and
  0.87); 151-200 0.93 and 0.84 (model 0.71 and 0.69); 201-250 0.58 and 0.53
  (model 0.48 and 0.50). The model is a little low for ranks 151-300.
- Known limit: the fit uses final pre-draft ranks. A rank from December moves
  more before the draft, so early ranges (and PG-011 grades) are narrower than
  the real uncertainty. The board says so.

## PG-013 The board: grade contract, sub-grades, similar prospects, freeze (2026-12-01)

- Grade contract: an engine takes one prospect's pre-draft inputs (position,
  board rank with source and date, age at the draft, production inputs,
  college identifier, height, weight, 40-yard time) and a projected-pick
  distribution, and returns starter and elite chances per league format.
  - Headline grade: the PG-011 pre-draft model, fit on all mature classes. It
    reads the rank, not the slot draws.
  - Draft-capital columns: the post-draft model (PG-010), averaged over the
    projected slot draws and at picks 10, 32, 64, and 100. An undrafted draw
    is graded as the last pick, which overstates it slightly.
- QB and TE elite chances are nearly flat across ranks: all mature classes
  hold only 6-11 elite QBs and TEs per format, and the penalty chosen by
  leave-one-class-out keeps the model near the base rate. The board says so
  and stores the chosen penalties (`headline_penalties`).
- Each board row carries the ESPN draft-athlete identifier and the ESPN
  college athlete identifier, so the post-draft update can join a frozen
  board to the CollegeFootballData draft record (`nflAthleteId`) exactly.
- Age follows the nflverse rule: whole years on 1 September of the draft year
  (matches `draft_picks.age` for 96.5% of 2015-2026 picks with a birth date).
  ESPN gives no birth date; without a supplement the age is missing and the
  model uses the training median.
- Production for 2027 prospects: the PG-009 inputs, best of the 2025 and 2026
  college seasons, linked by the ESPN college athlete identifier (it equals
  the box-score `athlete_id`). The 2026 box-score file is saved once per run
  date with its hash, because it changes until the season ends. A prospect
  with no box-score season has no college statistics, and the view says so.
  A prospect added by a supplement must give its ESPN college athlete
  identifier.
- Sub-grades are percentiles against all past drafted prospects at the
  position (ties count half): big-board rank, production, age, size, and the
  40-yard time. They describe the player. Rank, age, and production are
  PG-011 inputs; size and athletic results are not model inputs.
- Similar past prospects: the five nearest mature past prospects at the
  position with an ESPN rank, on log rank (weight 2), age, height, weight, and
  the two production inputs, standardized on the pool. Outcomes are attached
  after the match and never enter it. The actual pick is not a match input.
- Freeze: `python -m prospect_grades board --freeze` writes `board.json`,
  `board.html`, and `freeze.json` (SHA-256 of the board and the hash of every
  input file) to `PROSPECT_GRADES_BOARD_DIR`, default
  `~/.local/share/prospect_grades/boards/<draft year>/<date>/`, outside the
  repository and its worktrees. The files are read-only, a second freeze for
  the same date stops, and a board whose headline engine is marked as a
  placeholder cannot be frozen. Record each real freeze and its hash in the
  ledger.

## PG-014 Grade out of 4, tiers, and as-issued past grades (2026-12-01)

The owner asked on 2026-12-01 for a grade like Broadly's (a number out of
about 4 with named tiers) on top of the percentages, and for past classes to
compare with.

- As-issued past grades: every drafted QB/RB/WR/TE in classes 2014-2026 gets
  the PG-011 starter and elite chance from a model fit only on classes whose
  outcome was known before that draft (PG-007 walk-forward), in every league
  format. `python -m prospect_grades history` makes them
  (`derived/as_issued_grades.parquet`, with the hashes of the labels and
  inputs it used; the board refuses a stale file).
- Score: `p_starter + p_elite`, so an elite player counts twice.
- Grade: 4 times the share of past as-issued scores in the same league
  (classes 2014-2026) that are lower, ties counted half, to one decimal. 4.0
  is above every past drafted prospect. All positions share one scale per
  league, so a QB in a 1QB league grades lower than the same QB in Superflex;
  that is the league's value, not an error.
- Tiers, by that share: Generational 0.99 or more (about 1 a class),
  Elite 0.92, Upside 0.80, Draftable 0.55, Avoid 0.25, Undraftable below.
  About 80 QB/RB/WR/TE are drafted a class, so Upside and above is about the
  first round of a 10-team rookie draft, and Draftable about rounds 2-4. The
  names follow Broadly's; the bands are ours.
- Each tier shows, for classes with four complete seasons (2014-2022), the
  mean as-issued chance and the observed starter and elite rates. These are
  the numbers a tier stands for.
- The reference contains drafted players only. A 2027 prospect who goes
  undrafted can still grade above the bottom of the scale.
- The 2027 grade uses a model fit on 2005-2022, and the past grades use
  models fit on fewer classes. The scale compares them as issued, which is
  the comparison the owner asked for.
- Past grades are private like all grades (PG-002): the page and the file are
  output only and are not committed.

## PG-015 League-free prospect grade (frozen 2026-12-01, before any fit of this form)

The owner decided on 2026-12-01, after a council review (Claude Fable 5.2,
GPT-6.2 Astra, Gemini 4 Neon), that a prospect grade does not depend on
league settings and is not ESPN's rank alone. This entry replaces PG-011 as
the board's headline and PG-014's scale. League translation is a later,
separate step. The council's exploratory runs used classes 2014-2022 with
similar forms (paired-MSE win share against rank alone 96-99%); those
classes are therefore not a clean test of this specification.

### Target

- Scoring: nflverse regular-season `fantasy_points_ppr`; points per game; a
  season qualifies with 8 or more games. The pool for each season and
  position is every qualifying player-season with a player identifier at QB,
  RB (FB counts as RB), WR, and TE, drafted or not.
- Cutoff ranks (12 teams, standard lineup): QB and TE elite 6, starter 12,
  contributor 18; RB and WR elite 12, starter 24, contributor 36.
- Season value: `max(0, PPG - PPG[contributor]) / (PPG[elite] - PPG[contributor])`,
  capped at 2, where `PPG[k]` is the points per game of rank `k` at the
  position that season. A season that does not qualify is 0.
- Outcome `y`: the mean of the two highest season values in NFL years 1-4.
  Outcome tier: the tier of the second-best season (elite, starter,
  contributor, none). Maturity and censoring as PG-005.

### Inputs

- Scout prior: `r = min(ESPN preDraftRanking, 100)`, an "outside the top 100
  or unranked" flag, and the monotone basis `b1 = log(105 / (r + 5))`,
  `b2 = max(0, log(35 / (r + 5)))`.
- College profile (fantasy-specific inputs): QB rushing yards per game; RB
  scrimmage yards per team play and share of team receiving yards; WR and TE
  receiving yards per team pass attempt; age at every position; one "no
  college statistics" flag. Training medians fill gaps; inputs are clipped
  at the training 1st and 99th percentiles and standardized by position.
- Not model inputs (descriptive only): 40-yard time, recruiting rating,
  height, weight, QB yards per pass attempt.

### Model

1. Scout prior: least squares on `y` with position intercepts, a shared
   flag coefficient, and per-position slopes on `b1` and `b2` that are
   non-negative (the curve never rises as the rank gets worse) and are
   pulled toward the pooled slopes by a fixed penalty (weight 50).
2. College adjustment: ridge regression of the scout residual on the
   position's profile inputs. The penalty is chosen from {1, 3, 10, 30, 100,
   300} by leave-one-class-out squared error on the training classes.
3. Cap: the adjustment is clipped to plus or minus 0.25 times `A_pos`, the
   scout expectation at rank 1 for the position. This stops a rushing QB
   from jumping the scale on college statistics alone.
4. Expected value `E = max(0, scout + adjustment)`.
5. Tier chances: a cumulative logit over the tiers on `E`
   (`P(tier >= k) = sigmoid(a_k + b * E)`), fit on the training classes, so
   that the elite chance borrows strength from the other tiers.
6. Draft-capital view ("grade if picked at X"): the scout-prior form with the
   actual pick, `p = min(pick, 262)`, `b1 = log(267 / (p + 5))`,
   `b2 = max(0, log(37 / (p + 5)))`.
7. Training: mature classes only; walk-forward as PG-007 for past classes.

### Scale and tiers

- Grade (position-relative): `4 * (1 - exp(-2 * E / A_pos))`, two decimals;
  sort by the unrounded value. A rank-1 scout expectation grades about 3.46;
  4.00 is never reached. The scout grade (rank only) uses the same map.
- Tiers (provisional; set on classes already used): Generational 3.55 or
  more, Elite 3.00, Upside 2.35, Draftable 1.50, Avoid 0.80, Undraftable
  below. The board shows each tier's observed hit rates.

### Validation

- Exploratory (classes already used): walk-forward 2014-2022, paired
  squared error of the grade model against the scout prior alone, 2,000
  class resamples, seed 2027; Brier of the tier chances; Spearman by
  position. Reported, not a gate.
- Prospective test, once: after 15 February 2027, score class 2023 (the first
  class that matures after this entry). If the grade model's squared error
  on `y` is higher than the scout prior's, the headline becomes the scout
  prior until a new specification. Each later class is scored the same way
  and added to the record.
- Fixed list of the owner's examples, reported and never used for tuning:
  Kyle Pitts, Ja'Marr Chase, DeVonta Smith, Jaylen Waddle, Tutu Atwell,
  Justin Jefferson, Brock Bowers, Jayden Daniels.

### PG-015 amendment (2026-12-01, after the first walk-forward fit)

- Grade anchor. With `A_pos` at the rank-1 scout expectation, QBs filled the
  top tiers (24 of 151 QBs Elite or better against 21 of 427 WRs), because
  QBs often hold the overall rank 1 and TEs almost never do. The grade map
  now uses `G_pos`, the 99th percentile of the training scout expectation
  at the position: `grade = 4 * (1 - exp(-2 * E / G_pos))`. The quantile was
  chosen for about one Generational player a class (14 in classes
  2014-2026), not for named players. The adjustment cap still uses `A_pos`.
- The map is presentation only. The prospective test compares `E` with the
  scout prior on `y`, so this change does not touch it.
- Known effect: high-ranked TEs grade highest of all positions (Pitts 3.73,
  Ebron 3.72, Howard 3.67, Hockenson 3.66), and three of those four became
  contributors. Mature Generational players (7) became starters at 43%,
  against 47% for Elite (47). The scale says "best for the position", not
  "most likely to hit"; the starter and elite chances say the second.
- First walk-forward record (exploratory, classes 2014-2022, 711 players):
  RMSE 0.383 against 0.388 for the scout prior; the model wins in 99.4% of
  class resamples and 7 of 9 classes; Brier starter 0.0881 against 0.0891,
  elite 0.0464 against 0.0471; Spearman rises at every position (QB 0.45 to
  0.47, RB 0.54 to 0.55, WR 0.44 to 0.47, TE 0.40 to 0.44).
- PG-014 (percentile scale, league-specific score) and the PG-013 grade
  engines are retired. PG-011 stays the record of the league-specific
  pre-draft evaluation.

### PG-015 second amendment (2026-12-01): one grade anchor; changes tested and rejected

- One anchor for every position. With a per-position anchor, high-ranked TEs
  graded highest of all positions and hit less often; mature Generational
  players became starters at 43%, below Elite. The outcome `y` is already
  measured against each position's own elite line, so one anchor (the 99th
  percentile of the training scout expectation over all positions) gives a
  tier the same meaning at every position. Mature tier outcomes then rise
  in order: Generational 4 players, 100% starters; Elite 27, 56%; Upside 69,
  32%; Draftable 123, 22%; Avoid 153, 6%; Undraftable 335, 3%. Generational
  is RBs only, because RBs produce sooner in NFL years 1-4. The map is
  presentation; the prospective test is unchanged.
- Rejected after a walk-forward test (classes 2014-2022): choosing the
  rank-slope pooling by leave-one-class-out (worse in every class
  resample) and a power-conference flag in the college profile (better in
  45% of resamples: no gain). Top TEs are over-predicted by the model only
  a little (expected 0.72, observed 0.52, six players).
- Comparison with Broadly's published RB and WR grades (Google Sheets,
  2016/2017-2025 classes, matched by name; his grades are made after the
  NFL draft and may include later revisions). Spearman with our as-issued
  grades: RB 0.67, WR 0.78. Starter AUC on mature classes: RB ours 0.863,
  actual pick 0.853, Broadly 0.876; WR ours 0.755, actual pick 0.793,
  Broadly 0.853. The WR gap is the largest known weakness of the model.

## PG-016 College adjustment scaled by rank; candidates frozen for the 2023 test (2026-12-01)

A second council review (Claude Fable 5.2, GPT-6.2 Astra, Gemini 4 Neon)
looked for better methods, with Broadly's published RB and WR grades and
online research, after the owner asked for grades built on football data
and adjusted for the level of competition.

- Change: the college adjustment is scaled by the scout expectation. Each
  row of the standardized college inputs is multiplied by
  `0.15 + 0.85 * clip(scout / A_pos, 0, 1)` when the penalty is chosen, when
  the ridge is fit, and when a prospect is graded. Reason, found on classes
  2005-2013 before any test (Gemini): for WRs ranked in the top 32, college
  production correlates +0.50 with the outcome and the outcome spread is
  0.59; for WRs ranked 201 or worse, +0.02 and 0.19. One shared weight let
  late-round zeros flatten the effect for top prospects.
- Walk-forward 2014-2022 (exploratory; these classes have now been used for
  many tries): RMSE 0.379 against 0.383 for PG-015 and 0.388 for the rank
  alone; better than PG-015 in 99.2% of class resamples and 7 of 9 classes.
  Reproduced independently. Mature tier outcomes stay in order
  (Generational 5 players, 100% starters; Elite 31, 45%; Upside 70, 36%;
  Draftable 111, 21%; Avoid 174, 6%; Undraftable 320, 3%).
- Rejected (no gain on 2014-2022 in three independent tests): opponent
  adjustment of production by SP+ defense (40-58% of resamples), team SP+
  offense as an input (0-1%), a power-conference flag (45%), production by
  age 20, final-season touchdowns. Level of competition is already priced by
  the scouts' rank, and share-of-team inputs partly cancel it. The SP+ and
  SRS files stay cached for later use.
- WR gap to Broadly. On WRs taken in picks 1-64 the model beats the actual
  pick (AUC 0.73 against 0.64) and Broadly reaches 0.81; on later picks the
  pick itself carries the information (0.88). Broadly grades after the draft.
  No tested college input closes the rest of the gap; film or route data
  (not available) may.
- Frozen candidates for the prospective test (decided now, scored once with
  the 2023 class after 15 February 2027, each against PG-016, adopted only
  with lower squared error on the new classes and, for a WR input, lower WR
  error):
  1. WR early declare: 1 when the draft class minus the first season with a
     box-score line is 3 or less.
  2. WR opponent-adjusted, age-adjusted dominator (`age_opp_dom`, Gemini's
     definition in its council reply of 2026-12-01).
  3. ESPN rank cap raised from 100 to 250.
- Rule for later ideas: screen on classes 2005-2013 first and require the
  same sign; fix the list before scoring; require a class-resample win
  share of 97.5% or more on retrospective tests.
- Outcomes so far: for careers with fewer than four complete seasons the
  past-classes page shows the tier so far ("elite so far (2 of 4)"); with
  one season it is that season's tier. Only complete careers train the
  model or count in tier results.

## PG-017 Route data, target data, and more scouting grades: not adopted (2026-12-01)

The owner asked for route data and more scouting grades to improve WR
grades. A third council review (Claude Fable 5.2, GPT-6.2 Astra, Gemini 4
Neon) researched sources and tested candidates: screened on classes
2005-2013 first, then one fixed list scored on 2014-2022.

- College targets (ESPN play-by-play, sportsdataverse, CC BY 4.0, reduced
  to receiver-game rows in `derived/college_targets/`): target share, yards
  per target, EPA per target, third-down and red-zone target share. Several
  passed the 2005-2013 screen, then lost to PG-016 in 7 or 8 of 9 classes
  (0-2% of class resamples). The data also drifts: the receiver is named
  on 53-95% of incomplete passes by season, and in 2024 only 22% of team
  games name half of them.
- Route data (yards per route run): no free or licence-clean college
  source. PFF (PFF+ Annual $99.99, Pro $199.99 with an API) charts college
  games from the 2014 season, so classes before 2015 have no routes and the
  walk-forward cannot be trained on it yet; its terms allow a private model
  only during an active subscription and restrict retention. SIS DataHub
  costs $999.99 a year. In the one published side-by-side (Fantasy Life,
  in-sample), yards per route run correlates 0.35 with NFL points per game
  and yards per team pass attempt, already an input, 0.36. Not adopted.
- Scouting grades: ESPN `preDraftGrade` is the rank on another scale
  (within-class Spearman 0.998 or more) and its top values drift down over
  time; no gain in any form (best 47% of resamples). NFL.com grades,
  consensus boards (Arif Hasan, NFL Mock Draft Database, Grinding the Mocks,
  Jack Lichtenstein), and the PFF board have no history before 2014-2019
  and no open reuse licence, so they cannot be trained or tested
  walk-forward. A second board correlates about 0.82 with ESPN and does not
  supply film-level information. Weighting scouts more is not supported:
  the model already learns the balance.
- Later use: a dated consensus board can replace the single ESPN rank as
  the 2027+ board rank once a dated history exists; PFF yards per route run
  can be shown as a descriptive sub-grade from the owner's own exports.
- PG-016 and its three frozen candidates stay unchanged.

## PG-018 Experiment protocol for model changes (2026-12-01)

The owner wants to improve the model step by step against a score that can
be checked. Repeated tries on one set of classes fit its luck, so each set
has one job:

- Practice set, classes 2005-2013 (722 players): any number of tries. Each
  class is graded by a model fit on the other eight practice classes. A
  candidate passes when its error is lower than PG-016's (the same-sign rule
  of PG-016). These classes have fewer ESPN ranks (42-90% by class), so the
  practice score is noisier than the check score.
- Check set, classes 2014-2022: as-issued walk-forward, as in PG-015. The
  command refuses a candidate that has no passed practice run with the same
  file and the same labels and inputs. A candidate passes with a paired
  class-resample win share of 97.5% or more against PG-016 (2,000
  resamples, seed 2027). Passing the check does not change the grade: an
  adoption is a new decision record.
- Final test, classes 2023 and later: never scored by the command. The
  PG-015 prospective test and the three frozen PG-016 candidates are scored
  as the ledger says.
- Main score: squared error on the outcome value `y` (RMSE shown). WR error,
  WR rank correlation, and WR starter AUC are shown but do not decide.
- Every run appends one line to `docs/prospect-grades/experiment_log.jsonl`
  (time, stage, candidate file hash, changed settings, code commit, data
  hashes, scores, try number, check number). The log holds no player names
  and is committed, so the number of tries is always known.
- Candidates are Python files in `prospect_grades/candidates/`: `SPEC` sets
  fields of `value_model.ModelSpec` (defaults are PG-016), and an optional
  `add_features(frame)` adds inputs without seeing the outcome.
- Command: `python -m prospect_grades experiment --candidate <file>
  [--stage check]`. The default candidate is PG-016 unchanged (the reference
  numbers).
- `ModelSpec` refactor: the as-issued grades of all 1,034 past players are
  unchanged (largest difference 0.0).

PG-018 amendment (2026-12-01, before any automated search): three rules
make the command safe for a loop that tries many candidates.

- The actual NFL pick is known only after the draft, so a candidate cannot
  use it: a profile that names `overall_pick` (or an outcome column) is
  refused, and `add_features` gets the rows without `overall_pick`,
  `player_name`, and the outcome, in a shuffled order (the stored order
  follows the pick).
- Check budget: classes 2014-2022 allow five checks in all, including the
  rank-cap-250 check already logged. Each check needs a win share of 99.5%
  (0.025 split over five checks), so the chance that any change without a
  real gain passes stays at 2.5% or less. When the budget is used, the
  command refuses more checks. Only a new decision record that adds newly
  mature classes can open a new check set.
- Practice rule: lower error than PG-016 and a win share of 80% or more on
  the practice classes. Under the first rule (lower error only), about half
  of the changes with no real gain passed. A practice run logged under the
  first rule does not open a check.
- A loop that climbs on the practice set makes its own practice score too
  high. Only the check result counts, so a loop sends one final candidate
  to a check, not each step.

## PG-019 First model search loop: no change, no check used (2026-12-01)

The owner started a loop under PG-018: a researcher (GPT-6.2 Astra, high)
proposed changes and an implementer and judge (Claude Opus 5.5, high)
decided, built, and scored them on the practice set (classes 2005-2013).
Two rounds ran.

- Round 1 proposals:
  1. A two-part model: the chance of a positive outcome times its size,
     each a ridge fit on rank and college inputs, ESPN rank cap 250, and
     rank 180 for an unranked prospect.
  2. One shared coefficient for age (all positions) and for receiving
     yards per team pass (WR and TE).
  The researcher screened about 100 variants outside the logged command
  before it chose them.
- Logged practice tries 4-7 (PG-016: RMSE 0.35093):

  | Candidate | RMSE | WR RMSE | Win share | Classes won |
  |---|---|---|---|---|
  | Shared age and receiving coefficients | 0.34931 | 0.30129 | 90.8% | 7 of 9 |
  | Two-part, rank cap 250 | 0.34660 | 0.29740 | 94.9% | 7 of 9 |
  | Two-part with shared coefficients | 0.34561 | 0.29686 | 96.4% | 7 of 9 |
  | Two-part, rank cap 100 | 0.34841 | 0.29789 | 83.5% | 4 of 9 |

- Round 2 (robustness, one new variant screened):
  - Classes 2005 and 2012 give 81% of the two-part gain; without them its
    win share is 70%.
  - Rank cap 250 gives 42% of the gain. Most of that comes from practice
    classes with many missing ESPN ranks. In the four practice classes with
    85% coverage or more (classes 2014-2022 have 85-94%), raising the cap
    increased the error, and the two-part model won only 2 of 4.
  - A learned "no rank" flag was worse than the fixed rank 180.
  - The shared coefficients lose 2005 and 2011 by about twice a typical
    class win.
  - The judge estimated at most about a 30% chance that the best candidate
    reaches the 99.5% check bar, before any discount for the selection.
- Decision: stop. No candidate is sent to a check; 4 of the 5 checks stay
  unused. PG-016 stays the grade model.
- Code: the shared-coefficient option stays (`ModelSpec.shared_profile_columns`,
  default off, candidate `shared_age_receiving.py`). The two-part model was
  removed before the merge. It is in commit `e2d03e9`, which the log lines
  name, for reproduction.
- Process notes for later loops:
  - Count screens made outside the command. Round 1 made about 100, so
    its logged practice scores are optimistic.
  - The researcher read the log, which holds the check result of the
    rank-cap-250 candidate (59%). One check number reached the search.
    Later loops give the researcher a log copy without check entries.
  - With nine practice classes, the practice set cannot show a gain at
    the level the check needs. A loop is worth running only for an idea
    with a broad gain across classes and rank bands, not for small tuning.

## PG-020 Data search loop: new pre-draft data adds nothing to the ESPN rank (2026-12-01)

The owner asked the loop to find new data, not only re-tune existing
inputs. A researcher (GPT-6.2 Astra, high) surveyed sources and tested five
inputs outside the command; an implementer and judge (Claude Opus 5.5, high)
checked the work, linked the data, and logged eight practice tries (log
tries 8-15). Definitions were fixed and committed before scoring. In all,
13 variants were scored against practice outcomes. None beat PG-016
(practice RMSE 0.35093).

| Input (source) | Practice RMSE | Win share |
|---|---|---|
| QB sack rate, last two seasons (sportsdataverse, CC BY 4.0) | 0.35170 | 7.9% |
| Best teammate's prior receiving yards (sportsdataverse) | 0.35210 | 7.8% |
| Punt-return share (sportsdataverse) | 0.35238 | 5.2% |
| Years since high-school signing (CFBD recruiting) | 0.35326 | 10.3% |
| Consensus All-America flag (source not verified) | 0.35373 | 9.2% |
| Top-100 recruit flag (CFBD recruiting) | 0.35289 | 2.2% |
| Recruit rank score (CFBD recruiting) | 0.35424 | 0.5% |
| RB speed score (combine) | 0.35185 | 16.9% |
| TE speed score (combine) | 0.35200 | 0.2% |
| WR vertical jump (combine) | 0.35155 | 20.0% |
| WR speed score (combine) | 0.35196 | 0.0% |
| Combine bundle (RB/TE speed score, WR vertical) | 0.35206 | 9.1% |
| Recruit rank score plus combine bundle | 0.35313 | 12.0% |

- The recruiting inputs score worse than the ESPN rank alone (0.35244):
  the scouts' rank already prices recruiting, as it prices conference
  strength (PG-016).
- Sources that cannot be tested on the practice classes: CFBD player usage
  and player PPA (no rows for 2004-2012), returning production (2014+), team
  talent (2015+), transfers (2021+). CFBD roster experience and injury fields
  are constant and unusable.
- Recruit matching: CFBD athlete id, then name and committed school, then a
  unique name in the window: 31-86% of each practice class (64% overall);
  only national ranks 1-100 are used, because the 2000-2001 lists hold only
  the top 119-130 recruits.
- License: the combine and draft picks come from Pro Football Reference
  through nflverse. PG-002 already records that private use was accepted.
- Code kept: `prospect_grades/predraft_measures.py` links recruiting ranks
  and combine drills on pre-draft keys only (tested), with the eight
  candidate files, for later rounds and board descriptions.
- Process: the implementer read its own eight log lines with `tail`; it saw
  no check entry. No check was used; 4 remain. PG-016 stays.
- Reading: with the free public data now tested (production, efficiency,
  teammates, return work, recruiting, athletic testing, honors, team and
  opponent strength), the ESPN rank plus the PG-016 college adjustment is
  close to what public pre-draft data allows. The next gains need data of a
  different kind (film or route charting, PG-017) or post-draft information
  (the actual pick, Phase 3).

