// App entry: state, routing, live updates, actions and keyboard shortcuts.
import { esc, icon, cap, $, $$, arr, avatar, initials, parseActor, roleClass, rel, short, store, isNarrow, reducedMotion } from "./util.js";
import { api, optional, stream, setActorSource } from "./api.js";
import { toast, openDialog, closeDialog, dialogOpen, dialogFrame, confirmDialog, trapFocus } from "./ui.js";
import { canAct, isMine, tickSla, TERMINAL, activeApproval, roleLabel, stateMeta } from "./domain.js";
import { filterRequests, renderFilters, renderRows, listSkeleton, listEmpty } from "./inbox.js";
import { renderDetail, detailSkeleton, detailEmpty, summary, eventIcon, TABS } from "./detail.js";
import { diffTotals } from "./diff.js";
import { renderMetrics, renderAudit, deriveMetrics } from "./metrics.js";
import { initPalette, openPalette, closePalette, paletteOpen } from "./palette.js";

const S = {
  meta: { scenarios: [], actors: [] },
  health: null,
  list: [],
  listLoaded: false,
  rows: [],
  current: null,
  currentId: null,
  tab: "overview",
  diffMode: store.get("desk-diff") === "split" ? "split" : "unified",
  view: "inbox",
  filters: { status: "all", kind: "", priority: new Set(), atRisk: false, q: "", sort: "updated" },
  busy: false,
  pending: null,
  live: [],
  liveMode: null,
  sseUnsupported: false,
};
const actor = () => $("#actor").value;
setActorSource(actor);

// ------------------------------------------------------------------ boot
async function init() {
  applyTheme(store.get("desk-theme"));
  $("#cmdkKbd").textContent = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘K" : "Ctrl K";
  initPalette(paletteItems);
  bind();
  renderList();
  const [meta, health] = await Promise.all([api("/api/scenarios"), optional("/api/health")]);
  S.meta = { scenarios: arr(meta.scenarios), actors: arr(meta.actors) };
  S.health = health;
  renderActors();
  renderScenarios();
  renderHealth();
  await loadList();
  route();
  setInterval(() => tickSla(), 1000);
  setInterval(() => { if (!S.busy && !document.hidden) loadList().catch(() => {}); }, 15000);
}

function renderActors() {
  const sel = $("#actor");
  sel.innerHTML = S.meta.actors.map((a) => { const p = parseActor(a); return `<option value="${esc(a)}">${esc(cap(p.name))} · ${esc(p.role)}</option>`; }).join("");
  const saved = store.get("desk-actor");
  if (saved && S.meta.actors.includes(saved)) sel.value = saved;
  updateActorBadge();
}

function updateActorBadge() {
  const p = parseActor(actor());
  const av = $("#actorAvatar");
  av.textContent = initials(p.name);
  av.className = `avatar avatar-sm ${roleClass(p.role)}`;
  $("#actor").closest(".actor").className = `actor ${roleClass(p.role)}`;
}

function setActor(a) {
  if (!S.meta.actors.includes(a)) return;
  $("#actor").value = a;
  store.set("desk-actor", a);
  updateActorBadge();
  renderList();
  if (S.current) renderDetailPane();
  updateCounts();
}

function renderScenarios() {
  const names = S.meta.scenarios.filter((s) => s !== "seed");
  $("#scenarios").innerHTML = `<button type="button" class="scn scn-seed" data-seed>${icon("sparkles")}<span>Load demo data</span></button>` +
    names.map((s) => `<button type="button" class="scn" data-s="${esc(s)}">${icon("play")}<span>${esc(cap(s))}</span></button>`).join("");
}

function renderHealth() {
  const h = S.health || {};
  const llm = $("#llmChip"), prod = $("#prodChip");
  if (h.llm) {
    llm.hidden = false;
    llm.className = `chip chip-status ${h.llm === "on" ? "chip-on" : ""}`;
    llm.innerHTML = `${icon("sparkles")}<span>LLM ${esc(h.llm)}</span>`;
    llm.title = h.llm === "on" ? "LLM assistance enabled (deterministic fallbacks still apply)" : "Running fully offline with deterministic rules";
  }
  if (h.production_access === false) {
    prod.hidden = false;
    prod.innerHTML = `${icon("shield")}<span>No prod access</span>`;
    prod.title = "The desk only reads a local copy and runs code in a sandbox";
  }
}

// ------------------------------------------------------------------ theme
function systemDark() { return window.matchMedia("(prefers-color-scheme: dark)").matches; }
function applyTheme(t) {
  const root = document.documentElement;
  if (t === "dark" || t === "light") root.dataset.theme = t; else delete root.dataset.theme;
  const dark = t ? t === "dark" : systemDark();
  const b = $("#themeToggle");
  b.setAttribute("aria-pressed", String(dark));
  b.innerHTML = icon(dark ? "sun" : "moon");
  b.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
}
function toggleTheme() {
  const cur = document.documentElement.dataset.theme || (systemDark() ? "dark" : "light");
  const next = cur === "dark" ? "light" : "dark";
  store.set("desk-theme", next);
  applyTheme(next);
}

