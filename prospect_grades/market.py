"""Dated snapshots of dynasty market rankings and values (PG-008).

Old market data cannot be downloaded later, so each run saves the current
rankings under the run date. Snapshots live outside the repository and its
worktrees, because a worktree removal would delete them.
"""

import gzip
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from ffsim.paths import PROJECT_ROOT


FANTASYPROS_RANKINGS = "https://api.fantasypros.com/public/v2/json/nfl/{season}/consensus-rankings"
FANTASYCALC_VALUES = "https://api.fantasycalc.com/values/current"
FANTASYPROS_REQUEST_INTERVAL = 1.2  # Personal API limit: one request per second.


def market_dir():
    configured = os.environ.get("PROSPECT_GRADES_MARKET_DIR")
    return Path(configured) if configured else Path.home() / ".local" / "share" / "prospect_grades" / "market"


def market_requests(as_of):
    """(file name, source, URL, query, optional) for one snapshot.

    Only next season's rookie lists may be empty (not published yet).
    """
    season = as_of.year if as_of.month >= 3 else as_of.year - 1
    requests = [
        ("fantasypros_dynasty_1qb.json", "fantasypros", FANTASYPROS_RANKINGS.format(season=season),
         {"type": "dynasty", "scoring": "PPR", "position": "ALL"}, False),
        ("fantasypros_dynasty_superflex.json", "fantasypros", FANTASYPROS_RANKINGS.format(season=season),
         {"type": "dynasty", "scoring": "PPR", "position": "OP"}, False),
    ]
    for rookie_season in (season, season + 1):
        for name, position in (("1qb", "ALL"), ("superflex", "OP")):
            requests.append((
                f"fantasypros_rookies_{rookie_season}_{name}.json", "fantasypros",
                FANTASYPROS_RANKINGS.format(season=rookie_season),
                {"type": "rookies", "scoring": "PPR", "position": position},
                rookie_season > season,
            ))
    for name, qbs, teams in (("1qb_10team", 1, 10), ("superflex_12team", 2, 12)):
        requests.append((
            f"fantasycalc_dynasty_{name}.json", "fantasycalc", FANTASYCALC_VALUES,
            {"isDynasty": "true", "numQbs": qbs, "numTeams": teams, "ppr": 1},
            False,
        ))
    return requests


def snapshot_market(as_of, fetch=None, log=print):
    """Save today's market files; files already saved today are kept."""
    fetch = fetch or _fetch_json
    target = market_dir() / as_of.isoformat()
    target.mkdir(parents=True, exist_ok=True)
    manifest_path = target / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"files": {}}
    for file_name, source, url, query, optional in market_requests(as_of):
        path = target / f"{file_name}.gz"
        if path.exists():
            continue
        document = fetch(source, url, query)
        if source == "fantasypros":
            time.sleep(FANTASYPROS_REQUEST_INTERVAL)
            if not document.get("players"):
                if not optional:
                    raise RuntimeError(f"{file_name}: FantasyPros returned no rankings")
                log(f"skipped {file_name}: not published yet")
                continue
        body = json.dumps(document, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(body, mtime=0))
        manifest["files"][path.name] = {
            "url": f"{url}?{urlencode(query)}",
            "sha256_uncompressed": hashlib.sha256(body).hexdigest(),
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_last_updated": document.get("last_updated") if isinstance(document, dict) else None,
        }
        log(f"saved {path.name}")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return target


def _fetch_json(source, url, query):
    headers = {"Accept": "application/json"}
    if source == "fantasypros":
        headers["x-api-key"] = fantasypros_api_key()
    with urlopen(Request(f"{url}?{urlencode(query)}", headers=headers), timeout=60) as response:
        return json.load(response)


def fantasypros_api_key():
    key = os.environ.get("FANTASYPROS_API_KEY")
    if key:
        return key
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "FANTASYPROS_API_KEY" and value.strip():
                return value.strip().strip("\"'")
    raise RuntimeError("Set FANTASYPROS_API_KEY to snapshot FantasyPros rankings")
