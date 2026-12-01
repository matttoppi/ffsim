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
ESPN_DRAFT_ATHLETES = "https://sports.core.api.espn.com/v2/sports/football/leagues/nfl/seasons/{year}/draft/athletes"
ESPN_POSITION_IDS = {"QB": 8, "RB": 9, "WR": 1, "TE": 7}
ESPN_REQUEST_INTERVAL = 0.1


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


def next_draft_year(as_of):
    """The NFL draft is in late April; from May the next draft is a year later."""
    return as_of.year if as_of.month < 5 else as_of.year + 1


def snapshot_draft_prospects(as_of, fetch=None, log=print):
    """Save ESPN's current draft prospect ranking (QB, RB, WR, TE) for the next draft (PG-012).

    ESPN's draft API is public but undocumented, so a failure is logged and
    retried at the next run like any other source. Returns the failed names.
    """
    fetch = fetch or _get_json
    year = next_draft_year(as_of)
    file_name = f"espn_draft_prospects_{year}.json"
    target = market_dir() / as_of.isoformat()
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{file_name}.gz"
    if path.exists():
        return []
    try:
        prospects = _espn_prospects(year, fetch)
    except Exception as error:  # noqa: BLE001 - the market files must still be saved
        log(f"failed {file_name}: {type(error).__name__}: {error}")
        return [file_name]
    if not prospects:
        log(f"not published {file_name}")
        return []
    document = {"draft_year": year, "source": "espn_draft_api", "prospects": prospects}
    body = json.dumps(document, separators=(",", ":")).encode()
    path.write_bytes(gzip.compress(body, mtime=0))
    manifest_path = target / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"files": {}}
    manifest["files"][path.name] = {
        "url": ESPN_DRAFT_ATHLETES.format(year=year),
        "sha256_uncompressed": hashlib.sha256(body).hexdigest(),
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_last_updated": None,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2))
    log(f"saved {path.name} ({len(prospects)} prospects)")
    return []


def _espn_prospects(year, fetch):
    colleges, prospects = {}, []
    for position, position_id in ESPN_POSITION_IDS.items():
        listing = fetch(ESPN_DRAFT_ATHLETES.format(year=year), {"limit": 1000, "position": position_id})
        for item in listing.get("items", []):
            athlete = fetch(item["$ref"], {})
            attributes = {a.get("name"): a.get("value") for a in athlete.get("attributes", [])}
            college_ref = (athlete.get("college") or {}).get("$ref")
            if college_ref and college_ref not in colleges:
                colleges[college_ref] = fetch(college_ref, {}).get("name")
            prospects.append({
                "espn_draft_id": str(athlete.get("id")),
                "college_athlete_id": _last_id((athlete.get("athlete") or {}).get("$ref")),
                "name": athlete.get("displayName"),
                "position": position,
                "overall_rank": _positive(attributes.get("overall")),
                "position_rank": _positive(attributes.get("rank")),
                "grade": _positive(attributes.get("grade")),
                "height_in": athlete.get("height"),
                "weight_lb": athlete.get("weight"),
                "college_id": _last_id(college_ref),
                "college": colleges.get(college_ref),
            })
    return prospects


def _last_id(ref):
    return ref.split("?")[0].rstrip("/").rsplit("/", 1)[-1] if ref else None


def _positive(value):
    return value if isinstance(value, (int, float)) and value > 0 else None


def _get_json(url, query, attempts=3):
    """GET with retries: one failed request among hundreds must not lose the day's file."""
    separator = "&" if "?" in url else "?"
    full_url = f"{url}{separator}{urlencode(query)}" if query else url
    for attempt in range(attempts):
        time.sleep(ESPN_REQUEST_INTERVAL if attempt == 0 else 2.0 * attempt)
        try:
            with urlopen(Request(full_url, headers={"Accept": "application/json"}), timeout=60) as response:
                return json.load(response)
        except OSError:
            if attempt == attempts - 1:
                raise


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
    failures += snapshot_draft_prospects(args.as_of)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
