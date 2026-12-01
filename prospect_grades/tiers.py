"""Season tiers from league-wide starting slots (PG-004)."""

import math

import pandas as pd

from prospect_grades.formats import DEDICATED_SLOTS, FLEX_SLOTS, SKILL_POSITIONS


MIN_GAMES = 8
TIER_RANK = {"none": 0, "contributor": 1, "starter": 2, "elite": 3}


def starters_by_position(ppg_by_position, league_format):
    """Fill every team's starting skill slots league-wide by points per game.

    ppg_by_position maps position -> points-per-game values of qualifying seasons.
    Returns position -> number of starters.
    """
    ordered = {p: sorted(ppg_by_position.get(p, ()), reverse=True) for p in SKILL_POSITIONS}
    taken = dict.fromkeys(SKILL_POSITIONS, 0)
    counts = league_format.slot_counts()
    teams = league_format.teams

    for slot, position in DEDICATED_SLOTS.items():
        taken[position] = min(len(ordered[position]), teams * counts.get(slot, 0))
    for slot, eligible in FLEX_SLOTS.items():
        for _ in range(teams * counts.get(slot, 0)):
            available = [p for p in eligible if taken[p] < len(ordered[p])]
            if not available:
                break
            best = max(available, key=lambda p: ordered[p][taken[p]])
            taken[best] += 1
    return taken


def elite_cutoffs(league_format):
    counts = league_format.slot_counts()
    return {
        position: math.ceil(league_format.teams * counts.get(slot, 0) / 2)
        for slot, position in DEDICATED_SLOTS.items()
    }


def assign_season_tiers(scored, league_format):
    """Add rank, tier, replacement, and value to one format's scored seasons."""
    frames = []
    elite = elite_cutoffs(league_format)
    for season, group in scored.groupby("season"):
        qualified = group[group.games >= MIN_GAMES].copy()
        starters = starters_by_position(
            {p: rows.ppg.tolist() for p, rows in qualified.groupby("position")}, league_format
        )
        qualified["rank"] = (
            qualified.sort_values(["ppg", "points"], ascending=False)
            .groupby("position").cumcount().add(1)
            .reindex(qualified.index)
        )
        replacement = {}
        for position, rows in qualified.groupby("position"):
            ranked = rows.sort_values("rank").ppg.to_numpy()
            replacement[position] = ranked[min(starters[position], len(ranked)) - 1] if starters[position] else ranked[0]
        qualified["starters"] = qualified.position.map(starters)
        qualified["replacement_ppg"] = qualified.position.map(replacement)
        qualified["tier"] = [
            _tier(rank, starters[position], elite[position])
            for rank, position in zip(qualified["rank"], qualified.position)
        ]
        qualified["value"] = (qualified.ppg - qualified.replacement_ppg).clip(lower=0)
        unqualified = group[group.games < MIN_GAMES].assign(tier="none", value=0.0)
        frames.extend([qualified, unqualified])
    return pd.concat(frames, ignore_index=True)


def _tier(rank, starters, elite):
    if rank <= elite:
        return "elite"
    if rank <= starters:
        return "starter"
    if rank <= math.ceil(1.5 * starters):
        return "contributor"
    return "none"
