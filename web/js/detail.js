// Request detail: header, stepper, next-action card and the six tabs. Pure render functions → HTML strings.
import { esc, label, cap, icon, arr, obj, num, avatar, rel, clockTime, dayLabel, short, ms, parseActor, toDate } from "./util.js";
import { statePill, prioBadge, slaChip, kindIcon, stepperModel, needsFor, canAct, activeApproval, roleLabel, ROLE_PEOPLE, TERMINAL } from "./domain.js";
import { renderDiff, diffTotals } from "./diff.js";

export const TABS = [
  { id: "overview", label: "Overview" },
  { id: "investigation", label: "Investigation" },
  { id: "change", label: "Change" },
  { id: "tests", label: "Tests" },
  { id: "prd", label: "PRD" },
  { id: "activity", label: "Activity" },
];

const TOOL_ICONS = { sql: "database", code: "code", logs: "file", log: "file", runtime: "play", policy: "shield", test: "flask", tests: "flask", sandbox: "terminal", investigation: "search", similar: "layers", llm: "sparkles", classify: "sparkles" };
const toolIcon = (t) => icon(TOOL_ICONS[String(t || "").toLowerCase()] || "cog");

export function evidenceOf(d) {
  return arr(d.evidence).map((e, i) => ({ ...obj(e), id: (e && e.id) || `E${i + 1}` }));
}
function hypothesesOf(d) {
  const conf = { confirmed: 0.9, likely: 0.7, plausible: 0.5, open: 0.4, unconfirmed: 0.35, rejected: 0.1, refuted: 0.1 };
  return arr(d.hypotheses).map((h, i) => {
    h = obj(h);
    const c = num(h.confidence) ?? conf[h.status] ?? 0.5;
    return { ...h, id: h.id || `H${i + 1}`, confidence: c > 1 ? c / 100 : c };
  }).sort((a, b) => b.confidence - a.confidence);
}
function stepsOf(d) {
  if (arr(d.steps).length) return arr(d.steps).map(obj);
  return evidenceOf(d).map((e) => ({ id: e.id, name: e.probe ? `${cap(e.probe)} probe` : "Probe", tool: e.probe, status: e.kind === "probe_error" ? "failed" : "done", summary: e.source, finished_at: e.ts, evidence: e.id }));
}

export function lastReason(d) {
  const s = [...arr(d.history)].reverse().find((h) => h && h.type === "state_changed");
  return s && s.data ? s.data.reason || "" : "";
}

// ---------------- Header + stepper
function header(d) {
  const conf = num(d.confidence);
  return `<header class="d-head">
    <div class="d-crumbs">
      <button type="button" class="icon-btn back-btn" data-back aria-label="Back to list">${icon("back")}</button>
      <button type="button" class="id-chip" data-copy="${esc(d.id)}" title="Copy ID">${esc(d.id)}${icon("copy")}</button>
      ${d.duplicate_of ? `<span class="chip chip-muted">${icon("merge")}Duplicate of ${esc(d.duplicate_of)}</span>` : ""}
      <span class="d-updated">Updated ${esc(rel(d.updated_at || d.created_at))}</span>
    </div>
    <h1 class="d-title">${esc(d.text)}</h1>
    <div class="d-meta">
      ${statePill(d.state)}
      <span class="meta-item kind-${esc(d.kind)}">${kindIcon(d.kind)}${esc(cap(d.kind || "unclassified"))}${conf !== null ? `<span class="meta-sub">${Math.round(conf * 100)}%</span>` : ""}</span>
      ${d.priority ? prioBadge(d.priority, true) : ""}
      ${slaChip(d.sla)}
      <span class="meta-item">${avatar(`${d.requester}:requester`, "xs")}${esc(d.requester || "unknown")}</span>
      <span class="meta-item meta-muted" title="${esc(d.created_at)}">${icon("clock")}Opened ${esc(rel(d.created_at))}</span>
    </div>
  </header>`;
}

function stepper(d) {
  const steps = stepperModel(d);
  const cur = steps.findIndex((s) => s.status === "current" || s.status === "blocked");
  return `<ol class="stepper" aria-label="Workflow progress">${steps.map((s, i) => {
    const ic = s.status === "done" ? icon("check") : s.status === "blocked" ? icon("alert") : s.status === "skipped" ? "" : `<span class="step-num">${i + 1}</span>`;
    const sr = s.status === "current" ? " (current step)" : s.status === "done" ? " (done)" : s.status === "blocked" ? " (needs attention)" : s.status === "skipped" ? " (skipped)" : "";
    return `<li class="step step-${s.status}"${i === cur ? ' aria-current="step"' : ""}><span class="step-dot">${ic}</span><span class="step-label">${esc(s.label)}${s.note ? `<span class="step-note">${esc(s.note)}</span>` : ""}<span class="sr-only">${sr}</span></span></li>`;
  }).join("")}</ol>`;
}

