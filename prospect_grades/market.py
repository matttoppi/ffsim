"""Dated snapshots of dynasty market rankings and values (PG-008).

Old market data cannot be downloaded later, so each run saves the current
rankings under the run date. This module uses the standard library only, so
the daily job can run an installed copy that does not depend on a worktree:

    python3 market.py --env-file /path/to/.env

Each file is saved on its own: one failed source does not stop the others.
"""

import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen


FANTASYPROS_RANKINGS = "https://api.fantasypros.com/public/v2/json/nfl/{season}/consensus-rankings"
FANTASYCALC_VALUES = "https://api.fantasycalc.com/values/current"
FANTASYPROS_REQUEST_INTERVAL = 1.2  # Personal API limit: one request per second.


def market_dir():
    configured = os.environ.get("PROSPECT_GRADES_MARKET_DIR")
    return Path(configured) if configured else Path.home() / ".local" / "share" / "prospect_grades" / "market"


def market_requests(as_of):
    """(file name, source, URL, query) for one snapshot.

    The rankings season starts in March. Lists for the next season are
    requested too and are saved once FantasyPros publishes them.
    """
    season = as_of.year if as_of.month >= 3 else as_of.year - 1
    requests = []
    for ranking_season in (season, season + 1):
        for ranking_type in ("dynasty", "rookies"):
            for name, position in (("1qb", "ALL"), ("superflex", "OP")):
                requests.append((
                    f"fantasypros_{ranking_type}_{ranking_season}_{name}.json", "fantasypros",
                    FANTASYPROS_RANKINGS.format(season=ranking_season),
                    {"type": ranking_type, "scoring": "PPR", "position": position},
                ))
    for name, qbs, teams in (("1qb_10team", 1, 10), ("superflex_12team", 2, 12)):
        requests.append((
            f"fantasycalc_dynasty_{name}.json", "fantasycalc", FANTASYCALC_VALUES,
            {"isDynasty": "true", "numQbs": qbs, "numTeams": teams, "ppr": 1},
        ))
    return requests


def snapshot_market(as_of, api_key, fetch=None, log=print):
    """Save today's market files. Returns the names of sources that failed.

    A list that is empty is "not published" and is retried on the next run.
    Files already saved today are kept.
    """
    fetch = fetch or _fetch_json
    target = market_dir() / as_of.isoformat()
    target.mkdir(parents=True, exist_ok=True)
    manifest_path = target / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"files": {}}
    failures = []
    for file_name, source, url, query in market_requests(as_of):
        path = target / f"{file_name}.gz"
        if path.exists():
            continue
        try:
            document = fetch(source, url, query, api_key)
        except Exception as error:  # noqa: BLE001 - one source must not stop the others
            failures.append(file_name)
            log(f"failed {file_name}: {type(error).__name__}: {error}")
            continue
        finally:
            if source == "fantasypros":
                time.sleep(FANTASYPROS_REQUEST_INTERVAL)
        if not document or (isinstance(document, dict) and not document.get("players")):
            log(f"not published {file_name}")
            continue
        body = json.dumps(document, separators=(",", ":")).encode()
        path.write_bytes(gzip.compress(body, mtime=0))
        manifest["files"][path.name] = {
            "url": f"{url}?{urlencode(query)}",
            "sha256_uncompressed": hashlib.sha256(body).hexdigest(),
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source_last_updated": document.get("last_updated") if isinstance(document, dict) else None,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2))
        log(f"saved {path.name}")
    manifest_path.write_text(json.dumps(manifest, indent=2))
    return failures


def _fetch_json(source, url, query, api_key):
    headers = {"Accept": "application/json"}
    if source == "fantasypros":
        if not api_key:
            raise RuntimeError("FANTASYPROS_API_KEY is not set")
        headers["x-api-key"] = api_key
    with urlopen(Request(f"{url}?{urlencode(query)}", headers=headers), timeout=60) as response:
        return json.load(response)


def read_env_file(path, name):
    if path and Path(path).exists():
        for line in Path(path).read_text().splitlines():
            key, _, value = line.partition("=")
            if key.strip() == name and value.strip():
                return value.strip().strip("\"'")
    return os.environ.get(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Save a dated dynasty market snapshot.")
    parser.add_argument("--env-file", help="file with FANTASYPROS_API_KEY=...")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    print(f"== {datetime.now().isoformat(timespec='minutes')} -> {market_dir() / args.as_of.isoformat()}")
    failures = snapshot_market(args.as_of, read_env_file(args.env_file, "FANTASYPROS_API_KEY"))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