// ------------------------------------------------------------------ list
let skelTimer = null;
async function loadList() {
  if (!S.listLoaded) { clearTimeout(skelTimer); skelTimer = setTimeout(() => { if (!S.listLoaded) $("#list").innerHTML = listSkeleton(); }, 150); }
  const data = await api("/api/requests");
  S.list = arr(data);
  S.listLoaded = true;
  clearTimeout(skelTimer);
  renderList();
  updateCounts();
}

function renderList() {
  const f = S.filters;
  const titles = { inbox: "Inbox", queue: "My queue" };
  $("#listTitle").textContent = titles[S.view] || "Inbox";
  $("#filters").innerHTML = renderFilters(f, S.list);
  if (!S.listLoaded) return;
  const rows = filterRequests(S.list, f, S.view, actor());
  S.rows = rows;
  $("#listCount").textContent = rows.length ? String(rows.length) : "";
  const filtered = !!(f.kind || f.priority.size || f.atRisk || f.q || (f.status !== "all" && S.list.length));
  $("#list").innerHTML = rows.length ? renderRows(rows, { selected: S.currentId, actor: actor() }) : listEmpty(S.meta.scenarios, { filtered: filtered && S.list.length > 0, view: S.view });
  if (S.currentId) $("#list").setAttribute("aria-activedescendant", `row-${S.currentId}`);
  tickSla($("#list"));
  if (!S.current && S.view !== "metrics" && S.view !== "audit") $("#detail").innerHTML = detailEmpty(S.list.length > 0);
}

function updateCounts() {
  const open = S.list.filter((r) => !TERMINAL.has(r.state)).length;
  const mine = S.list.filter((r) => isMine(r, actor())).length;
  $("#countInbox").textContent = open ? String(open) : "";
  $("#countQueue").textContent = mine ? String(mine) : "";
}

function patchListEntry(d) {
  const i = S.list.findIndex((r) => r.id === d.id);
  const keys = ["text", "kind", "state", "requester", "updated_at", "created_at", "priority", "sla", "duplicate_of", "needs"];
  const entry = i >= 0 ? { ...S.list[i] } : {};
  keys.forEach((k) => { if (d[k] !== undefined) entry[k] = d[k]; });
  entry.id = d.id;
  if (i >= 0) S.list[i] = entry; else S.list.unshift(entry);
  renderList();
  updateCounts();
}

// ------------------------------------------------------------------ routing
function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  const parts = h.split("/").map(decodeURIComponent);
  if (parts[0] === "r" && parts[1]) return { view: S.view === "queue" ? "queue" : "inbox", id: parts[1], tab: TABS.some((t) => t.id === parts[2]) ? parts[2] : null };
  if (["inbox", "queue", "metrics", "audit"].includes(parts[0])) return { view: parts[0] };
  return { view: "inbox" };
}

