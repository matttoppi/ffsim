# Prospect grades: ledger

## Current phase

Phase 0 (data and draft-capital baseline): complete on 2026-12-01.
Phase 1 (college model): complete on 2026-12-01. The gate failed: college
inputs did not improve the forecast once the actual pick is known (PG-010).
College production does relate to outcomes on its own.
Phase 1b (pre-draft model with the projected pick and college production,
PG-011): complete on 2026-12-01. The pre-draft grade is this model.
Phase 2 (2027 pre-draft board): built on 2026-12-01 (PG-012, PG-013). Not
frozen; the board is rebuilt from new ESPN snapshots until the draft. A
league-free grade out of 4 with tiers replaced the league-specific grade on
2026-12-01 (PG-015).

## Done

- Plan, decision log (PG-001 to PG-007), and the Phase 1 gate committed
  before any outcome was computed.
- `python -m prospect_grades snapshot`: nflverse draft picks, combine,
  players, regular-season statistics 2005-2026, and play-by-play reduced to
  long-touchdown and pick-six counts. 10 MB in the data root; 37 s.
- `python -m prospect_grades labels`: league re-scoring, season tiers, and
  labels for 1,756 drafted QB/RB/WR/TE (2005-2026) in three formats.
- `python -m prospect_grades baseline`: walk-forward draft-capital baseline,
  hit rates by pick range, and a report in `output/prospect_grades/`.
- `python -m prospect_grades market-snapshot`: daily dated market snapshots
  (PG-008); first snapshot 2026-12-01.
- `python -m prospect_grades college`: CollegeFootballData draft records and
  recruiting (158 calls, cached), ESPN college box scores 2004-2025, and the
  PG-009 inputs for every pick.
- `python -m prospect_grades gate`: the one-time Phase 1 gate. Record:
  `output/prospect_grades/phase1_gate.json`.

- `python -m prospect_grades market-snapshot` also saves ESPN's QB/RB/WR/TE
  prospects for the next draft (PG-012); first file 2026-12-01 (21 of
  ESPN's top 50 for 2027).
- `python -m prospect_grades board`: the 2027 board from saved files, with
  the PG-011 grade, the projected pick range, draft capital over the range
  and at picks 10/32/64/100, descriptive sub-grades, and similar past
  prospects. Output: `output/prospect_grades/board/board_<date>.html` and
  `.json`; 19 s. `--freeze` writes a read-only copy (PG-013).

- `python -m prospect_grades history`: as-issued league-free grades (PG-015)
  for 1,034 drafted QB/RB/WR/TE (classes 2014-2026), the tier outcome table,
  the exploratory evaluation, and `output/prospect_grades/history/past_classes.html`
  (one sortable list of every class); 44 s. `board` needs this file.
- Council review (2026-12-01; Claude Fable 5.2, GPT-6.2 Astra, Gemini 4
  Neon): league-free target, ESPN rank as a monotone scout prior, a capped
  college adjustment, one model for all positions, an expected-value grade.
  Recorded as PG-015 before the fit.

## Validation (as of 2026-12-01)

- Scoring: with nflverse's own PPR definition (rushing, receiving, and sack
  fumbles only; no fumble-recovery touchdowns), the re-scored points equal
  `fantasy_points_ppr` for every skill player-season 2005-2026 (0
  mismatches).
- Identity: 1,714 picks resolved, 42 picks without an identifier never played
  an NFL game (true zero outcomes), 0 unresolved.
- Starting slots (2024): QB 10 in both 10-team 1QB formats and 24 in the
  12-team Superflex format. TE starters: 24 with the +1.0 premium and 17 with
  +0.5 (both 10-team).
- Known players: Chase, Jefferson, McCaffrey, Barkley, and Allen are elite;
  Reagor, Harry, and Lance have no tier; Pitts is a contributor.
- Hit rates fall with pick range at RB, WR, and TE in every format. At QB,
  picks 161+ are slightly above picks 101-160 (one or two late-round hits).
- Join check: 164 resolved picks have no skill-position season row. Nine of
  their seasons have offensive statistics under a defensive position (for
  example Travis Hunter 2025-2026 as CB, Jordan Thomas 2018 as LB); none of
  those seasons would reach a tier. The rest never recorded skill statistics.
