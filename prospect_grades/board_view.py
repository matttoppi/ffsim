"""Self-contained HTML view of a board document (PG-013).

The page embeds the board JSON and renders it with a small script: no
network access and no external files. `__FROZEN_LABEL__` is replaced by the
caller ("Working copy, not frozen" or "Frozen <date>").
"""

import json


def render(document):
    data = json.dumps(document, separators=(",", ":")).replace("</", "<\\/")
    board = document["board"]
    title = f"{board['draft_year']} pre-draft board"
    return TEMPLATE.replace("__STYLE__", STYLE).replace("__TITLE__", title).replace("__DATA__", data)


STYLE = r""":root {
  --bg: #f7f7f5; --surface: #ffffff; --text: #1d1d1b; --muted: #6b6b66; --line: #e3e2dd;
  --accent: #2f5d50; --accent-soft: #e4efe9; --bar: #2f5d50; --bar-track: #ecebe6; --warn: #8a5a00; --warn-soft: #fbf1dc;
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #141513; --surface: #1c1d1b; --text: #ecebe6; --muted: #9c9b95; --line: #2d2e2b;
    --accent: #8cc4ae; --accent-soft: #23332d; --bar: #8cc4ae; --bar-track: #2d2e2b; --warn: #f0c46c; --warn-soft: #33291a;
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #141513; --surface: #1c1d1b; --text: #ecebe6; --muted: #9c9b95; --line: #2d2e2b;
  --accent: #8cc4ae; --accent-soft: #23332d; --bar: #8cc4ae; --bar-track: #2d2e2b; --warn: #f0c46c; --warn-soft: #33291a;
  color-scheme: dark;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; -webkit-font-smoothing: antialiased; }
main { max-width: 1180px; margin: 0 auto; padding: 32px 16px 64px; }
header h1 { font-size: 24px; margin: 0 0 4px; letter-spacing: -0.01em; }
.meta { color: var(--muted); font-size: 13px; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; background: var(--accent-soft); color: var(--accent); font-size: 12px; font-weight: 600; margin-left: 8px; vertical-align: 3px; }
.notes { margin: 20px 0; padding: 14px 16px; background: var(--surface); border: 1px solid var(--line); border-radius: 10px; }
.notes ul { margin: 0; padding-left: 18px; }
.notes li { margin: 3px 0; }
.notes .caution { color: var(--warn); }
.controls { display: flex; flex-wrap: wrap; gap: 12px 20px; align-items: center; margin: 16px 0; }
.segmented { display: inline-flex; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; background: var(--surface); }
.segmented button { border: 0; background: transparent; color: var(--text); padding: 7px 12px; font: inherit; cursor: pointer; min-height: 36px; }
.segmented button + button { border-left: 1px solid var(--line); }
.segmented button[aria-pressed="true"] { background: var(--accent); color: var(--bg); font-weight: 600; }
.segmented button:focus-visible, tr.row:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
.table-wrap { overflow-x: auto; background: var(--surface); border: 1px solid var(--line); border-radius: 10px; }
table { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
th, td { padding: 9px 10px; text-align: right; white-space: nowrap; }
th { font-size: 12px; font-weight: 600; color: var(--muted); border-bottom: 1px solid var(--line); position: sticky; top: 0; background: var(--surface); }
th.left, td.left { text-align: left; }
tr.group-row th { border-bottom: 0; padding-bottom: 0; top: auto; position: static; }
th.span { text-align: center; color: var(--text); border-bottom: 1px solid var(--line); }
tr.row { cursor: pointer; border-top: 1px solid var(--line); }
tr.row:hover { background: var(--accent-soft); }
td .sub { display: block; color: var(--muted); font-size: 12px; }
td.headline { font-weight: 650; }
.group-head { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; }
tr.detail td { text-align: left; white-space: normal; background: var(--bg); padding: 16px; }
.detail-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 20px; }
.detail h3 { font-size: 13px; margin: 0 0 8px; }
.detail p.hint { color: var(--muted); font-size: 12px; margin: 0 0 10px; }
.bar-row { display: grid; grid-template-columns: minmax(120px, 1.4fr) 70px 1fr 38px; gap: 8px; align-items: center; font-size: 12px; margin: 5px 0; }
.bar { height: 6px; border-radius: 3px; background: var(--bar-track); overflow: hidden; }
.bar > span { display: block; height: 100%; background: var(--bar); border-radius: 3px; }
.value, .pct { text-align: right; font-variant-numeric: tabular-nums; }
.missing { color: var(--muted); }
table.similar { font-size: 12px; }
table.similar th, table.similar td { padding: 5px 6px; }
.tier-elite { color: var(--accent); font-weight: 650; }
.tier-starter { color: var(--accent); }
.tier-none { color: var(--muted); }
.badge-tier { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: 12px; font-weight: 600; white-space: nowrap; }
.grade-tier-Generational, .grade-tier-Elite { background: var(--accent); color: var(--bg); }
.grade-tier-Upside { background: var(--accent-soft); color: var(--accent); }
.grade-tier-Draftable { border: 1px solid var(--line); }
.grade-tier-Avoid, .grade-tier-Undraftable { color: var(--muted); }
table.tiers { font-size: 13px; }
table.tiers td, table.tiers th { padding: 6px 10px; }
details.tier-key { margin: 0 0 16px; }
details.tier-key summary { cursor: pointer; color: var(--muted); font-size: 13px; padding: 4px 0; }
select { font: inherit; color: var(--text); background: var(--surface); border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px; min-height: 36px; }
footer { margin-top: 24px; color: var(--muted); font-size: 12px; }
footer code { font-size: 11px; }
@media (max-width: 640px) { .hide-narrow { display: none; } header h1 { font-size: 20px; } }
"""


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
__STYLE__</style>
</head>
<body>
<main>
<header>
  <h1 id="title"></h1>
  <div class="meta" id="meta"></div>