function route() {
  const r = parseHash();
  const prevView = S.view;
  S.view = r.view;
  const page = r.view === "metrics" || r.view === "audit";
  $("#shell").classList.toggle("mode-page", page);
  $("#page").hidden = !page;
  $$(".nav-item").forEach((a) => { const on = a.dataset.nav === r.view; a.classList.toggle("on", on); if (on) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  closeNav();
  if (page) {
    stopLive();
    if (r.view === "metrics") showMetrics(); else showAudit();
    return;
  }
  if (prevView !== r.view) renderList();
  if (r.id) {
    if (r.tab) S.tab = r.tab;
    if (r.id !== S.currentId || !S.current) openRequest(r.id);
    else renderDetailPane();
  } else {
    S.currentId = null;
    S.current = null;
    stopLive();
    $("#shell").classList.remove("has-detail");
    renderList();
    renderLive();
  }
}

function go(hash) {
  if (location.hash === hash) route(); else location.hash = hash;
}

function select(id) {
  if (!id) return;
  go(`#/r/${encodeURIComponent(id)}`);
}

function goBack() {
  go(S.view === "queue" ? "#/queue" : "#/inbox");
}

// ------------------------------------------------------------------ detail
let openToken = 0;
async function openRequest(id) {
  const token = ++openToken;
  S.currentId = id;
  $("#shell").classList.add("has-detail");
  stopLive();
  renderList();
  const sk = setTimeout(() => { if (token === openToken) $("#detail").innerHTML = detailSkeleton(); }, 150);
  try {
    const d = await api(`/api/requests/${encodeURIComponent(id)}`);
    if (token !== openToken) return;
    clearTimeout(sk);
    setCurrent(d, { fresh: true });
    $("#detail").scrollTop = 0;
    startLive(id);
  } catch (e) {
    clearTimeout(sk);
    if (token !== openToken) return;
    S.current = null;
    $("#detail").innerHTML = `<div class="d-inner"><button type="button" class="btn btn-ghost btn-sm" data-back>${icon("back")}<span>Back</span></button>
      <div class="callout callout-danger">${icon("alert")}<div><strong>Couldn't load ${esc(id)}</strong><p class="small">${esc(e.message)}</p></div><button type="button" class="btn btn-secondary btn-sm" data-retry-open="${esc(id)}">Retry</button></div></div>`;
  }
}

const maxSeq = (d) => arr(d && d.history).reduce((m, h) => Math.max(m, (h && h.seq) || 0), 0);

function setCurrent(d, { fresh = false } = {}) {
  const prev = S.current && S.current.id === d.id ? S.current : null;
  const prevSeq = prev ? maxSeq(prev) : null;
  S.current = d;
  S.currentId = d.id;
  if (fresh || prevSeq === null) {
    S.live = arr(d.history).slice(-8).reverse().map((h) => ({ ...h, rid: d.id, isNew: false }));
  } else {
    const fresh2 = arr(d.history).filter((h) => h && h.seq > prevSeq).reverse().map((h) => ({ ...h, rid: d.id, isNew: true }));
    S.live = fresh2.concat(S.live.map((x) => ({ ...x, isNew: false }))).slice(0, 14);
  }
  renderDetailPane();
  renderLive();
  patchListEntry(d);
}

function viewSig(v) {
  return [v.version, v.updated_at, v.state, arr(v.history).length, arr(v.steps).map((s) => s && s.status).join(","), arr(v.approvals).map((a) => a && a.status).join(",")].join("|");
}

function renderDetailPane() {
  const el = $("#detail");
  const d = S.current;
  if (!d) return;
  const saved = {};
  el.querySelectorAll("input[id], textarea[id]").forEach((i) => { saved[i.id] = i.value; });
  const focusId = el.contains(document.activeElement) ? document.activeElement.id : "";
  const conflictOpen = !!el.querySelector(".conflict-form[open]");
  const openOutputs = $$(".run-out", el).map((x) => x.open);
  el.innerHTML = renderDetail(d, { tab: S.tab, actor: actor(), actors: S.meta.actors, diffMode: S.diffMode });
  Object.entries(saved).forEach(([id, v]) => { const i = el.querySelector(`#${CSS.escape(id)}`); if (i && v) i.value = v; });
  if (conflictOpen || (saved.ca || saved.cb)) { const c = el.querySelector(".conflict-form"); if (c) c.open = true; }
  $$(".run-out", el).forEach((x, i) => { if (openOutputs[i] !== undefined) x.open = openOutputs[i]; });
  if (focusId) { const f = el.querySelector(`#${CSS.escape(focusId)}`); if (f) f.focus({ preventScroll: true }); }
  el.setAttribute("aria-busy", S.busy ? "true" : "false");
  if (S.busy) setBusy(true);
  tickSla(el);
}

function setTab(t, focus = false) {
  if (!S.current || !TABS.some((x) => x.id === t)) return;
  S.tab = t;
  history.replaceState(null, "", `#/r/${encodeURIComponent(S.current.id)}/${t}`);
  renderDetailPane();
  if (focus) $(`#tab-${t}`)?.focus();
}

// ------------------------------------------------------------------ live updates (SSE with polling fallback)
let liveCtl = null, pollTimer = null;
function stopLive() {
  if (liveCtl) liveCtl.abort();
  liveCtl = null;
  clearInterval(pollTimer);
  pollTimer = null;
  S.liveMode = null;
  renderLiveInd();
}

function startLive(id) {
  stopLive();
  const ctl = new AbortController();
  liveCtl = ctl;
  if (S.sseUnsupported) { startPoll(id); return; }
  S.liveMode = "connecting";
  stream(`/api/requests/${encodeURIComponent(id)}/stream`, (v) => {
    if (ctl.signal.aborted) return;
    if (S.liveMode !== "sse") { S.liveMode = "sse"; renderLiveInd(); }
    applyRemote(v);
  }, ctl.signal).then(() => {
    if (ctl.signal.aborted) return;
    setTimeout(() => { if (liveCtl === ctl && !ctl.signal.aborted) startLive(id); }, 1000); // server closed: reconnect
  }).catch((e) => {
    if (ctl.signal.aborted) return;
    if (e && e.status) S.sseUnsupported = true;
    startPoll(id);
  });
  renderLiveInd();
}

function startPoll(id) {
  clearInterval(pollTimer);
  S.liveMode = "poll";
  renderLiveInd();
  pollTimer = setInterval(async () => {
    if (S.busy || document.hidden || S.currentId !== id) return;
    try { applyRemote(await api(`/api/requests/${encodeURIComponent(id)}`)); } catch (e) { /* keep polling */ }
  }, 3000);
}

function applyRemote(v) {
  if (!v || typeof v !== "object" || v.id !== S.currentId) return;
  if (S.current && viewSig(v) === viewSig(S.current)) return;
  if (S.busy) { S.pending = v; return; }
  setCurrent(v);
}

function renderLiveInd() {
  const ind = $("#liveInd");
  if (!S.liveMode || !S.currentId) { ind.hidden = true; return; }
  ind.hidden = false;
  ind.className = `live-ind live-${S.liveMode}`;
  ind.innerHTML = S.liveMode === "sse" ? `<span class="live-dot"></span>Live` : S.liveMode === "poll" ? `<span class="live-dot"></span>Polling` : "Connecting…";
  ind.title = S.liveMode === "sse" ? "Streaming updates" : S.liveMode === "poll" ? "Live updates via polling every 3s" : "";
}

function renderLive() {
  const el = $("#live");
  if (!S.live.length) { el.innerHTML = `<li class="live-empty">${S.currentId ? "No events yet." : "Open a request to follow its events here."}</li>`; return; }
  el.innerHTML = S.live.map((h) => `<li class="live-item${h.isNew ? " live-new" : ""}">
    <span class="live-icon">${eventIcon(h.type)}</span>
    <div class="live-body"><div class="live-line"><span class="live-type">${esc(cap(h.type))}</span><time class="live-time" datetime="${esc(h.ts)}">${esc(rel(h.ts))}</time></div>
    <div class="live-sum">${esc(short(summary(h) || parseActor(h.actor).name, 70))}</div></div></li>`).join("");
  renderLiveInd();
}

// ------------------------------------------------------------------ busy guard
const FIELDS = ["answer", "decision", "ca", "cb", "newText"];
function setBusy(on, btn) {
  S.busy = on;
  $("#detail").setAttribute("aria-busy", on ? "true" : "false");
  $$("#detail [data-act], #scenarios button, [data-seed], [data-s-empty], [data-create], [data-switch]").forEach((b) => { b.disabled = on; });
  if (btn) btn.classList.toggle("is-loading", on);
  if (!on) $$(".is-loading").forEach((b) => b.classList.remove("is-loading"));
}

async function guard(fn, btn) {
  if (S.busy) return false;
  const saved = {};
  FIELDS.forEach((id) => { const el = document.getElementById(id); if (el) saved[id] = el.value; });
  setBusy(true, btn);
  try { await fn(); return true; }
  catch (e) {
    FIELDS.forEach((id) => { const el = document.getElementById(id); if (el && !el.value && saved[id]) el.value = saved[id]; });
    if (e && e.status === 409 && /concurren|version|changed since|stale/i.test(e.message || "")) { toast("This request changed while you were looking. Refreshed.", { type: "info" }); if (S.currentId) openRequest(S.currentId); }
    else toast(e.message || String(e), { type: "error" });
    return false;
  } finally {
    setBusy(false);
    if (S.pending) { const p = S.pending; S.pending = null; applyRemote(p); }
  }
}

function showView(v) {
  if (!v || !v.id) return;
  const same = S.currentId === v.id;
  S.currentId = v.id;
  $("#shell").classList.add("has-detail");
  if (!same) S.tab = "overview";
  setCurrent(v, { fresh: !same });
  if (!same) $("#detail").scrollTop = 0;
  const hash = `#/r/${encodeURIComponent(v.id)}`;
  if (!location.hash.startsWith(hash)) history.pushState(null, "", hash);
  if (S.view !== "inbox" && S.view !== "queue") route();
  if (!same || !liveCtl) startLive(v.id);
  if (isNarrow()) $("#detail").scrollTop = 0;
}

// ------------------------------------------------------------------ actions
const SUCCESS = {
  answer: "Answer saved", investigate: "Investigation complete", approve: "Change approved", execute: "Sandbox run finished",
  validate: "Outcome recorded", review: "Review recorded", prd: "PRD drafted", conflict: "Conflict raised", resolve: "Decision recorded",
  retry: "Sent back for investigation", merge: "Merged as duplicate",
};

async function doAction(name, b) {
  const d = S.current;
  if (!d || S.busy) return;
  const v = (id) => (document.getElementById(id) || {}).value;
  let body = {};
  switch (name) {
    case "answer": body = { text: v("answer") }; if (d.next_question && d.next_question.key) body.key = d.next_question.key; break;
    case "execute": body = { fault: b.dataset.fault === "1" }; break;
    case "validate": body = { accepted: b.dataset.ok === "1" }; break;
    case "review": body = { approved: b.dataset.ok === "1" }; break;
    case "conflict": body = { a: v("ca"), b: v("cb") }; break;
    case "resolve": body = { decision: v("decision") }; break;
    case "merge": body = { into: b.dataset.into }; break;
    default: body = {};
  }
  if (name === "approve" && !(await confirmApprove(d))) return;
  if (name === "execute" && !(await confirmExecute(d, body.fault))) return;
  if (name === "merge" && !(await confirmDialog({ title: `Merge into ${body.into}?`, body: `<p>${esc(d.id)} will be closed as a duplicate of <span class="mono">${esc(body.into)}</span>. The requester is kept informed on the original.</p>`, confirm: "Merge as duplicate" }))) return;
  await guard(async () => {
    const res = await api(`/api/requests/${encodeURIComponent(d.id)}/${name}`, body);
    if (res && res.id === d.id) setCurrent(res); else if (res && res.id) showView(res); else await openRequest(d.id);
    toast(SUCCESS[name] || "Done", { type: "success" });
    loadList().catch(() => {});
  }, b);
}

function confirmApprove(d) {
  const p = arr(d.proposals).slice(-1)[0] || {};
  const t = diffTotals(p.diff);
  const fp = String(p.fingerprint || "");
  return confirmDialog({
    title: "Approve this change?",
    sub: "Approval is bound to the exact artifacts below.",
    body: `<dl class="kv kv-dialog">
      <div><dt>Proposal</dt><dd class="mono">${esc(p.proposal_id || "—")}</dd></div>
      <div><dt>Summary</dt><dd>${esc(p.summary || "")}</dd></div>
      <div><dt>Diff</dt><dd><span class="num">${t.files} file${t.files === 1 ? "" : "s"}</span> · <span class="add-n">+${t.additions}</span> <span class="del-n">−${t.deletions}</span></dd></div>
      <div><dt>Fingerprint</dt><dd class="mono fp-full">sha256:${esc(fp)}</dd></div>
      <div><dt>Policy</dt><dd>Expires 30 minutes after approval · single use · invalidated if any artifact changes</dd></div>
    </dl>`,
    confirm: "Confirm approval",
  });
}

function confirmExecute(d, fault) {
  const a = activeApproval(d) || {};
  return confirmDialog({
    title: fault ? "Run with fault injection?" : "Apply & test in the sandbox?",
    sub: fault ? "Simulates a failing patch to exercise escalation." : "Applies the approved patch in an isolated temp-dir copy.",
    body: `<dl class="kv kv-dialog">
      <div><dt>Approval</dt><dd class="mono">${esc(a.approval_id || "—")}${a.by ? ` · ${esc(a.by)}` : ""}</dd></div>
      <div><dt>Expires</dt><dd>${esc(a.expires_at ? rel(a.expires_at) : "—")}</dd></div>
      <div><dt>Gate</dt><dd>Reproduction test must fail before and pass after the patch</dd></div>
      <div><dt>Access</dt><dd>No production access · sandbox only</dd></div>
    </dl>`,
    confirm: fault ? "Run with fault" : "Confirm & run",
    danger: !!fault,
  });
}

function runNextAction() {
  if (!S.current) { toast("Open a request first"); return; }
  const card = $("#detail .next");
  const btn = card && card.querySelector("[data-primary]");
  if (!btn) {
    const sw = card && card.querySelector("[data-switch]");
    toast(sw ? card.querySelector(".waiting-text").textContent.trim() : "No action available");
    return;
  }
  const input = card.querySelector(".na-form input");
  if (input && !input.value.trim()) { input.focus(); return; }
  btn.click();
}

async function runScenario(name) {
  await guard(async () => {
    const v = await api(`/api/demo/${encodeURIComponent(name)}`, {});
    closeNav();
    await loadList();
    if (v && v.id) { if (S.view !== "inbox" && S.view !== "queue") { S.view = "inbox"; } showView(v); }
    toast(`Scenario loaded · ${cap(name)}`, { type: "success" });
  }, document.querySelector(`[data-s="${CSS.escape(name)}"]`));
}

async function seed() {
  await guard(async () => {
    let n = 0;
    try {
      const res = await api("/api/demo/seed", {});
      n = Array.isArray(res) ? res.length : arr(res && (res.created || res.requests)).length;
    } catch (e) {
      if (e.status && e.status !== 404 && e.status !== 400) throw e;
      for (const s of S.meta.scenarios.filter((x) => x !== "seed")) { await api(`/api/demo/${encodeURIComponent(s)}`, {}); n++; }
    }
    closeNav();
    await loadList();
    toast(`Demo data loaded${n ? ` · ${n} requests` : ""}`, { type: "success" });
  }, document.querySelector("#scenarios [data-seed]"));
}

function openComposer() {
  closePalette();
  const dlg = openDialog(dialogFrame("New request",
    `<label class="field"><span>Describe the problem or need</span><textarea id="newText" class="input" rows="5" placeholder="e.g. The collections dashboard shows a higher total than finance…"></textarea></label>
     <p class="muted small composer-hint">${icon("sparkles")}The desk classifies it (bug, policy, feature), asks for missing context, then investigates read-only.</p>`,
    `<span class="muted small foot-hint"><kbd class="kbd">Ctrl</kbd> <kbd class="kbd">Enter</kbd> to create</span><button type="button" class="btn btn-secondary" data-close>Cancel</button><button type="button" class="btn btn-primary" data-create>${icon("plus")}<span>Create request</span></button>`,
    "Acting as " + actor()), { initialFocus: "#newText" });
  const submit = () => {
    const b = dlg.querySelector("[data-create]");
    guard(async () => {
      const v = await api("/api/requests", { text: $("#newText").value });
      closeDialog();
      await loadList();
      showView(v);
      toast(`Created ${v.id}`, { type: "success" });
    }, b);
  };
  dlg.querySelector("[data-create]").addEventListener("click", submit);
  dlg.querySelector("#newText").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); } });
}

