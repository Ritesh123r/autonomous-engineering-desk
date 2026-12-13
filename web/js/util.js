// Small helpers shared by every module. Everything rendered from server data goes through esc().
const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ESC[c]);
export const label = (s) => String(s ?? "").replaceAll("_", " ");
export const cap = (s) => { s = label(s); return s.charAt(0).toUpperCase() + s.slice(1); };
export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
export const arr = (v) => (Array.isArray(v) ? v : []);
export const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
export const num = (v) => (typeof v === "number" && isFinite(v) ? v : null);

export const icon = (name, cls = "") => `<svg class="i ${cls}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;

export function initials(name) {
  const n = String(name || "?").split(":")[0].trim();
  const parts = n.split(/[\s._-]+/).filter(Boolean);
  return ((parts[0] || "?")[0] + (parts[1] ? parts[1][0] : "")).toUpperCase();
}

export function parseActor(a) {
  const [name, role] = String(a || "").split(":");
  return { name: name || "", role: role || "" };
}

const ROLES = ["requester", "engineer", "approver", "owner"];
export const roleClass = (role) => (ROLES.includes(role) ? `role-${role}` : "role-none");

export function avatar(actorOrName, size = "sm", role, decorative = false) {
  const a = parseActor(actorOrName);
  const r = role || a.role;
  const title = r ? `${a.name} · ${r}` : a.name;
  const label = decorative ? 'aria-hidden="true"' : `role="img" aria-label="${esc(title)}"`;
  return `<span class="avatar avatar-${size} ${roleClass(r)}" title="${esc(title)}" ${label}>${esc(initials(a.name))}</span>`;
}

export function toDate(ts) {
  if (!ts) return null;
  const d = new Date(ts);
  return isNaN(d) ? null : d;
}

export function rel(ts, now = Date.now()) {
  const d = toDate(ts);
  if (!d) return "";
  let s = Math.round((now - d.getTime()) / 1000);
  const future = s < 0;
  s = Math.abs(s);
  let out;
  if (s < 45) out = "just now";
  else if (s < 3600) out = `${Math.round(s / 60)}m`;
  else if (s < 86400) out = `${Math.round(s / 3600)}h`;
  else if (s < 86400 * 30) out = `${Math.round(s / 86400)}d`;
  else out = d.toLocaleDateString(undefined, { month: "short", day: "numeric" });
  if (out === "just now") return out;
  return future ? `in ${out}` : `${out} ago`;
}

export function dur(sec) {
  sec = num(sec);
  if (sec === null) return "—";
  sec = Math.max(0, Math.round(sec));
  if (sec < 60) return `${sec}s`;
  const m = Math.floor(sec / 60), h = Math.floor(m / 60), d = Math.floor(h / 24);
  if (d >= 1) return `${d}d ${h % 24}h`;
  if (h >= 1) return `${h}h ${m % 60}m`;
  return `${m}m ${sec % 60}s`;
}

export function ms(v) {
  v = num(v);
  if (v === null) return "";
  return v < 1000 ? `${Math.round(v)}ms` : `${(v / 1000).toFixed(v < 10000 ? 1 : 0)}s`;
}

export function pct(v, digits = 0) {
  v = num(v);
  if (v === null) return "—";
  const p = v <= 1 ? v * 100 : v;
  return `${p.toFixed(digits)}%`;
}

export function clockTime(ts) {
  const d = toDate(ts);
  return d ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "";
}

export function dayLabel(ts) {
  const d = toDate(ts);
  if (!d) return "Unknown date";
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const that = new Date(d); that.setHours(0, 0, 0, 0);
  const diff = Math.round((today - that) / 86400000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

export const short = (v, n = 120) => { v = String(v ?? ""); return v.length > n ? v.slice(0, n - 1) + "…" : v; };

// Fuzzy subsequence score (higher is better, -1 = no match).
export function fuzzy(query, text) {
  query = query.toLowerCase().trim();
  text = String(text || "").toLowerCase();
  if (!query) return 0;
  const idx = text.indexOf(query);
  if (idx >= 0) return 1000 - idx;
  let ti = 0, score = 0, streak = 0;
  for (const ch of query) {
    if (ch === " ") continue;
    const found = text.indexOf(ch, ti);
    if (found < 0) return -1;
    streak = found === ti ? streak + 1 : 0;
    score += 1 + streak * 2 - Math.min(found - ti, 5) * 0.2;
    ti = found + 1;
  }
  return score;
}

export const store = {
  get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* storage unavailable */ } },
};

export const reducedMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;
export const isNarrow = () => window.matchMedia("(max-width: 820px)").matches;