</header>
<section class="notes" aria-label="How to read this board">
  <ul>
    <li><strong>Grade</strong>: chance to become a starter (two seasons at starter tier or better in years 1-4) and an elite player, in the selected league. It comes from the pre-draft model (PG-011): the big-board rank plus college production and age.</li>
    <li><strong>Grade out of 4 and tier</strong>: the starter chance plus the elite chance, placed among the as-issued grades of past drafted QB/RB/WR/TE in the same league. 4.0 is above every past prospect. Open "Tiers" below for how past players in each tier turned out.</li>
    <li><strong>Projected pick</strong>: the median and 80% range of the NFL pick for this big-board rank, from ESPN pre-draft ranks and actual picks (2014-2026 classes).</li>
    <li><strong>Draft capital</strong> columns: the post-draft model, averaged over the projected range and at fixed picks. Use them after the draft or to see what a reach or a fall would mean.</li>
    <li><strong>Sub-grades</strong> (open a row): percentiles against past drafted prospects at the position. They describe the player. The pre-draft model already uses the rank, age, and production; size and athletic results are not model inputs.</li>
    <li>QB and TE elite chances barely change with rank: past classes hold only 6 to 11 elite QBs and TEs, so the model stays near the base rate. Rank QBs and TEs by the starter chance.</li>
    <li>Age needs a birth date. ESPN does not give one, so age is missing unless a supplement file adds it; the model then uses the median age of past prospects.</li>
    <li class="caution">The models were fit on final April rankings. Rankings before the draft season move more, so early grades and ranges are less certain than shown. The current college season is incomplete.</li>
  </ul>
</section>
<div class="controls">
  <div class="segmented" role="group" aria-label="League" id="formats"></div>
  <div class="segmented" role="group" aria-label="Position" id="positions"></div>
</div>
<details class="tier-key" id="tier-key"><summary>Tiers: how past players in each tier turned out</summary>
  <div class="table-wrap" style="margin-top:8px">
  <table class="tiers">
    <thead><tr><th class="left">Tier</th><th>Grade from</th><th>Past players</th><th>Starter: predicted</th><th>Starter: observed</th><th>Elite: predicted</th><th>Elite: observed</th></tr></thead>
    <tbody id="tier-rows"></tbody>
  </table>
  </div>
  <p class="meta">Classes with four complete seasons (2014-2022), as-issued grades. Predicted is the mean chance the model gave; observed is what happened.</p>
