"""Check the projected pick range model (PG-012).

1. Leave-one-class-out: share of drafted skill players whose actual pick is
   inside the 80% drafted-only interval.
2. Drafted share by rank band: the model against ESPN's full prospect lists
   (drafted and undrafted) for the given classes. The lists are saved once in
   the data root (`raw/espn_draft/<year>.json`).
3. Same quantity: ESPN's current `overall` rank against CollegeFootballData
   `preDraftRanking`, joined on the ESPN draft-athlete identifier.

    PYTHONPATH=. python tools/prospect_pick_range_check.py 2025 2026
"""

import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from prospect_grades import market, pick_range
from prospect_grades.college_sources import load
from prospect_grades.paths import derived_dir, raw_dir


def espn_class(year):
    path = raw_dir() / "espn_draft" / f"{year}.json"
    if path.exists():
        return pd.DataFrame(json.loads(path.read_text()))
    listing = market._get_json(market.ESPN_DRAFT_ATHLETES.format(year=year), {"limit": 1000})
    refs = [item["$ref"] for item in listing["items"]]
    if listing.get("pageCount", 1) > 1:
        raise SystemExit(f"{year}: more than one page of prospects")

    def one(ref):
        athlete = market._get_json(ref, {})
        attributes = {a.get("name"): a.get("value") for a in athlete.get("attributes", [])}
        return {"id": str(athlete["id"]), "name": athlete.get("displayName"),
                "position": (athlete.get("position") or {}).get("abbreviation"),
                "overall_rank": market._positive(attributes.get("overall"))}

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(one, refs))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows))
    return pd.DataFrame(rows)


def main(years):
    inputs = pd.read_parquet(derived_dir() / "inputs.parquet")
    pairs = pick_range.calibration_pairs(inputs)
    model = pick_range.PickRangeModel().fit(pairs)
    coverage = pick_range.leave_one_class_out(pairs)
    print(coverage.to_string(index=False))
    print(f"80% interval, leave-one-class-out: {np.average(coverage.inside_share, weights=coverage.players):.3f} inside")
    for year in years:
        espn = espn_class(year)
        picks = pd.DataFrame(load(f"draft_picks_{year}.json"))
        picks["id"] = picks.nflAthleteId.astype(str)
        joined = picks.merge(espn, on="id")
        both = joined[joined.overall_rank.notna() & joined.preDraftRanking.notna()]
        print(f"{year}: {len(joined)}/{len(picks)} picks joined; ESPN overall equals preDraftRanking for "
              f"{(both.overall_rank == both.preDraftRanking).mean():.3f} of {len(both)}")
        skill = espn[espn.position.isin(pick_range.POSITIONS) & espn.overall_rank.between(1, 400)].copy()
        skill["drafted"] = skill.id.isin(set(picks.id))
        skill["predicted"] = [float(model.p_drafted(p, r)[0]) for p, r in zip(skill.position, skill.overall_rank)]
        skill["band"] = pd.cut(skill.overall_rank, [0, 100, 150, 200, 250, 300, 400])
        print(skill.groupby("band", observed=True)[["drafted", "predicted"]].mean().round(2).to_string())


if __name__ == "__main__":
    main([int(year) for year in sys.argv[1:]] or [2025, 2026])
