// Inbox list pane: filters, sort, rows.
import { esc, icon, cap, rel, avatar, fuzzy, arr } from "./util.js";
import { statePill, prioBadge, slaChip, kindIcon, prioRank, isMine, TERMINAL, stateMeta } from "./domain.js";

export const SORTS = { updated: "Last updated", priority: "Priority", sla: "SLA due", created: "Newest" };

export function filterRequests(list, f, view, actor) {
  let out = arr(list).filter(Boolean);
  if (view === "queue") out = out.filter((r) => isMine(r, actor));
  if (f.status === "open") out = out.filter((r) => !TERMINAL.has(r.state));
  else if (f.status === "closed") out = out.filter((r) => TERMINAL.has(r.state));
  if (f.kind) out = out.filter((r) => r.kind === f.kind);
  if (f.priority.size) out = out.filter((r) => f.priority.has(String(r.priority || "").toUpperCase()));
  if (f.atRisk) out = out.filter((r) => r.sla && ["at_risk", "breached"].includes(r.sla.state));
  if (f.q) {
    out = out.map((r) => ({ r, s: Math.max(fuzzy(f.q, r.text), fuzzy(f.q, r.id) + 50, fuzzy(f.q, r.state) - 100) })).filter((x) => x.s >= 0).sort((a, b) => b.s - a.s).map((x) => x.r);
    return out;
  }
  const t = (v) => (v ? new Date(v).getTime() || 0 : 0);
  const by = {
    updated: (a, b) => t(b.updated_at || b.created_at) - t(a.updated_at || a.created_at),
    created: (a, b) => t(b.created_at) - t(a.created_at),
    priority: (a, b) => prioRank(a.priority) - prioRank(b.priority) || t(b.updated_at) - t(a.updated_at),
    sla: (a, b) => (t(a.sla && a.sla.due_at) || Infinity) - (t(b.sla && b.sla.due_at) || Infinity),
  }[f.sort] || (() => 0);
  return out.sort((a, b) => by(a, b) || String(b.created_at || "").localeCompare(String(a.created_at || "")) || String(a.id).localeCompare(String(b.id)));
}

export function renderFilters(f, list) {
  const kinds = Array.from(new Set(arr(list).map((r) => r.kind).filter(Boolean))).sort();
  const hasPrio = arr(list).some((r) => r.priority);
  const hasSla = arr(list).some((r) => r.sla && r.sla.state);
  const chip = (attr, value, text, on, extra = "") => `<button type="button" class="fchip${on ? " on" : ""}" ${attr}="${esc(value)}" aria-pressed="${on}">${extra}${esc(text)}</button>`;
  return `<div class="filter-row">
      <div class="seg seg-sm" role="group" aria-label="Status">${["open", "all", "closed"].map((s) => `<button type="button" class="seg-btn" data-fstatus="${s}" aria-pressed="${f.status === s}">${cap(s)}</button>`).join("")}</div>
      <label class="sort"><span class="sr-only">Sort by</span>${icon("list")}<select id="sortSel" aria-label="Sort by">${Object.entries(SORTS).map(([k, v]) => `<option value="${k}"${f.sort === k ? " selected" : ""}>${esc(v)}</option>`).join("")}</select></label>
    </div>
    <div class="filter-row chips-row">
      ${kinds.map((k) => chip("data-fkind", k, cap(k), f.kind === k, kindIcon(k))).join("")}
      ${hasPrio ? ["P1", "P2", "P3", "P4"].map((p) => chip("data-fprio", p, p, f.priority.has(p))).join("") : ""}
      ${hasSla ? chip("data-frisk", "1", "SLA at risk", f.atRisk, icon("clock")) : ""}
      ${f.kind || f.priority.size || f.atRisk || f.q ? `<button type="button" class="fchip fchip-clear" data-fclear>${icon("x")}Clear</button>` : ""}
    </div>`;
}

export function renderRows(rows, { selected, cursor, actor }) {
  const anyPrio = rows.some((r) => r.priority);
  return rows.map((r) => {
    const mine = isMine(r, actor);
    const sel = r.id === selected;
    const tone = stateMeta(r.state).tone;
    return `<div class="row${anyPrio ? " has-prio" : ""}${sel ? " selected" : ""}${r.id === cursor ? " cursor" : ""}${TERMINAL.has(r.state) ? " row-done" : ""}" role="option" id="row-${esc(r.id)}" data-id="${esc(r.id)}" aria-selected="${sel}" tabindex="-1">
      <div class="row-l1">
        ${r.priority ? prioBadge(r.priority) : anyPrio ? `<span class="prio prio-none" aria-hidden="true"></span>` : ""}
        <span class="row-title">${esc(r.text)}</span>
        ${mine ? `<span class="needs-dot" title="Needs you"><span class="sr-only">Needs you</span></span>` : ""}
        <span class="row-time" title="${esc(r.updated_at || r.created_at)}">${esc(rel(r.updated_at || r.created_at))}</span>
      </div>
      <div class="row-l2">
        <span class="row-id mono">${esc(r.id)}</span>
        <span class="row-kind" title="${esc(cap(r.kind))}">${kindIcon(r.kind)}<span class="sr-only">${esc(r.kind)}</span></span>
        ${statePill(r.state)}
        ${r.sla && !["met", "paused"].includes(r.sla.state) && !TERMINAL.has(r.state) ? slaChip(r.sla) : ""}
        ${r.duplicate_of ? `<span class="chip chip-muted chip-xs">${icon("merge")}dup</span>` : ""}
      </div>
      <span class="row-bar tone-${tone}" aria-hidden="true"></span>
    </div>`;
  }).join("");
}

export function listSkeleton(n = 8) {
  return Array.from({ length: n }, () => `<div class="row row-skel" aria-hidden="true"><div class="skel skel-line"></div><div class="skel skel-sm"></div></div>`).join("");
}

export function listEmpty(scenarios, { filtered, view }) {
  if (filtered) {
    return `<div class="list-empty">${icon("search")}<div class="le-title">No matches</div><p class="muted small">No requests match these filters.</p><button type="button" class="btn btn-secondary btn-sm" data-fclear>Clear filters</button></div>`;
  }
  if (view === "queue") {
    return `<div class="list-empty">${icon("check")}<div class="le-title">You're all caught up</div><p class="muted small">Nothing is waiting on your role right now.</p></div>`;
  }
  return `<div class="list-empty list-empty-hero">
    <div class="le-mark" aria-hidden="true">${icon("inbox")}</div>
    <div class="le-title">Your inbox is empty</div>
    <p class="muted small">Requests from your team land here, triaged by priority and SLA.</p>
    <div class="le-actions"><button type="button" class="btn btn-primary btn-sm" data-seed>${icon("sparkles")}<span>Load demo data</span></button><button type="button" class="btn btn-secondary btn-sm" data-new>${icon("plus")}<span>New request</span></button></div>
    ${arr(scenarios).length ? `<div class="le-try"><span class="muted small">Or try a scenario</span><div class="le-chips">${arr(scenarios).filter((s) => s !== "seed").map((s) => `<button type="button" class="fchip" data-s-empty="${esc(s)}">${esc(cap(s))}</button>`).join("")}</div></div>` : ""}
  </div>`;
}