</details>
<div class="table-wrap">
<table>
  <thead>
    <tr class="group-row">
      <th colspan="4"></th><th colspan="4" class="span">Pre-draft grade</th>
      <th colspan="5" class="span hide-narrow">Draft capital only: starter chance</th>
    </tr>
    <tr>
      <th class="left">Rank</th><th class="left">Player</th><th class="left">Pos</th>
      <th>Projected pick</th><th>Grade</th><th class="left">Tier</th><th>Starter</th><th>Elite</th>
      <th class="hide-narrow">Over range</th>
      <th class="hide-narrow">At pick 10</th><th class="hide-narrow">32</th><th class="hide-narrow">64</th><th class="hide-narrow">100</th>
    </tr>
  </thead>
  <tbody id="rows"></tbody>
</table>
</div>
<footer id="footer"></footer>
</main>
<script id="board-data" type="application/json">__DATA__</script>
<script>
const doc = JSON.parse(document.getElementById("board-data").textContent);
const board = doc.board;
const state = { format: board.formats[0].format_id, position: "All", open: new Set() };
const pct = (p) => p == null ? "–" : p === 0 ? "0%" : (p < 0.005 ? "<1%" : Math.round(p * 100) + "%");
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtValue = (input, v) => {
  if (v == null) return '<span class="missing">missing</span>';
  if (input.includes("share")) return (v * 100).toFixed(1) + "%";
  if (input === "forty") return v.toFixed(2);
  if (input === "height_in" || input === "weight_lb" || input === "age" || input === "espn_pre_draft_ranking") return Math.round(v);
  return v.toFixed(2);
};
const groupNames = { board_rank: "Big-board rank", production: "College production (best of the last two seasons)", age: "Age", size: "Size", athletic: "Athletic testing" };

document.getElementById("title").innerHTML = esc(`${board.draft_year} pre-draft board`) + `<span class="badge">__FROZEN_LABEL__</span>`;
document.getElementById("meta").textContent =
  `As of ${board.as_of} · Rankings: ${board.sources.prospects.source}, snapshot ${board.sources.prospects.snapshot_date} · ${doc.prospects.length} QB/RB/WR/TE prospects`;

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
segmented("formats", board.formats.map((f) => [f.format_id, f.league_name]), "format");
segmented("positions", ["All", "QB", "RB", "WR", "TE"].map((p) => [p, p]), "position");

function subgradeBlock(prospect) {
  return Object.entries(groupNames).map(([group, name]) => {
    const items = prospect.subgrades[group] || [];
    if (group === "production" && !prospect.college_athlete_id) {
      return `<div><div class="group-head">${esc(name)}</div><p class="hint">No college statistics found for this player. The model grades the player as one without college statistics.</p></div>`;
    }
    const rows = items.map((item) => `
      <div class="bar-row">
        <span>${esc(item.label)}</span>
        <span class="value">${fmtValue(item.input, item.value)}</span>
        <span class="bar" aria-hidden="true"><span style="width:${item.percentile ?? 0}%"></span></span>
        <span class="pct">${item.percentile == null ? "–" : item.percentile}</span>
      </div>`).join("");
    return `<div><div class="group-head">${esc(name)}</div>${rows}</div>`;
  }).join("");
}

function similarBlock(prospect) {
  const rows = prospect.similar.map((s) => {
    const tier = s.outcome[state.format] || "none";
    const issued = (s.as_issued || {})[state.format];
    return `<tr><td class="left">${esc(s.name)}</td><td>${s.draft_class}</td><td>${s.board_rank}</td><td>${s.overall_pick}</td>
      <td>${issued ? issued.grade.toFixed(1) : "–"}</td><td class="left">${issued ? esc(issued.tier) : "–"}</td>
      <td class="left tier-${esc(tier)}">${esc(tier)}</td></tr>`;
  }).join("");
  return `<table class="similar"><thead><tr><th class="left">Player</th><th>Class</th><th>Rank</th><th>Pick</th><th>Grade</th><th class="left">Tier</th><th class="left">Outcome</th></tr></thead><tbody>${rows}</tbody></table>`;
}