- Calibration: the log-pick baseline predicts too low in rounds 2-3 (Duck RB
  round 2: 0.29 predicted, 0.64 observed). The Phase 1 gate comparator was
  changed before any Phase 1 fit; see the PG-007 amendment.
- Elite labels are rare: 6-7 elite QBs and 7-11 elite TEs in all mature
  classes. The QB elite label is the same in Duck and Superflex, because the
  elite rule counts dedicated slots only.
- Walk-forward test classes 2014-2022. Draft capital beats the base rate for
  every position, format, and label except Triton QB elite (Brier skill
  -0.001). On the gate comparison (Duck, RB+WR, `starter_hit`), it wins in
  100% of class resamples (Brier skill 0.26 for RB and WR).
- College link: 1,350 picks by college identifier, 335 by name and team, 71
  not found; 84-100% of each class. College coverage is the same for hits and
  misses within pick bands. ESPN and CollegeFootballData receiving yards agree
  on 98% of 2012-2019 seasons.
- Phase 1 gate (scored once, 2026-12-01; Duck, RB+WR, `starter_hit`, test
  classes 2014-2022, 482 players): Brier 0.1228 for the college model and
  0.1205 for draft capital alone. The model wins in 11.9% of class resamples;
  80% interval of the Brier difference (model minus capital) -0.0002 to
  +0.0048. RB ties (0.1263 against 0.1264); WR is worse (0.1205 against
  0.1167). Synthetic power at an effect of 0.6 per SD was 55%, so the result
  says "not shown", and the point estimate is worse than the no-effect mean.
- College production alone (mature classes, Duck, `starter_hit`): AUC 0.65
  WR, 0.67 RB, 0.73 TE, 0.69 QB; the pick alone: 0.83, 0.83, 0.87, 0.81.
  ESPN pre-draft rank is a median of 24 picks from the actual pick (Spearman
  0.84), with 78-89% coverage.
- Pre-draft evaluation (PG-011, 2026-12-01, `output/prospect_grades/predraft_report.md`),
  Brier on test classes 2014-2022, Duck format (pre-draft model / projected
  pick only / college alone / actual pick): QB 0.0887 / 0.0929 / 0.0856 /
  0.0885; RB 0.1331 / 0.1331 / 0.1684 / 0.1264; TE 0.0789 / 0.0775 / 0.0987 /
  0.0832; WR 0.1172 / 0.1143 / 0.1465 / 0.1167. Primary comparison (RB+WR):
  the pre-draft model beats the projected pick alone in 18.8% of class
  resamples; 80% interval of the difference -0.0009 to +0.0046.
- Reading: ESPN's pre-draft rank forecasts as well as the actual pick for WR
  and TE, and nearly as well for RB. College production alone beats the base
  rate (WR 0.1465 against 0.1551) but adds little once the expert rank is
  known: the big boards already use it. The penalty kept its weight small.
- Board rank: ESPN's live `overall` rank equals CollegeFootballData
  `preDraftRanking` for every ranked 2025 and 2026 pick (245 and 246),
  joined on the ESPN draft-athlete identifier. An archived ESPN page from the
  evening of the 2025 draft agrees for the six players it lists.
- Pick range (`tools/prospect_pick_range_check.py 2025 2026`): 82% of held-out
  picks inside the 80% interval (leave-one-class-out, 2014-2026). The drafted
  share by rank band is close to ESPN's full 2025 and 2026 lists up to rank
  150 and a little low for ranks 151-300 (PG-012).
- Phase 1 inputs are unchanged after the `college.py` refactor (rebuilt
  `inputs.parquet` equals the saved file).
- First board (as of 2026-12-01, not frozen; output only, not committed,
  because the repository is public and grades are private, PG-002): 21
  prospects. QB starter chances are low in the two 1QB leagues and several
  times higher in Superflex. QB and TE elite chances are nearly flat across
  ranks (PG-013). The PG-011 QB model is calibrated in sample (rank 1-10:
  0.18 predicted, 0.16 observed in Duck).