// ---------------- Next action
const btn = (act, text, { extra = "", cls = "btn-primary", primary = false, ic = "" } = {}) =>
  `<button type="button" class="btn ${cls}" data-act="${act}"${primary ? " data-primary" : ""} ${extra}>${ic ? icon(ic) : ""}<span>${esc(text)}</span></button>`;

function conflictForm() {
  return `<details class="inline-form conflict-form">
    <summary>${icon("alert")}Raise a requirements conflict</summary>
    <div class="form-grid">
      <label class="field"><span>Requirement A</span><input id="ca" class="input" placeholder="e.g. Agents see full payment history" autocomplete="off"></label>
      <label class="field"><span>Contradicting requirement B</span><input id="cb" class="input" placeholder="e.g. Agents never see history beyond 90 days" autocomplete="off"></label>
    </div>
    <div class="form-actions">${btn("conflict", "Raise conflict", { cls: "btn-secondary" })}</div>
  </details>`;
}

function actionFor(d, actor) {
  const active = activeApproval(d);
  const reason = lastReason(d);
  switch (d.state) {
    case "clarifying": {
      const q = d.next_question || {};
      const n = num(d.questions_remaining);
      return { tone: "attention", eyebrow: "Context needed", title: q.text || "Answer the clarifying question", body: `<p class="na-text">The desk needs a little more context before it can investigate${n ? ` · ${n} question${n > 1 ? "s" : ""} left` : ""}.</p>`,
        form: `<div class="na-form"><label class="sr-only" for="answer">Your answer</label><input id="answer" class="input input-lg" placeholder="Type your answer…" autocomplete="off">${btn("answer", "Save", { primary: true })}</div>` };
    }
    case "ready":
      return { tone: "attention", eyebrow: "Ready", title: "Run the investigation", body: `<p class="na-text">Runs read-only probes (SQL, code, logs, policy) against the target app and forms ranked hypotheses.</p>`, form: `<div class="na-actions">${btn("investigate", "Investigate", { primary: true, ic: "search" })}</div>` };
    case "awaiting_approval":
      if (active) {
        return { tone: "attention", eyebrow: "Approved", title: "Approved — apply in the sandbox", body: `<p class="na-text">Approval <span class="mono">${esc(active.approval_id)}</span> by ${esc(active.by)}${active.expires_at ? `, expires ${esc(rel(active.expires_at))}` : ""}. Runs the patch and the reproduction test in an isolated sandbox.</p>`,
          form: `<div class="na-actions">${btn("execute", "Apply & test", { primary: true, ic: "play" })}${btn("execute", "Apply with fault injection", { extra: 'data-fault="1"', cls: "btn-secondary btn-danger-text", ic: "zap" })}</div>` };
      }
      return { tone: "attention", eyebrow: "Approval required", title: "Approve this exact change", body: `<p class="na-text">Review the <a href="#" data-goto-tab="change">Change</a> tab. Approval is bound to the fingerprint of these artifacts, expires after 30 minutes and is single-use.</p>`,
        form: `<div class="na-actions">${btn("approve", "Approve change", { primary: true, ic: "check" })}</div>` };
    case "pending_validation":
      return { tone: "attention", eyebrow: "Requester validation", title: "Confirm the fix works for you", body: `<p class="na-text">Tests pass in the sandbox. Only ${esc(d.requester)} (the original requester) can confirm.</p>`,
        form: `<div class="na-actions">${btn("validate", "Confirm fixed", { extra: 'data-ok="1"', primary: true, ic: "check" })}${btn("validate", "Reopen", { extra: 'data-ok="0"', cls: "btn-secondary" })}</div>` };
    case "discovery":
      return { tone: "attention", eyebrow: "Product discovery", title: "Draft the PRD", body: `<p class="na-text">Generates a PRD from captured facts, evidence and recorded decisions.</p>`, form: `<div class="na-actions">${btn("prd", "Draft PRD", { primary: true, ic: "file" })}</div>`, extra: conflictForm() };
    case "awaiting_review":
      return { tone: "attention", eyebrow: "Owner review", title: "Review the PRD", body: `<p class="na-text">See the <a href="#" data-goto-tab="prd">PRD</a> tab, then approve or send it back.</p>`,
        form: `<div class="na-actions">${btn("review", "Approve PRD", { extra: 'data-ok="1"', primary: true, ic: "check" })}${btn("review", "Send back", { extra: 'data-ok="0"', cls: "btn-secondary" })}</div>`, extra: conflictForm() };
    case "blocked": {
      const open = arr(d.conflicts).filter((c) => c && c.status === "open");
      return { tone: "danger", eyebrow: "Owner decision required", title: "Resolve contradictory requirements",
        body: open.map((c) => `<div class="conflict-pair"><div><span class="cp-tag">A</span>${esc(c.a)}</div><div class="cp-vs">vs</div><div><span class="cp-tag">B</span>${esc(c.b)}</div></div>`).join(""),
        form: `<div class="na-form"><label class="sr-only" for="decision">Decision</label><input id="decision" class="input input-lg" placeholder="Record the decision…" autocomplete="off">${btn("resolve", "Record decision", { primary: true })}</div>` };
    }
    case "escalated":
      return { tone: "danger", eyebrow: "Escalated", title: reason || "Needs an engineer", body: `<p class="na-text">Automation stopped safely. Send it back to investigation once you have looked at the evidence and test output.</p>`, form: `<div class="na-actions">${btn("retry", "Send back for investigation", { primary: true, cls: "btn-secondary", ic: "history" })}</div>` };
    case "duplicate":
      return { tone: "done", eyebrow: "Duplicate", title: d.duplicate_of ? `Merged into ${d.duplicate_of}` : "Merged as a duplicate", body: d.duplicate_of ? `<p class="na-text"><a href="#/r/${esc(d.duplicate_of)}">Open ${esc(d.duplicate_of)}</a></p>` : "" };
    case "resolved_no_change":
      return { tone: "done", eyebrow: "Resolved · no change", title: reason || "No code change was needed", body: `<p class="na-text">See the Investigation tab for the evidence behind this outcome.</p>` };
    case "closed":
      return { tone: "done", eyebrow: "Closed", title: reason || "Done", body: `<p class="na-text">This request is closed. The full audit trail is in Activity.</p>` };
    default:
      return { tone: "progress", eyebrow: cap(d.state), title: reason || cap(d.state), body: "" };
  }
}

