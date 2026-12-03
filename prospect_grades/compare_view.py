"""Class comparison page: the current board against past players at each position.

Past players carry grades on one common scale (`history.common_scale_grades`:
each class graded by the model fit on every other class with a known outcome)
and their NFL outcome. Each current prospect gets its
percentile among past grades at its position, the outcomes of past players
with a similar grade, and the past players with the closest grades.
Self-contained HTML; nothing is fetched.
"""

import json

import numpy as np
import pandas as pd

from prospect_grades.board_view import STYLE
from prospect_grades.history_view import outcome_label
from prospect_grades.value_model import GRADE_TIERS


POSITIONS = ("QB", "RB", "WR", "TE")
NEIGHBOUR_WINDOW = 0.15  # grade points on each side
MIN_NEIGHBOURS = 8
CLOSEST_COUNT = 6


def similar_grade_outcomes(grade, mature):
    """Outcomes of mature past players within the grade window (widened to the nearest MIN_NEIGHBOURS)."""
    distance = (mature.grade - grade).abs()
    group = mature[distance <= NEIGHBOUR_WINDOW]
    if len(group) < MIN_NEIGHBOURS:
        group = mature.loc[distance.nsmallest(MIN_NEIGHBOURS).index]
    tiers = group.outcome_tier
    return {
        "players": int(len(group)),
        "grade_low": round(float(group.grade.min()), 2),
        "grade_high": round(float(group.grade.max()), 2),
        "starter_rate": round(float(tiers.isin(["starter", "elite"]).mean()), 3),
        "elite_rate": round(float(tiers.eq("elite").mean()), 3),
    }


def closest_past_players(grade, mature, count=CLOSEST_COUNT):
    """The past players with complete careers whose grades are nearest, nearest first."""
    nearest = mature.loc[(mature.grade - grade).abs().sort_values(kind="stable").index[:count]]
    return [{
        "name": row.player_name,
        "draft_class": int(row.draft_class),
        "grade": round(float(row.grade), 2),
        "outcome": row.outcome,
        "hit": row.outcome_tier in ("starter", "elite"),
    } for row in nearest.itertuples(index=False)]


def comparison_data(document, past):
    """Current prospects and past players by position, with percentiles and similar-grade outcomes."""
    past = past.assign(outcome=[outcome_label(row) for row in past.itertuples(index=False)])
    draft_year = document["board"]["draft_year"]
    positions = {}
    for position in POSITIONS:
        group = past[past.position.eq(position)]
        mature = group[~group.censored]
        grades = np.sort(group.grade.to_numpy())
        prospects = []
        for prospect in document["prospects"]:
            if prospect["position"] != position:
                continue
            grade = prospect["grade"]["grade_unrounded"]
            prospects.append({
                "name": prospect["name"],
                "college": prospect.get("college"),
                "board_rank": prospect["board_rank"],
                "grade": round(grade, 2),
                "tier": prospect["grade"]["tier"],
                "percentile": round(float(np.searchsorted(grades, grade, side="left") / len(grades)), 3) if len(grades) else None,
                "similar": similar_grade_outcomes(grade, mature) if len(mature) else None,
                "closest": closest_past_players(grade, mature),
            })
        positions[position] = {
            "prospects": sorted(prospects, key=lambda p: -p["grade"]),
            "past": [{
                "draft_class": int(row.draft_class),
                "name": row.player_name,
                "board_rank": None if pd.isna(row.espn_pre_draft_ranking) else int(row.espn_pre_draft_ranking),
                "pick": int(row.overall_pick),
                "grade": round(float(row.grade), 2),
                "tier": row.tier,
                "outcome": row.outcome,
                "hit": None if row.censored and row.outcome == "pending" else bool(row.outcome.split(" ")[0] in ("starter", "elite")),
            } for row in group.sort_values("grade", ascending=False).itertuples(index=False)],
            "past_classes": f"{int(group.draft_class.min())}-{int(group.draft_class.max())}" if len(group) else "",
        }
    return {
        "draft_year": draft_year,
        "as_of": document["board"]["as_of"],
        "tiers": [{"tier": name, "lowest": None if np.isinf(lowest) else lowest} for name, lowest in GRADE_TIERS],
        "positions": positions,
    }