- League-free grade (PG-015, exploratory on classes already used, 2014-2022,
  711 players): RMSE 0.383 against 0.388 for ESPN rank alone; wins in 99.4%
  of class resamples and 7 of 9 classes; Spearman rises at every position.
  With one grade anchor for all positions (PG-015 second amendment), mature
  tier outcomes rise in order: Generational 4 players, 100% starters; Elite
  27, 56%; Upside 69, 32%; Draftable 123, 22%; Avoid 153, 6%; Undraftable
  335, 3%.
- PG-016 (2026-12-01): the college adjustment is scaled by the scout
  expectation. Walk-forward 2014-2022 (exploratory): RMSE 0.379 against
  0.383 (PG-015) and 0.388 (rank alone); better than PG-015 in 99.2% of
  class resamples. Opponent, team-strength, and conference adjustments were
  tested and rejected. Three candidates are frozen for the 2023 test.
- PG-017 (2026-12-01): college targets from play-by-play, ESPN's cardinal
  grade, and other scout boards were tested or researched; none beats
  PG-016. College route data has no free source and no history before the
  2014 season.
- Against Broadly's published grades (after the draft): starter AUC RB 0.863
  ours against 0.876 his; WR 0.755 against 0.853 (the actual pick alone:
  0.793). WR is the weakest position of the model.
- Tests: `tests/test_prospect_grades.py` (28) and `tests/test_prospect_board.py`
  (46) pass; 142 in the suite.
- PG-018 (2026-12-01): experiment command for model changes, with a
  practice set (2005-2013, any number of tries), a logged check set
  (2014-2022, 97.5% rule, only after a passed practice run), and a committed
  log of every try. Reference on the practice set: RMSE 0.351 for PG-016,
  0.352 for the rank alone.
- PG-018 amendment (2026-12-01): candidates cannot use the actual NFL pick;
  five checks of 2014-2022 in all at 99.5% each (one used); practice needs
  an 80% win share.
- PG-019 (2026-12-01): first model search loop (Astra researcher, Opus
  judge), two rounds, practice tries 4-7. A two-part model and shared
  coefficients passed the practice rule, but the gain came from two classes
  and from rank handling that does not fit later classes. Stopped with no
  check; 4 checks remain. Shared coefficients kept as an option (off).
- PG-020 (2026-12-01): data search loop. Recruiting ranks, combine drills,
  QB sack rate, receiving competition, punt returns, signing year, and
  All-America honors: 13 variants, none beat PG-016 on the practice set.
  No check used; 4 remain.

- `python -m prospect_grades serve-site`: rebuilds today's board and the
  private pages, and serves them on the tailnet only (macOS launch agent on
  `127.0.0.1:8446`, `tailscale serve` on port 8445). The address opens the
  class comparison page: each 2027 prospect against past players at the
  position, with the past players whose grades are closest. Run it again for a
  new board; the pages do not update by themselves.
- The data root moved out of the checkouts to
  `~/.local/share/prospect_grades/data/` on 2026-12-03 (PG-002), so every
  worktree uses the same data.

## Next step

Keep the daily ESPN snapshots running, rebuild the board as ESPN adds
prospects (the early-entry deadline is mid-January 2027), and add birth dates
and combine 40 times with a supplement file when they are known. Freeze the
board shortly before the 2027 draft (late April) and record the hash here.
After 15 February 2027: run `snapshot`, `labels`, `college`, and `history`
again, then score the PG-015 prospective test on the 2023 class once and
record it here (if the grade model's squared error is higher than the scout
prior's, the headline becomes the scout prior). Score the three frozen PG-016
candidates the same way. Then freeze the board.
Then Phase 3: the post-draft update against the frozen board.

## Open items

- Market snapshots run daily since 2026-12-01 (PG-008), from an installed
  copy of `prospect_grades/market.py`. Copy the module again after a change.
  The copy with the ESPN prospect snapshot was installed on 2026-12-01 from
  `feat/prospect-grades-board`.
- ESPN gives no birth date, so 2027 ages are missing until a supplement adds
  them; the PG-011 model then uses the median age.
- The CollegeFootballData key is in the ignored `.env` (`CFBD_API_KEY`).
- `docs/draft-intelligence/VALUE_MODEL_BOUNDARIES.md` exists only on
  `feat/draft-intelligence`. Add a prospect-grade row there when the branches
  meet.
- Sleeper scoring keys `st_ff` and `st_fum_rec` score zero (no source).