export function nextCard(d, actor, actors) {
  const a = actionFor(d, actor);
  if (TERMINAL.has(d.state) || !a.form) {
    return `<section class="next next-${a.tone}" aria-label="Status">
      <div class="na-icon">${icon(a.tone === "done" ? "check" : "clock")}</div>
      <div class="na-main"><div class="na-eyebrow">${esc(a.eyebrow)}</div><h2 class="na-title">${esc(a.title)}</h2>${a.body}</div>
    </section>`;
  }
  const needs = needsFor(d);
  const allowed = canAct(d, actor);
  const me = parseActor(actor);
  const who = needs.length ? needs.map((r) => `<span class="who">${avatar(`${ROLE_PEOPLE[r] || r}:${r}`, "xs", r, true)}${esc(roleLabel(r))}</span>`).join('<span class="who-or">or</span>') : "";
  let actionArea;
  if (allowed) {
    actionArea = a.form;
  } else {
    let target = needs.map((r) => arr(actors).find((x) => parseActor(x).role === r)).find(Boolean);
    if (d.state === "pending_validation" && d.requester) target = arr(actors).find((x) => parseActor(x).name === d.requester) || target;
    const t = parseActor(target);
    actionArea = `<div class="waiting">
      <div class="waiting-text">${icon("pause")}<span>Waiting on <strong>${esc(cap(t.role || needs[0] || "another role"))}</strong>. You are acting as ${esc(me.name)} (${esc(me.role)}).</span></div>
      ${target ? `<button type="button" class="btn btn-secondary btn-sm" data-switch="${esc(target)}">${avatar(target, "xs", "", true)}<span>Switch to ${esc(cap(t.name))}</span></button>` : ""}
    </div>`;
  }
  return `<section class="next next-${a.tone}${allowed ? " next-yours" : ""}" aria-label="Next action">
    <div class="na-icon">${icon(a.tone === "danger" ? "alert" : allowed ? "zap" : "pause")}</div>
    <div class="na-main">
      <div class="na-top"><div class="na-eyebrow">${esc(a.eyebrow)}${allowed ? `<span class="na-you">Your move</span>` : ""}</div>${who ? `<div class="na-who"><span class="na-who-l">Needs</span>${who}</div>` : ""}</div>
      <h2 class="na-title">${esc(a.title)}</h2>
      ${a.body}
      ${actionArea}
      ${a.extra || ""}
    </div>
  </section>`;
}

// ---------------- Tabs
function empty(title, text = "", ic = "inbox") {
  return `<div class="empty-block">${icon(ic)}<div><div class="empty-title">${esc(title)}</div>${text ? `<div class="empty-text">${esc(text)}</div>` : ""}</div></div>`;
}

