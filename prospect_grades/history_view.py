"""Past-classes page: as-issued league-free grades, tiers, and outcomes (PG-015).

Self-contained HTML with the data embedded; nothing is fetched. All classes
are in one list that sorts by any column.
"""

import json

import pandas as pd

from prospect_grades.board_view import STYLE


def outcome_label(row):
    """Final tier, or the tier so far for a career with fewer than four complete seasons.

    With two or more complete seasons the tier so far follows the same rule (second-best
    season); with one it is that season's tier. Only complete careers train the model.
    """
    if not row.censored:
        return row.outcome_tier
    seasons = int(row.seasons_complete)
    if seasons == 0:
        return "pending"
    tier = row.outcome_tier if seasons >= 2 else row.best_tier
    return f"{tier} so far ({seasons} of 4)"


def render(graded, tier_table, as_of):
    players = graded.sort_values("grade", ascending=False)
    rows = [{
        "draft_class": int(row.draft_class),
        "name": row.player_name,
        "position": row.position,
        "board_rank": None if pd.isna(row.espn_pre_draft_ranking) else int(row.espn_pre_draft_ranking),
        "pick": int(row.overall_pick),
        "scout_grade": round(float(row.scout_grade), 2),
        "adjustment": round(float(row.grade - row.scout_grade), 2),
        "grade": round(float(row.grade), 2),
        "grade_unrounded": float(row.grade),
        "tier": row.tier,
        "p_starter": round(float(row.p_starter), 3),
        "p_elite": round(float(row.p_elite), 3),
        "outcome": outcome_label(row),
        "outcome_value": round(float(row.y), 2),
        "censored": bool(row.censored),
    } for row in players.itertuples(index=False)]
    data = {
        "as_of": as_of.isoformat(),
        "players": rows,
        "tiers": tier_table.astype(object).where(tier_table.notna(), None).to_dict("records"),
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
__STYLE__
th.sortable { cursor: pointer; user-select: none; }
th.sortable:hover { color: var(--text); }
th[aria-sort="ascending"]::after { content: " ▲"; }
th[aria-sort="descending"]::after { content: " ▼"; }
</style>
</head>
<body>
<main>
<header>
  <h1>Past prospect grades</h1>
  <div class="meta" id="meta"></div>
</header>
<section class="notes" aria-label="How to read this page">
  <ul>
    <li><strong>As issued</strong>: each class is graded by the model fit only on classes whose results were known before that draft. No later information enters a grade.</li>
    <li><strong>Scout</strong> is the grade from ESPN's pre-draft rank alone. <strong>College</strong> is how much college production and age moved it. <strong>Grade</strong> is the result, out of 4, against the best prospects at the same position.</li>
    <li><strong>Outcome</strong>: the tier of the player's second-best season in NFL years 1-4, against his position (12 teams: elite = top 6 QB/TE or top 12 RB/WR; starter = top 12 or 24; contributor = top 18 or 36). Value is the mean of the best two seasons (1.00 = elite line). For a career with fewer than four complete seasons, the page shows the tier so far, for example "elite so far (2 of 4)"; "pending" means no complete season yet. Only complete careers train the model and count in the tier table.</li>
    <li>Only drafted players are graded. These classes were also used to choose the method, so the tier results are a description, not a proof.</li>
  </ul>
</section>
<div class="controls">
  <div class="segmented" role="group" aria-label="Position" id="positions"></div>
  <label>Class <select id="class-select" aria-label="Draft class"></select></label>
  <label>Tier <select id="tier-select" aria-label="Tier"></select></label>
</div>
<h2 style="font-size:15px;margin:20px 0 8px">Tiers and how past players in them turned out</h2>
<p class="meta" style="margin:0 0 8px">Classes with four complete seasons only. Predicted is the mean chance the model gave; observed is what happened.</p>
<div class="table-wrap" style="margin-bottom:24px">
<table class="tiers">
  <thead><tr><th class="left">Tier</th><th>Grade from</th><th>Players</th><th>Starter: predicted</th><th>Starter: observed</th><th>Elite: predicted</th><th>Elite: observed</th></tr></thead>
  <tbody id="tier-rows"></tbody>
</table>
</div>
<p class="meta" id="count"></p>
<div class="table-wrap">
<table>
  <thead><tr id="head"></tr></thead>
  <tbody id="rows"></tbody>
</table>
</div>
</main>
<script id="history-data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById("history-data").textContent);
const classes = [...new Set(data.players.map((p) => p.draft_class))].sort((a, b) => b - a);
const tierNames = data.tiers.map((t) => t.tier);
const state = { position: "All", draftClass: "All", tier: "All", sort: "grade_unrounded", descending: true };
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pct = (p) => p == null ? "–" : p === 0 ? "0%" : (p < 0.005 ? "<1%" : Math.round(p * 100) + "%");
const signed = (v) => (v > 0 ? "+" : "") + v.toFixed(2);
const columns = [
  ["draft_class", "Class", "left"], ["name", "Player", "left"], ["position", "Pos", "left"], ["board_rank", "Rank", ""],
  ["pick", "Pick", ""], ["scout_grade", "Scout", ""], ["adjustment", "College", ""], ["grade_unrounded", "Grade", ""],
  ["tier", "Tier", "left"], ["p_starter", "Starter", ""], ["p_elite", "Elite", ""], ["outcome", "Outcome", "left"],
  ["outcome_value", "Value", ""],
];
document.getElementById("meta").textContent = `${data.players.length} drafted QB/RB/WR/TE, classes ${classes[classes.length - 1]}-${classes[0]} · built ${data.as_of}`;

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
segmented("positions", ["All", "QB", "RB", "WR", "TE"].map((p) => [p, p]), "position");
function selectBox(id, values, key) {
  const select = document.getElementById(id);
  select.innerHTML = ["All", ...values].map((v) => `<option value="${esc(v)}">${esc(v)}</option>`).join("");
  select.onchange = () => { state[key] = select.value; draw(); };
}
selectBox("class-select", classes, "draftClass");
selectBox("tier-select", tierNames, "tier");

document.getElementById("tier-rows").innerHTML = data.tiers.map((t) => `
  <tr><td class="left"><span class="badge-tier grade-tier-${esc(t.tier)}">${esc(t.tier)}</span></td><td>${t.lowest_grade == null ? "–" : t.lowest_grade.toFixed(2)}</td><td>${t.players}</td>
  <td>${pct(t.predicted_starter)}</td><td>${pct(t.starter_rate)}</td><td>${pct(t.predicted_elite)}</td><td>${pct(t.elite_rate)}</td></tr>`).join("");

function head() {
  document.getElementById("head").innerHTML = columns.map(([key, label, align]) => {
    const sort = state.sort === key ? (state.descending ? "descending" : "ascending") : "none";
    return `<th class="sortable ${align}" data-key="${key}" aria-sort="${sort}" tabindex="0">${label}</th>`;
  }).join("");
}
function sortBy(key) {
  if (state.sort === key) state.descending = !state.descending;
  else { state.sort = key; state.descending = !["name", "position", "board_rank", "pick", "tier", "outcome"].includes(key); }
  draw();
}
document.getElementById("head").addEventListener("click", (event) => { const th = event.target.closest("th"); if (th) sortBy(th.dataset.key); });
document.getElementById("head").addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); const th = event.target.closest("th"); if (th) sortBy(th.dataset.key); }
});