def render(document, past):
    data = json.dumps(comparison_data(document, past), separators=(",", ":")).replace("</", "<\\/")
    return TEMPLATE.replace("__STYLE__", STYLE).replace("__DATA__", data)


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Class comparison</title>
<style>
__STYLE__
:root { --dot-past: #9e9d97; --dot-now: #0f7b5f; }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) { --dot-past: #77766f; --dot-now: #3fb08a; } }
:root[data-theme="dark"] { --dot-past: #77766f; --dot-now: #3fb08a; }
.chart-wrap { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px 12px 8px; margin: 12px 0 20px; position: relative; }
.chart-wrap svg { display: block; width: 100%; height: auto; overflow: visible; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 12px; color: var(--muted); margin: 0 0 6px; }
.legend span { display: inline-flex; align-items: center; gap: 6px; }
.legend svg { width: 12px; height: 12px; }
.tooltip { position: absolute; pointer-events: none; background: var(--text); color: var(--bg); font-size: 12px; padding: 6px 8px; border-radius: 6px; white-space: nowrap; opacity: 0; transform: translate(-50%, calc(-100% - 10px)); }
.tooltip.show { opacity: 1; }
tr.now td { background: var(--accent-soft); }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; margin: 12px 0 20px; }
.card { background: var(--surface); border: 1px solid var(--line); border-radius: 10px; padding: 12px 14px; }
.card h3 { margin: 0; font-size: 15px; }
.card .line { display: flex; justify-content: space-between; gap: 8px; font-size: 13px; margin-top: 6px; font-variant-numeric: tabular-nums; }
.card .line span:first-child { color: var(--muted); }
h2 { font-size: 16px; margin: 24px 0 4px; }
nav.pages { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; margin-top: 6px; }
nav.pages a { color: var(--accent); text-decoration: none; }
nav.pages a:hover { text-decoration: underline; }
.comps { margin-top: 10px; border-top: 1px solid var(--line); padding-top: 8px; }
.comps .meta { margin-bottom: 4px; }
.comps ol { list-style: none; margin: 0; padding: 0; display: grid; gap: 3px; font-size: 13px; }
.comps li { display: flex; justify-content: space-between; gap: 8px; font-variant-numeric: tabular-nums; }
.comps li .who { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.comps li .how { white-space: nowrap; }
button.more { margin-top: 10px; font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 7px 12px; min-height: 36px; cursor: pointer; }
</style>
</head>
<body>
<main>
<header>
  <h1 id="title"></h1>
  <div class="meta" id="meta"></div>
  <nav class="pages" aria-label="Other pages"><a href="board.html">Full board with projected picks</a><a href="past.html">Past classes with grades as issued</a></nav>
</header>
<section class="notes" aria-label="How to read this page">
  <ul>
    <li>Each dot is one drafted player. All grades are on one scale: each past class is graded by the model fit on every other class with a known outcome (never on itself), and recent classes and the current class by the model fit on all of them. The past-classes page shows the grades as issued before each draft instead, which drift in scale from class to class.</li>
    <li>A filled past dot became an NFL starter or better (by the tier of his second-best season in years 1-4, or so far for recent classes). A hollow dot did not. Hover or tap a dot for the player.</li>
    <li><strong>Past percentile</strong>: the share of past players at the position with a lower grade. <strong>Similar past grades</strong>: how past players with a grade within 0.15 turned out (complete careers only). <strong>Closest past grades</strong>: the past players at the position whose grades are nearest, with how each turned out (complete careers only).</li>
    <li class="caution">The current list holds only the prospects that ESPN has ranked so far. It grows until the draft.</li>
  </ul>
</section>
<div class="controls"><div class="segmented" role="group" aria-label="Position" id="positions"></div></div>
<h2 id="cards-title"></h2>
<div class="cards" id="cards"></div>
<h2>Grades by class</h2>
<div class="chart-wrap" id="chart-wrap">
  <div class="legend" id="legend"></div>
  <svg id="chart" role="img"></svg>
  <div class="tooltip" id="tooltip" role="status"></div>
</div>
<h2>All players by grade</h2>
<p class="meta" id="list-meta"></p>
<div class="table-wrap">
<table>
  <thead><tr><th>#</th><th class="left">Class</th><th class="left">Player</th><th>ESPN rank</th><th>Pick</th><th>Grade</th><th class="left">Tier</th><th class="left">Outcome</th></tr></thead>
  <tbody id="rows"></tbody>
</table>
</div>
<button type="button" class="more" id="more"></button>
</main>
<script id="compare-data" type="application/json">__DATA__</script>
<script>
const data = JSON.parse(document.getElementById("compare-data").textContent);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pct = (p) => p == null ? "–" : Math.round(p * 100) + "%";
const state = { position: "WR", showAll: false };
document.getElementById("title").textContent = `${data.draft_year} class against past players`;
document.getElementById("meta").textContent = `Board as of ${data.as_of}`;

const root = document.getElementById("positions");
root.innerHTML = ["QB", "RB", "WR", "TE"].map((p) => `<button type="button" data-value="${p}" aria-pressed="${p === state.position}">${p}</button>`).join("");
root.onclick = (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  state.position = button.dataset.value; state.showAll = false;
  root.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.value === state.position));
  draw();
};