function overview(d) {
  const facts = Object.entries(obj(d.facts));
  const cls = arr(d.classifications).map(obj);
  const latest = cls[cls.length - 1] || (d.kind ? { kind: d.kind, confidence: d.confidence, rationale: d.rationale } : null);
  const similar = arr(d.similar).map(obj);
  const impact = [["Priority", d.priority ? prioBadge(d.priority, true) : ""], ["Impact", d.impact ? esc(cap(d.impact)) : ""], ["Urgency", d.urgency ? esc(cap(d.urgency)) : ""], ["SLA", slaChip(d.sla)]].filter(([, v]) => v);
  return `<div class="grid-2">
    <section class="card">
      <h3 class="card-title">${icon("file")}Captured facts</h3>
      ${facts.length ? `<dl class="facts">${facts.map(([k, v]) => `<div><dt>${esc(cap(k))}</dt><dd>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</dd></div>`).join("")}</dl>` : empty("No facts captured yet", "Answers to clarifying questions appear here.")}
    </section>
    <section class="card">
      <h3 class="card-title">${icon("sparkles")}Classification</h3>
      ${latest ? `<div class="cls-row">${kindIcon(latest.kind)}<strong>${esc(cap(latest.kind))}</strong>${num(latest.confidence) !== null ? `<span class="meter" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.round(latest.confidence * 100)}" aria-label="Confidence"><span class="meter-fill w-${Math.round(latest.confidence * 20) * 5}"></span></span><span class="num">${Math.round(latest.confidence * 100)}%</span>` : ""}</div>
        <p class="muted small">${esc(latest.rationale || "")}</p>` : empty("Not classified")}
      ${impact.length ? `<dl class="kv">${impact.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl>` : ""}
    </section>
  </div>
  <section class="card">
    <h3 class="card-title">${icon("layers")}Similar requests</h3>
    ${similar.length ? `<ul class="similar">${similar.map((s) => `<li>
        <a href="#/r/${esc(s.id)}" class="sim-link"><span class="mono muted">${esc(s.id)}</span><span class="sim-text">${esc(s.text)}</span></a>
        ${statePill(s.state)}
        ${num(s.score) !== null ? `<span class="num muted small" title="Similarity">${Math.round((s.score > 1 ? s.score / 100 : s.score) * 100)}% match</span>` : ""}
        ${!TERMINAL.has(d.state) && s.id !== d.id ? `<button type="button" class="btn btn-ghost btn-sm" data-act="merge" data-into="${esc(s.id)}">${icon("merge")}<span>Merge as duplicate</span></button>` : ""}
      </li>`).join("")}</ul>` : empty("No similar requests found", Array.isArray(d.similar) ? "Nothing in the inbox looks like this one." : "Similarity detection is not available on this server yet.", "layers")}
  </section>`;
}

function investigation(d) {
  const ev = evidenceOf(d), hyps = hypothesesOf(d), steps = stepsOf(d), plan = arr(d.plan).map(obj);
  const running = steps.filter((s) => s.status === "running").length;
  const doneN = steps.filter((s) => ["done", "succeeded", "ok", "passed"].includes(s.status)).length;
  if (!ev.length && !hyps.length && !steps.length && !plan.length) {
    return empty("Not investigated yet", d.state === "clarifying" ? "The investigation starts once the clarifying questions are answered." : "Run the investigation from the next-action card.", "search");
  }
  const planHtml = plan.length ? `<section class="card"><h3 class="card-title">${icon("list")}Plan</h3><ul class="plan">${plan.map((p) => `<li class="plan-${esc(p.status)}"><span class="plan-box">${["done", "completed"].includes(p.status) ? icon("check") : p.status === "running" ? '<span class="spinner"></span>' : ""}</span><span>${esc(p.title)}</span><span class="muted small">${esc(label(p.status))}</span></li>`).join("")}</ul></section>` : "";
  const stepsHtml = `<section class="card">
    <h3 class="card-title">${icon("terminal")}Steps<span class="card-aside num">${doneN}/${steps.length} complete${running ? ` · ${running} running` : ""}</span></h3>
    <ol class="timeline">${steps.map((s) => {
      const st = String(s.status || "done");
      const tone = ["failed", "error"].includes(st) ? "fail" : st === "running" ? "run" : ["pending", "queued"].includes(st) ? "todo" : "ok";
      const d2 = num(s.duration_ms) !== null ? ms(s.duration_ms) : "";
      const evId = s.evidence || (arr(s.evidence_ids)[0]);
      return `<li class="tl tl-${tone}"${evId ? ` data-ev="${esc(evId)}"` : ""}>
        <span class="tl-icon">${tone === "run" ? '<span class="spinner"></span>' : toolIcon(s.tool)}</span>
        <div class="tl-body"><div class="tl-row"><span class="tl-name">${esc(s.name || s.tool || "Step")}</span>${s.tool ? `<span class="tool-tag">${esc(s.tool)}</span>` : ""}<span class="tl-dur num">${esc(d2)}</span></div>
        ${s.summary ? `<div class="tl-sum">${esc(s.summary)}</div>` : ""}${tone === "run" ? '<div class="shimmer" aria-hidden="true"></div>' : ""}</div>
        <span class="tl-status">${tone === "fail" ? icon("x") : tone === "ok" ? icon("check") : ""}<span class="sr-only">${esc(st)}</span></span>
      </li>`;
    }).join("")}</ol></section>`;
  const hypHtml = `<section class="card">
    <h3 class="card-title">${icon("sparkles")}Hypotheses<span class="card-aside">ranked by confidence</span></h3>
    ${hyps.length ? `<div class="hyps">${hyps.map((h, i) => {
      const c = Math.round(h.confidence * 100);
      const tone = ["confirmed", "supported"].includes(h.status) ? "ok" : ["rejected", "refuted"].includes(h.status) ? "no" : "maybe";
      const chips = (ids, kind) => arr(ids).map((id) => `<button type="button" class="ev-chip ev-${kind}" data-ev-ref="${esc(id)}" title="${kind === "sup" ? "Supports" : "Contradicts"} · jump to evidence">${kind === "sup" ? "+" : "−"} ${esc(id)}</button>`).join("");
      return `<article class="hyp hyp-${tone}">
        <div class="hyp-top"><span class="hyp-rank num">${esc(h.id)}</span><span class="hyp-status hs-${tone}">${icon(tone === "ok" ? "check" : tone === "no" ? "x" : "clock")}${esc(cap(h.status || "open"))}</span>
          <span class="meter meter-wide" role="meter" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${c}" aria-label="Confidence ${c}%"><span class="meter-fill w-${Math.round(c / 5) * 5}"></span></span><span class="num hyp-c">${c}%</span></div>
        <p class="hyp-stmt">${esc(h.statement)}</p>
        ${h.basis ? `<p class="hyp-basis">${esc(h.basis)}</p>` : ""}
        ${arr(h.supports).length || arr(h.contradicts).length ? `<div class="hyp-chips">${chips(h.supports, "sup")}${chips(h.contradicts, "con")}</div>` : ""}
      </article>`;
    }).join("")}</div>` : empty("No hypotheses yet")}
  </section>`;
  const evHtml = `<section class="card">
    <h3 class="card-title">${icon("database")}Evidence<span class="card-aside num">${ev.length} item${ev.length === 1 ? "" : "s"}</span></h3>
    ${ev.length ? `<ol class="evidence">${ev.map((e) => `<li class="ev" id="ev-${esc(e.id)}" tabindex="-1">
      <span class="ev-id mono">${esc(e.id)}</span>
      <span class="ev-icon">${toolIcon(e.probe)}</span>
      <div class="ev-body"><div class="ev-head"><span class="ev-probe">${esc(e.probe)}</span><span class="ev-src mono">${esc(e.source)}</span><span class="ev-kind">${esc(label(e.kind))}</span></div>
      <p class="ev-obs">${esc(e.observation)}</p>
      ${e.data && Object.keys(obj(e.data)).length ? `<details class="raw"><summary>View raw</summary><pre>${esc(JSON.stringify(e.data, null, 2))}</pre></details>` : ""}</div>
    </li>`).join("")}</ol>` : empty("No evidence yet")}
  </section>`;
  return `<div class="inv-grid"><div class="inv-col">${planHtml}${hypHtml}${evHtml}</div><div class="inv-col">${stepsHtml}</div></div>`;
}

function change(d, mode) {
  const proposals = arr(d.proposals).map(obj);
  const p = proposals[proposals.length - 1];
  if (!p) {
    const why = d.state === "resolved_no_change" ? `No change, because this request was resolved without code: ${lastReason(d) || "see the evidence"}.` : arr(d.prds).length || d.kind === "feature" ? "Product requests produce a PRD rather than a code change." : "A change is proposed after a successful investigation.";
    return empty("No change proposed", why, "code");
  }
  const t = diffTotals(p.diff);
  const approvals = arr(d.approvals).map(obj);
  const fp = String(p.fingerprint || "");
  const fpShort = fp ? `sha256:${fp.slice(0, 6)}…${fp.slice(-4)}` : "";
  return `<section class="card change-head">
      <div class="ch-top">
        <div><div class="muted small mono">${esc(p.proposal_id)}</div><h3 class="ch-title">${esc(p.summary)}</h3></div>
        ${fp ? `<button type="button" class="fp-chip" data-copy="${esc(fp)}" title="Copy full fingerprint">${icon("shield")}<span class="mono">${esc(fpShort)}</span>${icon("copy")}</button>` : ""}
      </div>
      <div class="ch-stats"><span>${icon("file")}${t.files} file${t.files === 1 ? "" : "s"} changed</span><span class="add-n">+${t.additions}</span><span class="del-n">−${t.deletions}</span>
        <div class="seg" role="group" aria-label="Diff layout"><button type="button" class="seg-btn" data-diff-mode="unified" aria-pressed="${mode === "unified"}">Unified</button><button type="button" class="seg-btn" data-diff-mode="split" aria-pressed="${mode === "split"}">Split</button></div>
      </div>
    </section>
    ${approvals.length ? `<section class="card attest">${approvals.map((a) => {
      const prov = obj(a.provenance);
      const rows = [["Approved by", esc(a.by)], ["Status", esc(cap(a.status))], ["Expires", a.expires_at ? `${esc(rel(a.expires_at))} <span class="muted">(${esc(clockTime(a.expires_at))})</span>` : ""], ...Object.entries(prov).map(([k, v]) => [cap(k), `<span class="mono">${esc(typeof v === "object" ? JSON.stringify(v) : v)}</span>`])].filter(([, v]) => v);
      return `<div class="attest-item"><div class="attest-head">${icon("audit")}<strong>Approval ${esc(a.approval_id)}</strong><span class="chip chip-${a.status === "active" ? "ok" : "muted"}">${esc(label(a.status))}</span></div><dl class="kv">${rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${v}</dd></div>`).join("")}</dl></div>`;
    }).join("")}</section>` : ""}
    <div class="diff-wrap">${renderDiff(p.diff, { mode, filesMeta: p.files_changed })}</div>`;
}

function tests(d) {
  const runs = arr(d.test_runs).map(obj);
  if (!runs.length) return empty("No test runs yet", "A reproduction test runs before the patch (must fail) and after it (must pass).", "flask");
  return `<div class="runs">${runs.map((t, i) => {
    const ok = !!t.passed;
    const asExpected = t.expect ? (t.expect === "fail" ? !ok : ok) : ok;
    return `<article class="run run-${ok ? "pass" : "fail"}">
      <header class="run-head"><span class="verdict v-${ok ? "pass" : "fail"}">${icon(ok ? "check" : "x")}${ok ? "PASS" : "FAIL"}</span>
        <span class="run-phase">${esc(cap(t.phase))}</span>
        ${t.expect ? `<span class="chip ${asExpected ? "chip-ok" : "chip-danger"}">expected ${esc(t.expect)} · ${asExpected ? "as expected" : "unexpected"}</span>` : ""}
        <span class="muted small run-ts">${esc(clockTime(t.ts))}</span></header>
      ${t.command ? `<div class="run-cmd mono">${icon("terminal")}${esc(t.command)}</div>` : ""}
      ${t.output ? `<details class="run-out"${i === runs.length - 1 && !ok ? " open" : ""}><summary>Output</summary><pre>${esc(t.output)}</pre></details>` : ""}
    </article>`;
  }).join("")}</div>`;
}

function listItems(v) {
  return arr(v).map((x) => (typeof x === "object" && x ? x.text || x.title || JSON.stringify(x) : x));
}

function prd(d) {
  const prds = arr(d.prds).map(obj);
  const p = prds[prds.length - 1];
  const conflicts = arr(d.conflicts).map(obj), decisions = arr(d.decisions).map(obj);
  if (!p) return empty("No PRD yet", d.kind === "feature" ? "Draft a PRD from the next-action card once discovery starts." : "PRDs are produced for product requests.", "file") + conflictsBlock(conflicts, decisions);
  const c = obj(p.content);
  const changed = new Set(arr(p.diff_from_previous).map((x) => (typeof x === "string" ? x : obj(x).field || obj(x).section)).filter(Boolean));
  const mark = (k) => (changed.has(k) && p.version > 1 ? `<span class="changed" title="Changed since v${p.version - 1}">changed since v${p.version - 1}</span>` : "");
  const section = (key, title, inner) => (inner ? `<section class="prd-sec${changed.has(key) ? " prd-changed" : ""}"><h3>${esc(title)}${mark(key)}</h3>${inner}</section>` : "");
  const para = (v) => (v ? `<p>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</p>` : "");
  const ul = (v) => { const xs = listItems(v); return xs.length ? `<ul>${xs.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""; };
  const options = arr(c.options).map((o) => (typeof o === "object" && o ? o : { title: o }));
  const optionsHtml = options.length ? `<div class="options">${options.map((o, i) => `<div class="option"><div class="opt-title"><span class="opt-n">${i + 1}</span>${esc(String(o.title || "").replace(/^Option \d+:\s*/, ""))}</div>${arr(o.pros).length ? `<div class="opt-l"><span class="pro">Pros</span>${esc(arr(o.pros).join(" · "))}</div>` : ""}${arr(o.cons).length ? `<div class="opt-l"><span class="con">Cons</span>${esc(arr(o.cons).join(" · "))}</div>` : ""}</div>`).join("")}</div>` : "";
  let metrics = arr(c.success_metrics).map(obj);
  const metricsHtml = metrics.length
    ? `<table class="table"><thead><tr><th>Metric</th><th>Baseline</th><th>Target</th></tr></thead><tbody>${metrics.map((m) => `<tr><td>${esc(m.metric)}</td><td class="num">${esc(m.baseline)}</td><td class="num strong">${esc(m.target)}</td></tr>`).join("")}</tbody></table>`
    : c.success_metric ? `<p class="callout callout-ok">${icon("flag")}<span>${esc(c.success_metric)}</span></p>` : "";
  const decById = new Map(decisions.map((x) => [x.id, x]));
  const cons = arr(c.constraints).map((x) => (typeof x === "object" && x ? x : { text: x }));
  const consHtml = cons.length ? `<ul class="constraints">${cons.map((x) => `<li>${icon("shield")}<span>${esc(x.text)}</span>${x.decision_id ? `<a href="#dec-${esc(x.decision_id)}" class="dec-link" data-dec="${esc(x.decision_id)}">${esc(x.decision_id)}${decById.get(x.decision_id) ? ` · ${esc(decById.get(x.decision_id).by || "")}` : ""}</a>` : ""}</li>`).join("")}</ul>` : "";
  const versions = prds.map((x) => `<span class="ver${x === p ? " ver-on" : ""}">v${esc(x.version)}</span>`).join("");
  return `<article class="prd card">
    <header class="prd-head"><div><div class="muted small">Product requirements</div><h2 class="prd-title">${esc(short(c.problem || d.text, 90))}</h2></div><div class="vers" aria-label="Versions">${versions}</div></header>
    ${section("problem", "Problem", para(c.problem))}
    ${section("users", "Users", para(c.users))}
    ${section("baseline", "Baseline", para(c.baseline))}
    ${section("goals", "Goals", ul(c.goals))}
    ${section("non_goals", "Non-goals", ul(c.non_goals))}
    ${section("options", "Options", optionsHtml)}
    ${section("success_metrics", "Success metrics", metricsHtml)}
    ${section("available_metrics", "Available metrics", ul(c.available_metrics))}
    ${section("constraints", "Constraints", consHtml)}
    ${section("risks", "Risks", ul(c.risks))}
    ${section("open_questions", "Open questions", ul(c.open_questions))}
    ${section("evidence_refs", "Evidence", arr(c.evidence_refs).length ? `<div class="hyp-chips">${arr(c.evidence_refs).map((id) => `<button type="button" class="ev-chip ev-sup" data-ev-ref="${esc(id)}">${esc(id)}</button>`).join("")}</div>` : "")}
  </article>${conflictsBlock(conflicts, decisions)}`;
}

function conflictsBlock(conflicts, decisions) {
  if (!conflicts.length && !decisions.length) return "";
  return `<section class="card"><h3 class="card-title">${icon("alert")}Conflicts &amp; decisions</h3><ul class="conflicts">${conflicts.map((c) => {
    const dec = decisions.find((x) => x.conflict_id === c.conflict_id);
    return `<li${dec ? ` id="dec-${esc(dec.id)}"` : ""}><div class="cf-head"><span class="mono muted">${esc(c.conflict_id)}</span><span class="chip ${c.status === "open" ? "chip-danger" : "chip-ok"}">${esc(label(c.status))}</span></div>
      <div class="conflict-pair"><div><span class="cp-tag">A</span>${esc(c.a)}</div><div class="cp-vs">vs</div><div><span class="cp-tag">B</span>${esc(c.b)}</div></div>
      ${c.decision ? `<div class="decision">${icon("check")}<span><strong>Decision:</strong> ${esc(c.decision)}${dec ? ` <span class="muted">— ${esc(dec.by)}, ${esc(rel(dec.ts))}</span>` : ""}</span></div>` : ""}</li>`;
  }).join("")}</ul></section>`;
}

// One-line summaries for audit events (used by Activity, live feed and Audit screen).
export function summary(h) {
  const x = obj(h.data), join = (...p) => p.filter((v) => v !== undefined && v !== null && v !== "").join(" · ");
  switch (h.type) {
    case "evidence_added": return join(x.probe, x.source);
    case "test_run": return join(label(x.phase), x.passed === undefined ? "" : x.passed ? "PASS" : "FAIL");
    case "hypothesis_recorded": return join(x.status, short(x.statement));
    case "classified": return join(label(x.kind), typeof x.confidence === "number" ? Math.round(x.confidence * 100) + "%" : "");
    case "fact_captured": return join(x.key, short(x.value));
    case "approval_granted": case "approval_consumed": return join(x.approval_id, x.proposal_id);
    case "conflict_raised": return join(x.conflict_id, `“${short(x.a)}” vs “${short(x.b)}”`);
    case "conflict_resolved": return join(x.conflict_id, short(x.decision));
    case "request_created": return short(x.text);
    case "state_changed": return join(x.to ? `→ ${label(x.to)}` : "", x.reason);
    case "step_started": return join(x.id, x.name, x.tool);
    case "step_finished": return join(x.id, x.status, x.summary, x.error);
    case "plan_proposed": return Array.isArray(x.steps) ? `${x.steps.length} planned steps` : "";
    case "hypotheses_explained": return short(x.text);
    case "change_proposed": return join(x.proposal_id, short(x.summary));
    case "prd_generated": return join(x.version ? `v${x.version}` : "");
    default: return x.reason || x.summary || "";
  }
}

const EVENT_ICONS = { request_created: "plus", classified: "sparkles", fact_captured: "file", evidence_added: "database", hypothesis_recorded: "sparkles", change_proposed: "code", approval_granted: "audit", approval_consumed: "audit", test_run: "flask", state_changed: "arrow", conflict_raised: "alert", conflict_resolved: "check", prd_generated: "file", outcome_validated: "check", merged: "merge" };
export const eventIcon = (t) => icon(EVENT_ICONS[t] || "history");

function activity(d) {
  const hist = [...arr(d.history)].map(obj).reverse();
  if (!hist.length) return empty("No activity yet", "", "history");
  const groups = [];
  for (const h of hist) {
    const day = dayLabel(h.ts);
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(h);
  }
  return `<div class="activity">${groups.map((g) => `<section class="act-group"><h3 class="act-day">${esc(g.day)}</h3><ol class="act-list">${g.items.map((h) => `<li class="act act-${esc(h.type)}">
    ${avatar(h.actor || "system", "sm")}
    <div class="act-body"><div class="act-line"><span class="act-actor">${esc(parseActor(h.actor).name || "system")}</span><span class="act-type">${eventIcon(h.type)}${esc(label(h.type))}${h.type === "state_changed" && h.data && h.data.to ? ` <span class="act-to">→ ${esc(label(h.data.to))}</span>` : ""}</span></div>
    <div class="act-sum">${esc(summary(h))}</div></div>
    <div class="act-meta"><span class="num">#${esc(h.seq)}</span><time datetime="${esc(h.ts)}" title="${esc(h.ts)}">${esc(clockTime(h.ts))}</time></div>
  </li>`).join("")}</ol></section>`).join("")}</div>`;
}

export function tabBody(d, tab, ctx) {
  switch (tab) {
    case "overview": return overview(d);
    case "investigation": return investigation(d);
    case "change": return change(d, ctx.diffMode);
    case "tests": return tests(d);
    case "prd": return prd(d);
    default: return activity(d);
  }
}

function tabCount(d, id) {
  const n = { investigation: evidenceOf(d).length, change: arr(d.proposals).length ? diffTotals(arr(d.proposals).slice(-1)[0].diff).files : 0, tests: arr(d.test_runs).length, prd: arr(d.prds).length, activity: arr(d.history).length }[id];
  return n ? `<span class="tab-count num">${n}</span>` : "";
}

export function renderDetail(d, ctx) {
  const tab = ctx.tab;
  return `<div class="d-inner">
    ${header(d)}
    ${stepper(d)}
    ${nextCard(d, ctx.actor, ctx.actors)}
    <div class="tabs" role="tablist" aria-label="Request details">${TABS.map((t, i) => `<button type="button" role="tab" id="tab-${t.id}" aria-controls="tabpanel" aria-selected="${t.id === tab}" tabindex="${t.id === tab ? 0 : -1}" data-tab="${t.id}" aria-keyshortcuts="${i + 1}"><span>${esc(t.label)}</span>${tabCount(d, t.id)}</button>`).join("")}</div>
    <div class="tabpanel" id="tabpanel" role="tabpanel" aria-labelledby="tab-${esc(tab)}" tabindex="0">${tabBody(d, tab, ctx)}</div>
  </div>`;
}

export function detailSkeleton() {
  return `<div class="d-inner skel-wrap" aria-hidden="true"><div class="skel skel-sm"></div><div class="skel skel-title"></div><div class="skel skel-line"></div><div class="skel skel-stepper"></div><div class="skel skel-card"></div><div class="skel skel-line"></div><div class="skel skel-block"></div></div>`;
}

export function detailEmpty(hasRequests) {
  return `<div class="d-empty"><div class="d-empty-inner">
    <div class="d-empty-mark" aria-hidden="true">${icon("inbox")}</div>
    <h2>${hasRequests ? "Select a request" : "Nothing here yet"}</h2>
    <p class="muted">${hasRequests ? "Pick a request from the list, or use j / k to move and Enter to open." : "Create a request, or load demo data to explore the full workflow."}</p>
    <div class="d-empty-keys"><span><kbd class="kbd">c</kbd> New request</span><span><kbd class="kbd">Ctrl K</kbd> Command palette</span><span><kbd class="kbd">?</kbd> Shortcuts</span></div>
  </div></div>`;
}

export { toDate };
