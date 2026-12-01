# Prospect grades: ledger

## Current phase

Phase 0 (data and draft-capital baseline): complete on 2026-12-01.
Phase 1 (college model): not started.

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
- Hit rates fall with pick range at every position and format.
- Walk-forward test classes 2014-2022. Draft capital beats the base rate for
  every position, format, and label except Triton QB elite (Brier skill
  -0.001). On the gate comparison (Duck, RB+WR, `starter_hit`), it wins in
  100% of class resamples (Brier skill 0.26 for RB and WR).
- Tests: `tests/test_prospect_grades.py` (16) and the full suite (84) pass.

## Next step

Phase 1: college features. Ingest CollegeFootballData season statistics
(2004+) and recruiting ratings, join them to the drafted sample through
`cfb_player_id` and names, and fit one regularized model per position with
draft capital as an input. Evaluate against PG-007.

## Open items

- Start dated market snapshots (FantasyPros dynasty rankings now, rookie
  rankings when the 2027 list appears; FantasyCalc 1QB and Superflex values).
  Old copies cannot be recovered later.
- Phase 1 needs a CollegeFootballData API key (free tier is enough).
- `docs/draft-intelligence/VALUE_MODEL_BOUNDARIES.md` exists only on
  `feat/draft-intelligence`. Add a prospect-grade row there when the branches
  meet.
- Sleeper scoring keys `st_ff` and `st_fum_rec` score zero (no source).
