"""College data downloads (PG-009).

CollegeFootballData (free tier: 1,000 calls a month) gives draft records,
team identifiers, recruiting ratings, and team strength (SP+ and SRS). Each response is cached as JSON and
is never downloaded twice; the terms allow private caching and model
training, not raw redistribution. ESPN college player box scores
(sportsdataverse, CC BY 4.0) give player production for every season.
"""

import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from prospect_grades.credentials import env_value
from prospect_grades.paths import raw_dir
from prospect_grades.sources import FIRST_SEASON


CFBD_API = "https://api.collegefootballdata.com"
ESPN_BOX_URL = "https://github.com/sportsdataverse/sportsdataverse-data/releases/download/espn_cfb_player_box/player_box_{season}.parquet"
LAST_COLLEGE_SEASON = 2025
FIRST_COLLEGE_SEASON = 2004
FIRST_RECRUITING_CLASS = 2000
PLAYER_CATEGORIES = ("passing", "rushing", "receiving")


def cfbd_dir():
    return raw_dir() / "cfbd"


def espn_box_file(season):
    return raw_dir() / "espn_box" / f"player_box_{season}.parquet"


def download_espn_box(log=print):
    for season in range(FIRST_COLLEGE_SEASON, LAST_COLLEGE_SEASON + 1):
        path = espn_box_file(season)
        if path.exists():
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        with urlopen(ESPN_BOX_URL.format(season=season), timeout=120) as response:
            partial.write_bytes(response.read())
        partial.replace(path)
        log(f"ESPN box scores {season}")


def requests_for(last_draft_class):
    """(file name, endpoint, query) for every CollegeFootballData input."""
    requests = []
    for year in range(FIRST_SEASON, last_draft_class + 1):
        requests.append((f"draft_picks_{year}.json", "/draft/picks", {"year": year}))
    for season in range(FIRST_COLLEGE_SEASON, last_draft_class):
        requests.append((f"team_season_{season}.json", "/stats/season", {"year": season}))
        for category in PLAYER_CATEGORIES:
            requests.append((f"player_season_{season}_{category}.json", "/stats/player/season",
                             {"year": season, "category": category}))
    for season in range(FIRST_COLLEGE_SEASON, last_draft_class):
        for rating in ("sp", "srs"):
            requests.append((f"ratings_{rating}_{season}.json", f"/ratings/{rating}", {"year": season}))
    requests.append(("teams.json", "/teams", {}))
    for year in range(FIRST_RECRUITING_CLASS, last_draft_class - 2):
        for classification in ("HighSchool", "JUCO"):
            requests.append((f"recruits_{year}_{classification}.json", "/recruiting/players",
                             {"year": year, "classification": classification}))
    return requests


def download(last_draft_class, log=print):
    cfbd_dir().mkdir(parents=True, exist_ok=True)
    calls = 0
    for file_name, endpoint, query in requests_for(last_draft_class):
        path = cfbd_dir() / file_name
        if path.exists():
            continue
        request = Request(
            f"{CFBD_API}{endpoint}?{urlencode(query)}",
            headers={"Authorization": f"Bearer {env_value('CFBD_API_KEY')}", "Accept": "application/json"},
        )
        with urlopen(request, timeout=120) as response:
            document = json.load(response)
        path.write_text(json.dumps(document))
        calls += 1
        time.sleep(0.2)
    log(f"CollegeFootballData: {calls} calls")
    return calls


def load(file_name):
    return json.loads((cfbd_dir() / file_name).read_text())