function cards(pos) {
  document.getElementById("cards-title").textContent = `${data.draft_year} ${state.position} prospects (${pos.prospects.length})`;
  document.getElementById("cards").innerHTML = pos.prospects.length ? pos.prospects.map((p) => {
    const s = p.similar;
    return `<div class="card"><h3>${esc(p.name)}</h3><div class="meta">${esc(p.college ?? "")} · ESPN rank ${p.board_rank}</div>
      <div class="line"><span>Grade</span><span><strong>${p.grade.toFixed(2)}</strong> <span class="badge-tier grade-tier-${esc(p.tier)}">${esc(p.tier)}</span></span></div>
      <div class="line"><span>Past percentile (${state.position})</span><span>${pct(p.percentile)}</span></div>
      ${s ? `<div class="line"><span>Similar past grades (${s.players}, ${s.grade_low.toFixed(2)}–${s.grade_high.toFixed(2)})</span><span>${pct(s.starter_rate)} starters</span></div>
      <div class="line"><span></span><span>${pct(s.elite_rate)} elite</span></div>` : ""}
      ${p.closest.length ? `<div class="comps"><div class="meta">Closest past grades</div><ol>${p.closest.map((c) => `
        <li><span class="who">${esc(c.name)} <span class="meta">${c.draft_class}</span></span>
        <span class="how">${c.grade.toFixed(2)} · <span class="tier-${esc(String(c.outcome).split(" ")[0])}">${esc(c.outcome)}</span></span></li>`).join("")}</ol></div>` : ""}</div>`;
  }).join("") : `<p class="meta">ESPN has not ranked a ${state.position} prospect for ${data.draft_year} yet.</p>`;
}

