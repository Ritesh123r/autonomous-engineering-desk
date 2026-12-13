// Workflow vocabulary for the UI: state tones, who must act, stepper model, badges.
import { esc, label, cap, icon, arr, obj, toDate, parseActor } from "./util.js";

export const ROLES = ["requester", "engineer", "approver", "owner"];
export const ROLE_PEOPLE = { requester: "alex", engineer: "sam", approver: "jordan", owner: "casey" };

// tone: attention (yellow dot), progress (neutral), danger (red), done (green)
export const STATES = {
  clarifying: { tone: "attention", label: "Clarifying" },
  ready: { tone: "progress", label: "Ready" },
  awaiting_approval: { tone: "attention", label: "Awaiting approval" },
  pending_validation: { tone: "attention", label: "Pending validation" },
  discovery: { tone: "progress", label: "Discovery" },
  awaiting_review: { tone: "attention", label: "Awaiting review" },
  blocked: { tone: "danger", label: "Blocked" },
  escalated: { tone: "danger", label: "Escalated" },
  resolved_no_change: { tone: "done", label: "Resolved · no change" },
  closed: { tone: "done", label: "Closed" },
  duplicate: { tone: "muted", label: "Duplicate" },
};
export const TERMINAL = new Set(["closed", "resolved_no_change", "duplicate"]);
export const stateMeta = (s) => STATES[s] || { tone: "progress", label: cap(s) };

export const KINDS = { bug: "bug", policy: "shield", feature: "bulb", data: "database", question: "bulb" };
export const kindIcon = (k) => icon(KINDS[k] || "layers", "kind-i");

// Fallback for when the backend has not sent `needs` yet. Mirrors desk/app/service.py PERMS.
const FALLBACK_NEEDS = {
  clarifying: ["requester"],
  ready: ["engineer"],
  awaiting_approval: ["approver"],
  pending_validation: ["requester"],
  discovery: ["engineer", "owner"],
  awaiting_review: ["owner"],
  blocked: ["owner"],
  escalated: ["engineer", "approver"],
};
// Roles that are *allowed* to do the next action (some steps are open to anyone).
const OPEN_TO_ALL = new Set(["clarifying", "ready"]);

export function activeApproval(d) {
  return arr(d.approvals).find((a) => a && a.status === "active") || null;
}

export function needsFor(d) {
  if (Array.isArray(d.needs) && d.needs.length) return d.needs.filter(Boolean);
  if (d.next_action && d.next_action.role) return [d.next_action.role];
  if (d.state === "awaiting_approval" && activeApproval(d)) return ["engineer", "approver"];
  return FALLBACK_NEEDS[d.state] || [];
}

export function canAct(d, actor) {
  const a = parseActor(actor);
  if (TERMINAL.has(d.state)) return false;
  if (d.state === "pending_validation") return !d.requester || a.name === d.requester;
  if (OPEN_TO_ALL.has(d.state) && !(Array.isArray(d.needs) && d.needs.length)) return true;
  const n = needsFor(d);
  return !n.length || n.includes(a.role);
}

export function isMine(r, actor) {
  if (TERMINAL.has(r.state)) return false;
  const a = parseActor(actor);
  if (r.state === "pending_validation" && r.requester && a.role === "requester") return r.requester === a.name;
  return needsFor(r).includes(a.role);
}

export function statePill(state) {
  const m = stateMeta(state);
  return `<span class="pill pill-${m.tone}" data-state="${esc(state)}"><span class="pill-dot" aria-hidden="true"></span>${esc(m.label)}</span>`;
}

const PRIO_NAMES = { P1: "Urgent", P2: "High", P3: "Medium", P4: "Low" };
export function prioBadge(p, withName = false) {
  if (!p) return "";
  const k = String(p).toUpperCase();
  const cls = ["P1", "P2", "P3", "P4"].includes(k) ? k.toLowerCase() : "p3";
  return `<span class="prio prio-${cls}" title="Priority ${esc(k)} · ${esc(PRIO_NAMES[k] || "")}">${esc(k)}${withName && PRIO_NAMES[k] ? `<span class="prio-name">${esc(PRIO_NAMES[k])}</span>` : ""}</span>`;
}
export const prioRank = (p) => ({ P1: 1, P2: 2, P3: 3, P4: 4 }[String(p || "").toUpperCase()] || 5);

