import json
from dataclasses import dataclass

from prospect_grades.paths import FORMATS_FILE


SKILL_POSITIONS = ("QB", "RB", "WR", "TE")
DEDICATED_SLOTS = {position: position for position in SKILL_POSITIONS}
# Most restrictive first; SUPER_FLEX fills last (PG-004).
FLEX_SLOTS = {
    "REC_FLEX": ("WR", "TE"),
    "WRRB_FLEX": ("WR", "RB"),
    "FLEX": ("RB", "WR", "TE"),
    "SUPER_FLEX": SKILL_POSITIONS,
}
NON_SKILL_SLOTS = {"K", "DEF", "BN", "IR", "TAXI", "DL", "LB", "DB", "IDP_FLEX"}


@dataclass(frozen=True)
class LeagueFormat:
    format_id: str
    league_name: str
    teams: int
    roster_positions: tuple
    scoring_settings: dict

    def slot_counts(self):
        """Starting skill slots per slot type for one team."""
        counts = {}
        for slot in self.roster_positions:
            if slot in NON_SKILL_SLOTS:
                continue
            if slot not in DEDICATED_SLOTS and slot not in FLEX_SLOTS:
                raise ValueError(f"{self.format_id}: unknown roster slot {slot}")
            counts[slot] = counts.get(slot, 0) + 1
        return counts


def load_formats(path=FORMATS_FILE):
    document = json.loads(path.read_text())
    return [
        LeagueFormat(
            format_id=item["format_id"],
            league_name=item["league_name"],
            teams=int(item["teams"]),
            roster_positions=tuple(item["roster_positions"]),
            scoring_settings=dict(item["scoring_settings"]),
        )
        for item in document["formats"]
    ]