function openShortcuts() {
  const rows = [
    ["Ctrl / ⌘ K", "Command palette"], ["/", "Filter requests"], ["j / k", "Next / previous request"], ["Enter", "Open selected"],
    ["Esc", "Close overlay · back"], ["c", "New request"], ["1 – 6", "Switch detail tab"], ["a", "Run next action"],
    ["s", "Toggle split / unified diff"], ["g i", "Go to inbox"], ["g q", "Go to my queue"], ["g m", "Go to metrics"], ["g a", "Go to audit"], ["?", "This sheet"],
  ];
  openDialog(dialogFrame("Keyboard shortcuts", `<dl class="shortcuts">${rows.map(([k, v]) => `<div><dt>${k.split(" ").map((x) => (x === "/" && k !== "/") || x === "–" ? `<span class="muted">${esc(x)}</span>` : `<kbd class="kbd">${esc(x)}</kbd>`).join(" ")}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`));
}

async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast("Copied to clipboard", { type: "success", timeout: 1800 }); }
  catch (e) { toast("Copy failed: clipboard unavailable", { type: "error" }); }
}

function jumpToEvidence(id) {
  const doJump = () => {
    const el = document.getElementById(`ev-${id}`);
    if (!el) { toast(`Evidence ${id} not found`); return; }
    el.scrollIntoView({ block: "center", behavior: reducedMotion() ? "auto" : "smooth" });
    el.classList.remove("flash");
    void el.offsetWidth;
    el.classList.add("flash");
    el.focus({ preventScroll: true });
  };
  if (S.tab !== "investigation") { setTab("investigation"); requestAnimationFrame(doJump); } else doJump();
}

// ------------------------------------------------------------------ metrics / audit pages
async function showMetrics() {
  const page = $("#page");
  page.innerHTML = renderMetrics(null, { loading: true });
  const m = await optional("/api/metrics");
  if (S.view !== "metrics") return;
  page.innerHTML = renderMetrics(m || deriveMetrics(S.list));
}

async function showAudit() {
  const page = $("#page");
  page.innerHTML = renderAudit(null, [], { loading: true });
  const recent = [...S.list].sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || ""))).slice(0, 12);
  const [verify, ...views] = await Promise.all([optional("/api/verify"), ...recent.map((r) => optional(`/api/requests/${encodeURIComponent(r.id)}`))]);
  if (S.view !== "audit") return;
  const events = views.filter(Boolean).flatMap((v) => arr(v.history).map((h) => ({ ...h, rid: v.id })))
    .sort((a, b) => String(b.ts).localeCompare(String(a.ts)) || b.seq - a.seq).slice(0, 60);
  page.innerHTML = renderAudit(verify, events);
}

// ------------------------------------------------------------------ nav drawer
function openNav() { $("#nav").classList.add("open"); $("#scrim").hidden = false; $("#navToggle").setAttribute("aria-expanded", "true"); }
function closeNav() { $("#nav").classList.remove("open"); $("#scrim").hidden = true; $("#navToggle").setAttribute("aria-expanded", "false"); }

// ------------------------------------------------------------------ palette items
function paletteItems() {
  const items = [];
  const d = S.current;
  if (d && canAct(d, actor())) {
    const btn = $("#detail .next [data-primary]");
    if (btn) items.push({ section: "Suggested", title: `Run next action: ${btn.textContent.trim()}`, icon: "zap", key: "a", keywords: "next action run do", run: runNextAction });
  }
  for (const r of S.list) items.push({ section: "Requests", title: r.text, sub: r.id, state: r.state, icon: "inbox", keywords: `${r.id} ${r.kind} ${r.state}`, run: () => select(r.id) });
  items.push(
    { section: "Actions", title: "New request", icon: "plus", key: "c", keywords: "create add", run: openComposer },
    { section: "Actions", title: "Load demo data", icon: "sparkles", keywords: "seed demo sample", run: seed },
  );
  if (d) items.push({ section: "Actions", title: `Copy ID ${d.id}`, icon: "copy", keywords: "copy id", run: () => copy(d.id) });
  items.push(
    { section: "Navigate", title: "Go to Inbox", icon: "inbox", key: "g i", run: () => go("#/inbox") },
    { section: "Navigate", title: "Go to My queue", icon: "queue", key: "g q", run: () => go("#/queue") },
    { section: "Navigate", title: "Go to Metrics", icon: "chart", key: "g m", run: () => go("#/metrics") },
    { section: "Navigate", title: "Go to Audit", icon: "audit", key: "g a", run: () => go("#/audit") },
  );
  for (const s of S.meta.scenarios.filter((x) => x !== "seed")) items.push({ section: "Demo", title: `Run scenario: ${cap(s)}`, icon: "play", keywords: `scenario demo ${s}`, run: () => runScenario(s) });
  for (const a of S.meta.actors) {
    const p = parseActor(a);
    if (a !== actor()) items.push({ section: "Switch role", title: `Act as ${cap(p.name)} (${p.role})`, icon: "user", keywords: `switch role ${p.role} ${p.name}`, run: () => { setActor(a); toast(`Acting as ${cap(p.name)} · ${p.role}`); } });
  }
  items.push(
    { section: "Preferences", title: "Toggle theme", icon: "moon", keywords: "dark light mode theme", run: toggleTheme },
    { section: "Preferences", title: "Keyboard shortcuts", icon: "keyboard", key: "?", run: openShortcuts },
  );
  return items;
}

// ------------------------------------------------------------------ keyboard
let gPending = 0;
function typing(el) {
  return el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

function moveCursor(delta) {
  if (!S.rows.length) return;
  let i = S.rows.findIndex((r) => r.id === S.currentId);
  i = i < 0 ? (delta > 0 ? 0 : S.rows.length - 1) : Math.min(S.rows.length - 1, Math.max(0, i + delta));
  const id = S.rows[i].id;
  select(id);
  requestAnimationFrame(() => document.getElementById(`row-${id}`)?.scrollIntoView({ block: "nearest" }));
}

function onKey(e) {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (paletteOpen()) closePalette(); else openPalette(); return; }
  if (paletteOpen()) return;
  if (dialogOpen()) {
    if (e.key === "Escape") { e.preventDefault(); closeDialog(); }
    else trapFocus(e, $("#dialog"));
    return;
  }
  if (e.key === "Escape" && $("#nav").classList.contains("open")) { closeNav(); return; }
  if (typing(e.target)) {
    if (e.key === "Escape") e.target.blur();
    return;
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (gPending && Date.now() - gPending < 1200) {
    gPending = 0;
    const dest = { i: "#/inbox", q: "#/queue", m: "#/metrics", a: "#/audit" }[k];
    if (dest) { e.preventDefault(); go(dest); }
    return;
  }
  const page = S.view === "metrics" || S.view === "audit";
  switch (k) {
    case "g": gPending = Date.now(); return;
    case "?": e.preventDefault(); openShortcuts(); return;
    case "/": e.preventDefault(); if (page) go("#/inbox"); if (isNarrow() && S.currentId) goBack(); setTimeout(() => $("#search").focus(), 0); return;
    case "c": e.preventDefault(); openComposer(); return;
    case "j": case "ArrowDown": if (page || (k === "ArrowDown" && !e.target.closest("#list"))) return; e.preventDefault(); moveCursor(1); return;
    case "k": case "ArrowUp": if (page || (k === "ArrowUp" && !e.target.closest("#list"))) return; e.preventDefault(); moveCursor(-1); return;
    case "Enter": if (e.target.closest("#list") && S.rows.length) { e.preventDefault(); const id = S.currentId || S.rows[0].id; select(id); setTimeout(() => $("#detail").focus(), 0); } return;
    case "Escape": if (isNarrow() && S.currentId) goBack(); return;
    case "a": if (S.current && !page) { e.preventDefault(); runNextAction(); } return;
    case "s": if (S.current && S.tab === "change") { e.preventDefault(); S.diffMode = S.diffMode === "split" ? "unified" : "split"; store.set("desk-diff", S.diffMode); renderDetailPane(); } return;
    default:
      if (/^[1-6]$/.test(k) && S.current && !page) { e.preventDefault(); setTab(TABS[+k - 1].id); }
  }
}

// ------------------------------------------------------------------ event wiring
function bind() {
  window.addEventListener("hashchange", route);
  window.addEventListener("popstate", route);
  document.addEventListener("keydown", onKey);
  $("#actor").addEventListener("change", () => setActor(actor()));
  $("#themeToggle").addEventListener("click", toggleTheme);
  $("#cmdkBtn").addEventListener("click", () => openPalette());
  $("#newBtn").addEventListener("click", openComposer);
  $("#shortcutsBtn").addEventListener("click", openShortcuts);
  $("#navToggle").addEventListener("click", () => ($("#nav").classList.contains("open") ? closeNav() : openNav()));
  $("#scrim").addEventListener("click", closeNav);
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => applyTheme(store.get("desk-theme")));

  $("#search").addEventListener("input", (e) => { S.filters.q = e.target.value; renderList(); });
  $("#search").addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "Enter") { e.preventDefault(); if (S.rows.length) { $("#list").focus(); if (!S.currentId || e.key === "Enter") select(S.rows[0].id); } }
  });

  $("#filters").addEventListener("click", (e) => {
    const f = S.filters, b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.fstatus) f.status = b.dataset.fstatus;
    else if (b.dataset.fkind !== undefined) f.kind = f.kind === b.dataset.fkind ? "" : b.dataset.fkind;
    else if (b.dataset.fprio) { if (f.priority.has(b.dataset.fprio)) f.priority.delete(b.dataset.fprio); else f.priority.add(b.dataset.fprio); }
    else if (b.dataset.frisk) f.atRisk = !f.atRisk;
    else if (b.hasAttribute("data-fclear")) clearFilters();
    renderList();
  });
  $("#filters").addEventListener("change", (e) => { if (e.target.id === "sortSel") { S.filters.sort = e.target.value; renderList(); } });

  $("#list").addEventListener("click", (e) => {
    const row = e.target.closest(".row[data-id]");
    if (row) { select(row.dataset.id); return; }
    if (e.target.closest("[data-seed]")) seed();
    else if (e.target.closest("[data-new]")) openComposer();
    else if (e.target.closest("[data-fclear]")) { clearFilters(); renderList(); }
    else { const s = e.target.closest("[data-s-empty]"); if (s) runScenario(s.dataset.sEmpty); }
  });

  $("#scenarios").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b || b.disabled) return;
    if (b.hasAttribute("data-seed")) seed(); else if (b.dataset.s) runScenario(b.dataset.s);
  });

  $("#detail").addEventListener("click", onDetailClick);
  $("#detail").addEventListener("keydown", (e) => {
    const tab = e.target.closest('[role="tab"]');
    if (tab && ["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
      e.preventDefault();
      const i = TABS.findIndex((t) => t.id === tab.dataset.tab);
      const n = e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : (i + (e.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
      setTab(TABS[n].id, true);
      return;
    }
    if (e.key === "Enter" && (e.target.id === "answer" || e.target.id === "decision")) {
      e.preventDefault();
      e.target.closest(".na-form")?.querySelector("[data-act]")?.click();
    }
  });

  $("#page").addEventListener("click", async (e) => {
    if (e.target.closest("[data-reverify]")) { await showAudit(); toast("Chain re-verified", { type: "success", timeout: 1800 }); }
  });

  $("#dialog").addEventListener("click", (e) => { if (e.target.closest("[data-close]")) closeDialog(); });
  $("#dialogOverlay").addEventListener("mousedown", (e) => { if (e.target === $("#dialogOverlay")) closeDialog(); });
}

function clearFilters() {
  Object.assign(S.filters, { kind: "", atRisk: false, q: "" });
  S.filters.priority.clear();
  $("#search").value = "";
}

function onDetailClick(e) {
  const t = e.target;
  const act = t.closest("[data-act]");
  if (act) { if (!act.disabled && !S.busy) doAction(act.dataset.act, act); return; }
  const tab = t.closest("[data-tab]");
  if (tab) { setTab(tab.dataset.tab); return; }
  const gt = t.closest("[data-goto-tab]");
  if (gt) { e.preventDefault(); setTab(gt.dataset.gotoTab); return; }
  const sw = t.closest("[data-switch]");
  if (sw) { const p = parseActor(sw.dataset.switch); setActor(sw.dataset.switch); toast(`Acting as ${cap(p.name)} · ${p.role}`, { timeout: 2000 }); return; }
  const cp = t.closest("[data-copy]");
  if (cp) { copy(cp.dataset.copy); return; }
  const ev = t.closest("[data-ev-ref]") || t.closest(".tl[data-ev]");
  if (ev) { jumpToEvidence(ev.dataset.evRef || ev.dataset.ev); return; }
  const dm = t.closest("[data-diff-mode]");
  if (dm) { S.diffMode = dm.dataset.diffMode; store.set("desk-diff", S.diffMode); renderDetailPane(); return; }
  if (t.closest("[data-back]")) { goBack(); return; }
  const ro = t.closest("[data-retry-open]");
  if (ro) { openRequest(ro.dataset.retryOpen); return; }
  const dec = t.closest("[data-dec]");
  if (dec) { e.preventDefault(); const el = document.getElementById(`dec-${dec.dataset.dec}`); if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); } }
}

init().catch((e) => toast("API unavailable: " + e.message, { type: "error", timeout: 8000 }));
