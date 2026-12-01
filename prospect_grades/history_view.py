"""Past-classes page: as-issued grades, tiers, and outcomes (PG-014).

Self-contained HTML with the data embedded; nothing is fetched.
"""

import json

import pandas as pd

from prospect_grades.board_view import STYLE
from prospect_grades.grade_scale import TIERS


def render(graded, tier_table, formats, as_of):
    players = graded.sort_values(["draft_class", "grade"], ascending=[False, False])
    rows = [{
        "draft_class": int(row.draft_class),
        "name": row.player_name,
        "position": row.position,
        "format_id": row.format_id,
        "board_rank": None if pd.isna(row.espn_pre_draft_ranking) else int(row.espn_pre_draft_ranking),
        "pick": int(row.overall_pick),
        "grade": float(row.grade),
        "tier": row.tier,
        "p_starter": round(float(row.p_starter), 3),
        "p_elite": round(float(row.p_elite), 3),
        "outcome": (row.label_tier or "none") if not row.censored else "pending",
    } for row in players.itertuples(index=False)]
    data = {
        "as_of": as_of.isoformat(),
        "formats": formats,
        "players": rows,
        "tiers": tier_table.where(tier_table.notna(), None).to_dict("records"),
        "tier_floors": {name: round(4 * lowest, 2) for name, lowest in TIERS},
    }
    payload = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.replace("__STYLE__", STYLE).replace("__DATA__", payload)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Past prospect grades</title>
<style>
__STYLE__</style>
</head>
<body>
<main>
<header>
  <h1>Past prospect grades</h1>
  <div class="meta" id="meta"></div>
</header>
<section class="notes" aria-label="How to read this page">
  <ul>
    <li><strong>As issued</strong>: each class is graded by the pre-draft model fit only on classes whose results were known before that draft, with the ESPN pre-draft rank, college production, and age. No later information enters a grade.</li>
    <li><strong>Grade out of 4</strong>: the share of past drafted QB/RB/WR/TE (2014 on) in the same league with a lower score, times 4. The score is the starter chance plus the elite chance. 4.0 is above every past prospect.</li>
    <li><strong>Outcome</strong>: the player's tier from the best two of the first four NFL seasons in this league. "pending" means four seasons are not complete yet.</li>
    <li>Only drafted players are graded. Undrafted prospects have no record here.</li>
  </ul>
</section>
<div class="controls">
  <div class="segmented" role="group" aria-label="League" id="formats"></div>
  <div class="segmented" role="group" aria-label="Position" id="positions"></div>
  <label>Class <select id="class-select" aria-label="Draft class"></select></label>
</div>
<h2 style="font-size:15px;margin:20px 0 8px">Tiers and how past players in them turned out</h2>
<p class="meta" style="margin:0 0 8px">Classes with four complete seasons only (2014-2022). Predicted is the mean as-issued chance; observed is what happened.</p>
<div class="table-wrap" style="margin-bottom:24px">
<table class="tiers">
  <thead><tr><th class="left">Tier</th><th>Grade from</th><th>Players</th><th>Starter: predicted</th><th>Starter: observed</th><th>Elite: predicted</th><th>Elite: observed</th></tr></thead>
  <tbody id="tier-rows"></tbody>
</table>
</div>
<div class="table-wrap">
<table>
  <thead><tr>
    <th class="left">Class</th><th class="left">Player</th><th class="left">Pos</th><th>Rank</th><th>Pick</th>
    <th>Grade</th><th class="left">Tier</th><th>Starter</th><th>Elite</th><th class="left">Outcome</th>
  </tr></thead>
  <tbody id="rows"></tbody>
</table>
</div>
</main>
<script id="history-data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById("history-data").textContent);
const tierFloor = data.tier_floors;
const classes = [...new Set(data.players.map((p) => p.draft_class))].sort((a, b) => b - a);
const state = { format: data.formats[0].format_id, position: "All", draftClass: String(classes[0]) };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pct = (p) => p == null ? "–" : p === 0 ? "0%" : (p < 0.005 ? "<1%" : Math.round(p * 100) + "%");
document.getElementById("meta").textContent = `${data.players.length / data.formats.length} drafted QB/RB/WR/TE, classes ${classes[classes.length - 1]}-${classes[0]} · built ${data.as_of}`;

function segmented(id, items, key) {
  const root = document.getElementById(id);
  root.innerHTML = items.map(([value, label]) =>
    `<button type="button" data-value="${esc(value)}" aria-pressed="${state[key] === value}">${esc(label)}</button>`).join("");
  root.onclick = (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    state[key] = button.dataset.value;
    root.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.value === state[key]));
    draw();
  };
}
segmented("formats", data.formats.map((f) => [f.format_id, f.league_name]), "format");
segmented("positions", ["All", "QB", "RB", "WR", "TE"].map((p) => [p, p]), "position");
const select = document.getElementById("class-select");
select.innerHTML = ["All", ...classes].map((c) => `<option value="${c}" ${String(c) === state.draftClass ? "selected" : ""}>${c}</option>`).join("");
select.onchange = () => { state.draftClass = select.value; draw(); };

function draw() {
  document.getElementById("tier-rows").innerHTML = data.tiers.filter((t) => t.format_id === state.format).map((t) => `
    <tr><td class="left"><span class="badge-tier grade-tier-${esc(t.tier)}">${esc(t.tier)}</span></td><td>${tierFloor[t.tier].toFixed(2)}</td><td>${t.players}</td>
    <td>${pct(t.predicted_starter)}</td><td>${pct(t.starter_rate)}</td><td>${pct(t.predicted_elite)}</td><td>${pct(t.elite_rate)}</td></tr>`).join("");
  document.getElementById("rows").innerHTML = data.players.filter((p) =>
    p.format_id === state.format && (state.position === "All" || p.position === state.position)
    && (state.draftClass === "All" || String(p.draft_class) === state.draftClass)).map((p) => `
    <tr class="row"><td class="left">${p.draft_class}</td><td class="left">${esc(p.name)}</td><td class="left">${esc(p.position)}</td>
    <td>${p.board_rank ?? "–"}</td><td>${p.pick}</td><td class="headline">${p.grade.toFixed(1)}</td>
    <td class="left"><span class="badge-tier grade-tier-${esc(p.tier)}">${esc(p.tier)}</span></td>
    <td>${pct(p.p_starter)}</td><td>${pct(p.p_elite)}</td><td class="left tier-${esc(p.outcome)}">${esc(p.outcome)}</td></tr>`).join("");
}
draw();
</script>
</body>
</html>
"""