function drawTiers() {
  const scale = board.grade_scale;
  const key = document.getElementById("tier-key");
  if (!scale) { key.hidden = true; return; }
  const floors = Object.fromEntries(scale.tiers.map((t) => [t.tier, t.lowest_grade]));
  document.getElementById("tier-rows").innerHTML = scale.hit_rates.filter((t) => t.format_id === state.format).map((t) => `
    <tr><td class="left"><span class="badge-tier grade-tier-${esc(t.tier)}">${esc(t.tier)}</span></td><td>${floors[t.tier].toFixed(2)}</td><td>${t.players}</td>
    <td>${pct(t.predicted_starter)}</td><td>${pct(t.starter_rate)}</td><td>${pct(t.predicted_elite)}</td><td>${pct(t.elite_rate)}</td></tr>`).join("");
}

function draw() {
  drawTiers();
  const f = state.format;
  const rows = doc.prospects.filter((p) => state.position === "All" || p.position === state.position).map((p, index) => {
    const key = `${p.name}|${p.position}`;
    const pick = p.projected_pick;
    const open = state.open.has(key);
    const at = (n) => pct(p.draft_capital_at_pick[n][f].starter);
    const summary = `
      <tr class="row" tabindex="0" aria-expanded="${open}" data-key="${esc(key)}">
        <td class="left">${p.board_rank}</td>
        <td class="left">${esc(p.name)}<span class="sub">${esc(p.college || "")}</span></td>
        <td class="left">${esc(p.position)}</td>
        <td>${pick.pick_median}<span class="sub">${pick.pick_p10}–${pick.pick_p90}${pick.p_undrafted >= 0.05 ? " · " + pct(pick.p_undrafted) + " undrafted" : ""}</span></td>
        <td class="headline">${p.scale ? p.scale[f].grade.toFixed(1) : "–"}</td>
        <td class="left">${p.scale ? `<span class="badge-tier grade-tier-${esc(p.scale[f].tier)}">${esc(p.scale[f].tier)}</span>` : ""}</td>
        <td>${pct(p.grade[f].starter)}</td>
        <td>${pct(p.grade[f].elite)}</td>
        <td class="hide-narrow">${pct(p.draft_capital_over_range[f].starter)}</td>
        <td class="hide-narrow">${at("10")}</td><td class="hide-narrow">${at("32")}</td><td class="hide-narrow">${at("64")}</td><td class="hide-narrow">${at("100")}</td>
      </tr>`;
    if (!open) return summary;
    return summary + `
      <tr class="detail"><td colspan="13"><div class="detail detail-grid">
        <div><h3>Sub-grades (percentile against past prospects at ${esc(p.position)})</h3>
          <p class="hint">Descriptive. 100 is the best past prospect; for age and the 40-yard time, younger and faster score higher. Ranking source: ${esc(p.board_source)}, ${esc(p.board_date)}.</p>
          ${subgradeBlock(p)}</div>
        <div><h3>Similar past prospects</h3>
          <p class="hint">Matched on pre-draft inputs only: big-board rank, age, size, and production. Grade and tier are as issued before that draft ("–" before 2014). Outcome is the tier in the selected league (best two of the first four seasons).</p>
          ${similarBlock(p)}</div>
      </div></td></tr>`;
  });
  document.getElementById("rows").innerHTML = rows.join("");
}

document.getElementById("rows").addEventListener("click", (event) => toggle(event.target.closest("tr.row")));
document.getElementById("rows").addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(event.target.closest("tr.row")); }
});
function toggle(row) {
  if (!row) return;
  const key = row.dataset.key;
  state.open.has(key) ? state.open.delete(key) : state.open.add(key);
  draw();
  document.querySelector(`tr.row[data-key="${CSS.escape(key)}"]`)?.focus();
}

document.getElementById("footer").innerHTML =
  `Headline engine <code>${esc(board.engines.headline)}</code> · post-draft engine <code>${esc(board.engines.post_draft)}</code> · ` +
  `${board.monte_carlo.draws} pick draws, seed ${board.monte_carlo.seed} · code <code>${esc((board.code_commit || "unknown").slice(0, 10))}</code> · built ${esc(board.built_at)}`;
for (const key of decodeURIComponent(location.hash.slice(1)).split(",").filter(Boolean)) state.open.add(key);
draw();
</script>
</body>
</html>
"""