// SLA chip. Text is filled in (and kept live) by tickSla().
export function slaChip(sla) {
  sla = obj(sla);
  if (!sla.state) return "";
  const st = String(sla.state);
  const due = toDate(sla.due_at);
  const ic = st === "breached" ? "alert" : st === "paused" ? "pause" : st === "met" ? "check" : "clock";
  const attrs = due && !["paused", "met"].includes(st) ? ` data-due="${esc(sla.due_at)}"` : "";
  return `<span class="sla sla-${esc(st)}" data-sla="${esc(st)}"${attrs} title="SLA ${esc(label(st))}${sla.target ? ` · target ${esc(sla.target)}` : ""}">${icon(ic)}<span class="sla-t">${esc(slaText(st, due))}</span></span>`;
}

export function slaText(st, due, now = Date.now()) {
  if (st === "paused") return "Paused";
  if (st === "met") return "SLA met";
  if (!due) return label(st) === "ok" ? "On track" : cap(st);
  const diff = Math.round((due.getTime() - now) / 1000);
  const fmt = (s) => {
    s = Math.abs(s);
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    if (d) return `${d}d ${h}h`;
    if (h) return `${h}h ${m}m`;
    return `${m}m ${s % 60}s`;
  };
  return diff >= 0 ? `${fmt(diff)} left` : `Breached ${fmt(diff)}`;
}

export function tickSla(root = document) {
  const now = Date.now();
  root.querySelectorAll(".sla[data-due]").forEach((el) => {
    const t = el.querySelector(".sla-t");
    const txt = slaText(el.dataset.sla, toDate(el.dataset.due), now);
    if (t && t.textContent !== txt) t.textContent = txt;
  });
}

// ---- Stepper
const BUG_STEPS = ["Intake", "Clarify", "Investigate", "Approve", "Verify", "Done"];
const FEATURE_STEPS = ["Intake", "Clarify", "Discovery", "Review", "Done"];
const BUG_IDX = { clarifying: 1, ready: 2, awaiting_approval: 3, pending_validation: 4, closed: 6 };
const FEATURE_IDX = { clarifying: 1, ready: 2, discovery: 2, awaiting_review: 3, blocked: 2, closed: 5 };

export function isProductPath(d) {
  return d.kind === "feature" || ["discovery", "awaiting_review", "blocked"].includes(d.state) || arr(d.prds).length > 0;
}

// Returns [{label, status: done|current|blocked|todo|skipped, note}]
export function stepperModel(d) {
  const product = isProductPath(d);
  const names = product ? FEATURE_STEPS : BUG_STEPS;
  const map = product ? FEATURE_IDX : BUG_IDX;
  let idx = map[d.state];
  let branch = null;
  if (d.state === "escalated") { idx = arr(d.proposals).length ? 4 : 2; branch = { status: "blocked", note: "Escalated" }; }
  if (d.state === "blocked") branch = { status: "blocked", note: "Blocked" };
  if (d.state === "resolved_no_change") { idx = 2; branch = { status: "done", note: "No change needed", terminal: true }; }
  if (d.state === "duplicate") { idx = 0; branch = { status: "done", note: "Merged as duplicate", terminal: true }; }
  if (idx === undefined) idx = 0;
  return names.map((name, i) => {
    if (i < idx) return { label: name, status: "done" };
    if (i === idx) {
      if (branch) return { label: branch.terminal ? name : name, status: branch.status, note: branch.note };
      return { label: name, status: TERMINAL.has(d.state) ? "done" : "current" };
    }
    if (branch && branch.terminal) return { label: name, status: "skipped" };
    return { label: name, status: "todo" };
  });
}

export function roleLabel(role) {
  const person = ROLE_PEOPLE[role];
  return person ? `${cap(role)} (${person})` : cap(role);
}
