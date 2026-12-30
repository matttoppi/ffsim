# Fantasy Football Simulator

Run repeatable Monte Carlo simulations for a Sleeper fantasy football league. Data refreshes are explicit, so simulation runs use stable local snapshots instead of changing API responses.

## Setup

Python 3.12 or newer is recommended.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Edit `config.json` with the Sleeper league ID and desired simulation settings:

```json
{
  "league_id": "1048288271089983488",
  "simulations": 150,
  "seed": 2026,
  "regular_season_weeks": 14,
  "results_file": "results.json"
}
```

## Refresh data

Before the first simulation, and whenever source data changes, run:

```bash
python main.py refresh
```

This fetches Sleeper league, roster, matchup, player, and FantasyCalc data. It combines those sources with these checked-in files:

- `datarepo/PFFProjections/projections.csv`
- `datarepo/PFFProjections/kickers.csv`
- `datarepo/PFFProjections/dsts.csv`
- `datarepo/Special/combined_injury_risk_data.csv`

The generated player, league, and matchup snapshots are ignored by Git.

See [`datarepo/README.md`](datarepo/README.md) for the complete data inventory,
season labels, source/access requirements, and which files are not integrated yet.

## Run simulations

```bash
python main.py simulate
```

The run reads only local snapshots and writes structured output to `results.json`. The seed makes repeated runs against the same snapshots reproducible.

Command-line options can override the config without editing it:

```bash
python main.py simulate --simulations 1000 --seed 42 --output results/week-1.json
python main.py simulate --plots
```

The JSON result is the intended boundary for a future API or website: it contains run metadata plus team probabilities and player summaries.

## Hosting and performance

Do not run the simulation for every page view. Precompute `results.json` after refreshing the inputs, then serve it with a static website. This makes page loads fast, avoids server cold starts, and can be hosted for free with GitHub Pages or Cloudflare Pages.

Recommended schedule:

- During the season, refresh and simulate once each morning.
- Run again after projections, injuries, trades, or rosters change.
- In the offseason, run only when an input changes.
- Do not rerun unchanged inputs. A fixed seed produces the same result from the same snapshots.

For a casual league, 5,000 simulations is a good hosted default. The approximate statistical uncertainty below is the 95% margin for an outcome whose true probability is near 50%, where Monte Carlo estimates are least precise:

| Simulations | Approximate margin |
| ---: | ---: |
| 150 | +/- 8 percentage points |
| 1,000 | +/- 3 percentage points |
| 5,000 | +/- 1.4 percentage points |
| 10,000 | +/- 1 percentage point |

A representative synthetic benchmark took about 1-2 seconds for 150 simulations, 8 seconds for 1,000, and 80 seconds for 10,000 on a development machine. These are directional figures, not production guarantees. A scheduled 5,000- or 10,000-simulation job should still be inexpensive enough for the free allowance of a hobby-scale CI service, while website visits only download the generated JSON.

Before rewriting the simulation in Rust, optimize the existing Python path:

- Load and parse matchup snapshots once per run instead of once per simulated season.
- Precompute immutable per-player distribution parameters.
- Track running count, sum, minimum, and maximum values instead of retaining every score when plots are not requested.
- Import data-refresh and plotting dependencies only for commands that use them.

Consider extracting the simulation kernel into Rust only if users eventually need uncached, interactive scenarios and profiling shows that optimized Python cannot meet the latency target. Rust compiled to WebAssembly could then run in the browser while preserving static hosting.

### Current in-season limitation

The simulator currently uses Sleeper matchup snapshots to determine pairings, but it starts every simulated season at 0-0 and does not incorporate completed matchup scores or current standings. Frequent in-season recomputation will not produce true rest-of-season playoff odds until completed weeks are preserved and only future weeks are simulated.

## Checks

```bash
python -m unittest -v
python -m compileall -q .
```

Tests cover scoring regressions, roster-derived lineups, configuration, playoff scheduling, and JSON result generation.