const tierOrder = Object.fromEntries(tierNames.map((t, i) => [t, i]));
const outcomeOrder = { elite: 0, starter: 1, contributor: 2, none: 3, pending: 4 };
const outcomeRank = (o) => outcomeOrder[o.split(" ")[0]] + (o.includes("so far") ? 0.5 : 0);
function value(p, key) {
  if (key === "tier") return tierOrder[p.tier];
  if (key === "outcome") return outcomeRank(p.outcome);
  return p[key];
}

function draw() {
  head();
  const rows = data.players.filter((p) =>
    (state.position === "All" || p.position === state.position)
    && (state.draftClass === "All" || String(p.draft_class) === state.draftClass)
    && (state.tier === "All" || p.tier === state.tier));
  rows.sort((a, b) => {
    const x = value(a, state.sort), y = value(b, state.sort);
    if (x == null && y == null) return 0;
    if (x == null) return 1;
    if (y == null) return -1;
    const order = typeof x === "string" ? x.localeCompare(y) : x - y;
    return state.descending ? -order : order;
  });
  document.getElementById("count").textContent = `${rows.length} players`;
  document.getElementById("rows").innerHTML = rows.map((p) => `
    <tr class="row"><td class="left">${p.draft_class}</td><td class="left">${esc(p.name)}</td><td class="left">${esc(p.position)}</td>
    <td>${p.board_rank ?? "–"}</td><td>${p.pick}</td><td>${p.scout_grade.toFixed(2)}</td><td>${signed(p.adjustment)}</td>
    <td class="headline">${p.grade.toFixed(2)}</td>
    <td class="left"><span class="badge-tier grade-tier-${esc(p.tier)}">${esc(p.tier)}</span></td>
    <td>${pct(p.p_starter)}</td><td>${pct(p.p_elite)}</td><td class="left tier-${esc(p.outcome.split(" ")[0])}">${esc(p.outcome)}</td>
    <td>${p.censored ? "–" : p.outcome_value.toFixed(2)}</td></tr>`).join("");
}
draw();
</script>
</body>
</html>
"""