function chart(pos) {
  const svg = document.getElementById("chart");
  const classes = [data.draft_year, ...[...new Set(pos.past.map((p) => p.draft_class))].sort((a, b) => b - a)];
  const width = 1000, left = 52, right = 16, top = 26, rowH = 26, height = top + classes.length * rowH + 28;
  const x = (g) => left + (Math.max(0, Math.min(4, g)) / 4) * (width - left - right);
  const y = (c) => top + classes.indexOf(c) * rowH + rowH / 2;
  const jitter = (i) => ((i * 7919) % 11 - 5) * 1.3;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("aria-label", `${state.position} grades by draft class; the ${data.draft_year} class is in the top row`);
  let out = "";
  data.tiers.filter((t) => t.lowest != null).forEach((t) => {
    out += `<line x1="${x(t.lowest)}" x2="${x(t.lowest)}" y1="${top - 6}" y2="${height - 28}" stroke="var(--line)" stroke-width="1"/>`;
    out += `<text x="${x(t.lowest) + 4}" y="${top - 10}" font-size="11" fill="var(--muted)">${esc(t.tier)}</text>`;
  });
  classes.forEach((c, i) => {
    if (i % 2 === 0) out += `<rect x="${left}" y="${top + i * rowH}" width="${width - left - right}" height="${rowH}" fill="var(--bg)" opacity="0.6"/>`;
    out += `<text x="${left - 8}" y="${y(c) + 4}" font-size="12" text-anchor="end" fill="${c === data.draft_year ? "var(--text)" : "var(--muted)"}" font-weight="${c === data.draft_year ? 650 : 400}">${c}</text>`;
  });
  [0, 1, 2, 3, 4].forEach((g) => { out += `<text x="${x(g)}" y="${height - 10}" font-size="11" text-anchor="middle" fill="var(--muted)">${g}</text>`; });
  pos.past.forEach((p, i) => {
    const filled = p.hit === true;
    out += `<circle class="dot" cx="${x(p.grade)}" cy="${y(p.draft_class) + jitter(i)}" r="4" fill="${filled ? "var(--dot-past)" : "var(--surface)"}" stroke="var(--dot-past)" stroke-width="1.5" data-tip="${esc(`${p.name} (${p.draft_class}) · grade ${p.grade.toFixed(2)} · ${p.outcome}`)}"/>`;
  });
  pos.prospects.forEach((p, i) => {
    out += `<circle class="dot" cx="${x(p.grade)}" cy="${y(data.draft_year) + jitter(i)}" r="6" fill="var(--dot-now)" stroke="var(--surface)" stroke-width="2" data-tip="${esc(`${p.name} · grade ${p.grade.toFixed(2)} · ${p.tier}`)}"/>`;
  });
  svg.innerHTML = out;
  document.getElementById("legend").innerHTML = `
    <span><svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="5" fill="var(--dot-now)"/></svg>${data.draft_year} prospect</span>
    <span><svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="4" fill="var(--dot-past)" stroke="var(--dot-past)" stroke-width="1.5"/></svg>Past player, became a starter or better</span>
    <span><svg viewBox="0 0 12 12"><circle cx="6" cy="6" r="4" fill="var(--surface)" stroke="var(--dot-past)" stroke-width="1.5"/></svg>Past player, did not (or not yet)</span>`;
}

const tooltip = document.getElementById("tooltip");
const wrap = document.getElementById("chart-wrap");
function showTip(target) {
  if (!target.classList || !target.classList.contains("dot")) { tooltip.classList.remove("show"); return; }
  const box = target.getBoundingClientRect(), base = wrap.getBoundingClientRect();
  tooltip.textContent = target.dataset.tip;
  tooltip.style.left = `${Math.min(Math.max(box.left - base.left + box.width / 2, 120), base.width - 120)}px`;
  tooltip.style.top = `${box.top - base.top}px`;
  tooltip.classList.add("show");
}
document.getElementById("chart").addEventListener("pointermove", (e) => showTip(e.target));
document.getElementById("chart").addEventListener("pointerleave", () => tooltip.classList.remove("show"));
document.getElementById("chart").addEventListener("click", (e) => showTip(e.target));

function list(pos) {
  const rows = [...pos.prospects.map((p) => ({ ...p, now: true, draft_class: data.draft_year, outcome: "–", pick: null })), ...pos.past]
    .sort((a, b) => b.grade - a.grade);
  const limit = state.showAll ? rows.length : 60;
  document.getElementById("list-meta").textContent = `${rows.length} ${state.position}s: the ${data.draft_year} prospects (shaded) and every drafted ${state.position} of ${pos.past_classes}.`;
  document.getElementById("rows").innerHTML = rows.slice(0, limit).map((p, i) => `
    <tr class="${p.now ? "now" : ""}"><td>${i + 1}</td><td class="left">${p.draft_class}</td><td class="left">${esc(p.name)}</td>
    <td>${p.board_rank ?? "–"}</td><td>${p.pick ?? "–"}</td><td class="headline">${p.grade.toFixed(2)}</td>
    <td class="left"><span class="badge-tier grade-tier-${esc(p.tier)}">${esc(p.tier)}</span></td>
    <td class="left tier-${esc(String(p.outcome).split(" ")[0])}">${esc(p.outcome)}</td></tr>`).join("");
  const more = document.getElementById("more");
  more.hidden = rows.length <= 60;
  more.textContent = state.showAll ? "Show the top 60" : `Show all ${rows.length}`;
  more.onclick = () => { state.showAll = !state.showAll; list(pos); };
}

function draw() {
  const pos = data.positions[state.position];
  cards(pos); chart(pos); list(pos);
}
draw();
</script>
</body>
</html>
"""
