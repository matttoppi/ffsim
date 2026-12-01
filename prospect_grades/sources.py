"""Download nflverse source snapshots into the data root (PG-002)."""

import hashlib
import json
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

import pandas as pd

from prospect_grades.paths import data_root, derived_dir, raw_dir


NFLVERSE_RELEASES = "https://github.com/nflverse/nflverse-data/releases/download"
FIRST_SEASON = 2005
STATIC_ASSETS = {
    "draft_picks.parquet": "draft_picks/draft_picks.parquet",
    "combine.parquet": "combine/combine.parquet",
    "players.parquet": "players/players.parquet",
}
PLAY_COLUMNS = [
    "season_type", "pass_touchdown", "rush_touchdown", "yards_gained",
    "td_player_id", "passer_player_id", "interception", "return_touchdown",
]
# Same event rules as tools/extract_scoring_events.py (PG-003).
LONG_TOUCHDOWN_EVENTS = (
    ("receiving_tds_40_plus", "td_player_id", "pass_touchdown", 40),
    ("receiving_tds_50_plus", "td_player_id", "pass_touchdown", 50),
    ("rushing_tds_40_plus", "td_player_id", "rush_touchdown", 40),
    ("rushing_tds_50_plus", "td_player_id", "rush_touchdown", 50),
    ("passing_tds_40_plus", "passer_player_id", "pass_touchdown", 40),
    ("passing_tds_50_plus", "passer_player_id", "pass_touchdown", 50),
)
EVENT_STATS = tuple(event[0] for event in LONG_TOUCHDOWN_EVENTS) + ("pick_sixes_thrown",)


def current_season(as_of):
    return as_of.year if as_of.month >= 9 else as_of.year - 1


def stats_file(season):
    return raw_dir() / "nflverse" / f"stats_player_reg_{season}.parquet"


def events_file(season):
    return derived_dir() / f"scoring_events_{season}.parquet"


def snapshot(as_of, log=print):
    manifest = {"as_of": as_of.isoformat(), "files": {}}
    target = raw_dir() / "nflverse"
    target.mkdir(parents=True, exist_ok=True)
    derived_dir().mkdir(parents=True, exist_ok=True)

    for name, asset in STATIC_ASSETS.items():
        manifest["files"][name] = _download(f"{NFLVERSE_RELEASES}/{asset}", target / name)
        log(f"downloaded {name}")

    for season in range(FIRST_SEASON, current_season(as_of) + 1):
        url = f"{NFLVERSE_RELEASES}/stats_player/stats_player_reg_{season}.parquet"
        manifest["files"][stats_file(season).name] = _download(url, stats_file(season))
        with tempfile.TemporaryDirectory() as scratch:
            plays_path = Path(scratch) / "plays.parquet"
            url = f"{NFLVERSE_RELEASES}/pbp/play_by_play_{season}.parquet"
            entry = _download(url, plays_path)
            plays = pd.read_parquet(plays_path, columns=PLAY_COLUMNS)
        reduce_scoring_events(plays).to_parquet(events_file(season), index=False)
        manifest["files"][f"play_by_play_{season}.parquet (reduced, not kept)"] = entry
        log(f"season {season}: statistics and scoring events")

    (data_root() / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def reduce_scoring_events(plays):
    """Season counts of long touchdowns and pick-sixes per player (regular season)."""
    plays = plays[plays.season_type.eq("REG")]
    frames = []
    for stat, player_column, touchdown_column, yards in LONG_TOUCHDOWN_EVENTS:
        mask = plays[touchdown_column].eq(1) & plays.yards_gained.ge(yards)
        frames.append(_count(plays[mask], player_column, stat))
    pick_six = plays.interception.eq(1) & plays.return_touchdown.eq(1)
    frames.append(_count(plays[pick_six], "passer_player_id", "pick_sixes_thrown"))
    events = pd.concat(frames).groupby("player_id", as_index=False).sum()
    return events.reindex(columns=["player_id", *EVENT_STATS]).fillna(0)


def _count(rows, player_column, stat):
    counts = rows[player_column].dropna().value_counts()
    return pd.DataFrame({"player_id": counts.index, stat: counts.to_numpy()})


def _download(url, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".partial")
    with urlopen(url, timeout=120) as response, partial.open("wb") as handle:
        shutil.copyfileobj(response, handle)
    digest = hashlib.sha256(partial.read_bytes()).hexdigest()
    partial.replace(path)
    return {
        "url": url,
        "sha256": digest,
        "bytes": path.stat().st_size,
        "downloaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
