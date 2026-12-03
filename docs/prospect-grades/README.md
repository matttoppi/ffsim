# Dynasty rookie prospect grades

## Purpose

Grade each incoming NFL rookie (QB, RB, WR, TE) for dynasty rookie drafts, and
grade past classes on the same scale, so a new prospect can be compared with
past prospects and what they became.

The grade is a calibrated probability: the chance that the player becomes a
fantasy starter (and, separately, an elite player) under the rules of one of
the user's dynasty leagues. Sub-grades explain the overall grade.

The package lives beside `ffsim` as `prospect_grades/`. It imports
`ffsim.scoring`; `ffsim` does not import it. It is offline research and is not
part of the redraft draft engine.

## Design summary

- One small, regularized model per position. Draft capital is an input.
- Before the NFL draft, the grade is the average over a projected pick range
  (Monte Carlo over the draft slot). After the NFL draft, the actual pick
  replaces the range. The model and the scale do not change.
- Historical grades are "as-issued": the model for class `v` sees only classes
  whose outcome was complete before the `v` draft, and only pre-draft inputs.
- The grade must beat draft capital alone out of sample before it claims an
  edge. Draft capital is expected to be hard to beat; see `DECISIONS.md` PG-007.
- No neural network and no language model as the grader. The sample is small
  (about 80 drafted QB/RB/WR/TE per class), and a language model already
  knows how past players turned out.

## Phases

0. **Data and draft-capital baseline.** Source snapshots, identity, league
   re-scoring, outcome labels, and a walk-forward draft-capital baseline with
   hit-rate tables.
1. **College model.** College production, age, size, and athletic inputs;
   one model per position; the predeclared gate in PG-007.
2. **2027 pre-draft board.** The PG-011 grade from a dated ESPN big-board
   rank, a projected pick range, draft capital at fixed picks, descriptive
   sub-grades, similar past players, and an HTML view. The board is frozen
   before the NFL draft (PG-012, PG-013). The grade is league-free: an
   expected position-relative value from ESPN rank and college production,
   shown out of 4 with tiers (PG-015).
3. **Post-draft update.** Actual picks, the gap to rookie ADP, "available at
   my pick", and grades for past rookie picks in the user's leagues.

Current state and the next step are in `LEDGER.md`. Durable decisions are in
`DECISIONS.md`.

## Commands

```bash
python -m prospect_grades snapshot   # download source data into the data root
python -m prospect_grades labels     # score seasons and build outcome labels
python -m prospect_grades baseline   # walk-forward draft-capital baseline and report
python -m prospect_grades market-snapshot   # dated market and ESPN prospect snapshots
python -m prospect_grades history    # as-issued league-free past grades and the past-classes page
python -m prospect_grades experiment --candidate prospect_grades/candidates/<file>.py [--stage check]   # score a model change (PG-018)
python -m prospect_grades board --as-of 2026-12-01 [--supplement extra.csv] [--freeze]
python -m prospect_grades site --as-of 2026-12-01   # private pages (board, class comparison, past classes) for a private server
python -m prospect_grades serve-site   # rebuild today's board and pages, and serve them on the tailnet only (macOS)
```

### Private pages on the tailnet

Run from any checkout or worktree, with the project's Python (in a worktree
without `.venv`, use the main checkout's `.venv/bin/python`):

```bash
python -m prospect_grades serve-site
```

It runs `history` when the past-class grades are missing or out of date, then
`board` and `site` for today (`--as-of` sets another date), and then:

- installs or refreshes the launch agent `com.matt.prospect-grades.site-server`,
  which serves `~/.local/share/prospect_grades/site` on `127.0.0.1:8446` only;
- runs `tailscale serve --bg --https=8445 http://127.0.0.1:8446`, which only
  devices on the tailnet can open;
- prints the address, for example `https://<machine>.<tailnet>.ts.net:8445/`.

The address opens the class comparison page, with links to the full board
and the past classes. The pages do not update by themselves: run the command
again for a new board. Never use `tailscale funnel` for these pages (PG-002).

## Data

The data root is `~/.local/share/prospect_grades/data/`, outside the
repository, so every checkout and worktree uses the same data. Set
`PROSPECT_GRADES_DATA_DIR` to use another location, for example a share on
nexus for large inputs. Raw source files are never committed.

| Input | Source | Coverage | Terms |
|---|---|---|---|
| Draft picks | nflverse `draft_picks` (Pro Football Reference) | 1980+ | Private use only (PG-002) |
| Combine | nflverse `combine` (Pro Football Reference) | 2000+ | Private use only (PG-002) |
| NFL season statistics | nflverse `stats_player` regular season | 1999+ | CC-BY 4.0 |
| Long touchdowns, pick-sixes | nflverse play-by-play, reduced to counts | 1999+ | CC-BY 4.0 |
| Player identifiers | nflverse `players` | current | CC-BY 4.0 |
| League rules | Sleeper league settings, `prospect_grades/formats.json` | 2026 | User's own leagues |
| College statistics (Phase 1) | CollegeFootballData | 2004+ | Model training permitted; no raw redistribution |
| College box scores | ESPN via sportsdataverse `espn_cfb_player_box` | 2004+ | CC BY 4.0 |
| Prospect rankings (Phase 2) | ESPN draft API, saved daily in the market directory | 2027 class from 2026-12-01 | Undocumented API; ESPN terms; private use only (PG-012) |
