// Metrics and Audit screens. Charts are hand-rolled inline SVG with text equivalents.
import { esc, icon, cap, label, pct, dur, num, arr, obj, avatar, parseActor, rel, clockTime, dayLabel } from "./util.js";
import { stateMeta, TERMINAL, statePill } from "./domain.js";
import { summary, eventIcon } from "./detail.js";

// Fallback when /api/metrics is missing: derive the counts we can from the list.
export function deriveMetrics(list) {
  const m = { total: list.length, by_state: {}, by_kind: {}, by_priority: {}, derived: true };
  for (const r of list) {
    m.by_state[r.state] = (m.by_state[r.state] || 0) + 1;
    if (r.kind) m.by_kind[r.kind] = (m.by_kind[r.kind] || 0) + 1;
    if (r.priority) m.by_priority[r.priority] = (m.by_priority[r.priority] || 0) + 1;
  }
  const closed = list.filter((r) => TERMINAL.has(r.state)).length;
  m.open_breaches = list.filter((r) => r.sla && r.sla.state === "breached" && !TERMINAL.has(r.state)).length;
  if (!list.some((r) => r.sla)) m.open_breaches = null;
  m.closed = closed;
  return m;
}

function tile(title, value, sub, tone = "", help = "") {
  return `<article class="kpi${tone ? ` kpi-${tone}` : ""}"${help ? ` title="${esc(help)}"` : ""}>
    <div class="kpi-label">${esc(title)}</div>
    <div class="kpi-value num">${esc(value)}</div>
    <div class="kpi-sub">${esc(sub)}</div>
  </article>`;
}

function hbars(title, entries, { cls = (k) => "", fmt = (k) => cap(k) } = {}) {
  const total = entries.reduce((a, [, v]) => a + v, 0);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  const rowH = 28, labelW = 150, w = 520, barW = w - labelW - 48;
  const h = Math.max(1, entries.length) * rowH;
  const id = title.replace(/\W+/g, "-").toLowerCase();
  if (!entries.length) return `<section class="card chart-card"><h3 class="card-title">${esc(title)}</h3><p class="muted small">No data yet.</p></section>`;
  return `<section class="card chart-card"><h3 class="card-title">${esc(title)}<span class="card-aside num">${total} total</span></h3>
    <svg class="chart hbars" viewBox="0 0 ${w} ${h}" role="img" aria-labelledby="${id}-t ${id}-d" preserveAspectRatio="xMinYMin meet">
      <title id="${id}-t">${esc(title)}</title>
      <desc id="${id}-d">${esc(entries.map(([k, v]) => `${fmt(k)}: ${v}`).join(", "))}</desc>
      ${entries.map(([k, v], i) => {
        const y = i * rowH, bw = Math.max(2, (v / max) * barW);
        return `<g transform="translate(0 ${y})"><text class="ch-label" x="0" y="${rowH / 2 + 4}">${esc(fmt(k))}</text>
          <rect class="ch-track" x="${labelW}" y="7" width="${barW}" height="14" rx="3"></rect>
          <rect class="ch-bar ${cls(k)}" x="${labelW}" y="7" width="${bw.toFixed(1)}" height="14" rx="3"></rect>
          <text class="ch-val" x="${labelW + bw + 8}" y="${rowH / 2 + 4}">${v}</text></g>`;
      }).join("")}
    </svg></section>`;
}

function throughput(days) {
  days = arr(days).map(obj);
  if (!days.length) return `<section class="card chart-card chart-wide"><h3 class="card-title">Throughput · last 7 days</h3><p class="muted small">Throughput data is not available from this server yet.</p></section>`;
  const w = 1000, h = 220, padL = 28, padB = 26, padT = 10;
  const max = Math.max(1, ...days.map((d) => Math.max(num(d.created) || 0, num(d.closed) || 0)));
  const ticks = [0, Math.ceil(max / 2), max];
  const slot = (w - padL) / days.length, bw = Math.min(28, slot / 4);
  const y = (v) => padT + (h - padT - padB) * (1 - v / max);
  const fmtDate = (s) => { const d = new Date(s); return isNaN(d) ? String(s) : d.toLocaleDateString(undefined, { weekday: "short" }); };
  return `<section class="card chart-card chart-wide"><h3 class="card-title">Throughput · last 7 days<span class="legend"><span class="lg lg-created"></span>Created<span class="lg lg-closed"></span>Closed</span></h3>
    <svg class="chart" viewBox="0 0 ${w} ${h}" role="img" aria-labelledby="tp-t tp-d">
      <title id="tp-t">Requests created and closed per day</title>
      <desc id="tp-d">${esc(days.map((d) => `${d.date}: ${d.created || 0} created, ${d.closed || 0} closed`).join("; "))}</desc>
      ${ticks.map((t) => `<line class="ch-grid" x1="${padL}" x2="${w}" y1="${y(t).toFixed(1)}" y2="${y(t).toFixed(1)}"></line><text class="ch-axis" x="${padL - 6}" y="${(y(t) + 4).toFixed(1)}" text-anchor="end">${t}</text>`).join("")}
      ${days.map((d, i) => {
        const cx = padL + slot * i + slot / 2, c = num(d.created) || 0, k = num(d.closed) || 0;
        return `<g><rect class="ch-bar ch-created" x="${(cx - bw - 1).toFixed(1)}" y="${y(c).toFixed(1)}" width="${bw.toFixed(1)}" height="${(h - padB - y(c)).toFixed(1)}" rx="2"><title>${esc(d.date)}: ${c} created</title></rect>
          <rect class="ch-bar ch-closed" x="${(cx + 1).toFixed(1)}" y="${y(k).toFixed(1)}" width="${bw.toFixed(1)}" height="${(h - padB - y(k)).toFixed(1)}" rx="2"><title>${esc(d.date)}: ${k} closed</title></rect>
          <text class="ch-axis" x="${cx.toFixed(1)}" y="${h - 8}" text-anchor="middle">${esc(fmtDate(d.date))}</text></g>`;
      }).join("")}
    </svg></section>`;
}

const STATE_ORDER = ["clarifying", "ready", "awaiting_approval", "pending_validation", "discovery", "awaiting_review", "blocked", "escalated", "resolved_no_change", "closed", "duplicate"];

export function renderMetrics(m, { loading = false } = {}) {
  if (loading) return `<div class="page"><header class="page-head"><h1>Metrics</h1></header><div class="kpis">${Array.from({ length: 8 }, () => `<div class="kpi skel-kpi"><div class="skel skel-sm"></div><div class="skel skel-title"></div></div>`).join("")}</div></div>`;
  m = obj(m);
  const byState = Object.entries(obj(m.by_state)).sort((a, b) => (STATE_ORDER.indexOf(a[0]) + 99) % 99 - (STATE_ORDER.indexOf(b[0]) + 99) % 99);
  const byPrio = ["P1", "P2", "P3", "P4"].filter((p) => obj(m.by_priority)[p] !== undefined).map((p) => [p, m.by_priority[p]]);
  const byKind = Object.entries(obj(m.by_kind));
  const breaches = num(m.open_breaches);
  const sla = num(m.sla_attainment);
  return `<div class="page">
    <header class="page-head"><div><h1>Metrics</h1><p class="muted">How the desk is performing${m.derived ? " · derived from the request list (metrics endpoint unavailable)" : ""}.</p></div></header>
    <div class="kpis" id="kpis">
      ${tile("Automation rate", pct(m.automation_rate), "closed without manual code", "", "Share of requests resolved by the desk end-to-end")}
      ${tile("MTTR p50", dur(m.mttr_p50_s), `p90 ${dur(m.mttr_p90_s)}`)}
      ${tile("MTTR p90", dur(m.mttr_p90_s), "time to resolve, 90th pct")}
      ${tile("Time to first response", dur(m.ttfr_p50_s), "median")}
      ${tile("Reopen rate", pct(m.reopen_rate), "validated then reopened", num(m.reopen_rate) > 0.1 ? "warn" : "")}
      ${tile("SLA attainment", pct(sla), "met within target", sla !== null && sla < 0.9 ? "warn" : sla !== null ? "ok" : "")}
      ${tile("Open breaches", breaches === null ? "—" : String(breaches), "SLA breached, still open", breaches ? "danger" : breaches === 0 ? "ok" : "")}
      ${tile("Approval wait p50", dur(m.approval_wait_p50_s), `${num(m.total) ?? 0} requests total`)}
    </div>
    <div class="charts">
      ${throughput(m.throughput_7d)}
      ${hbars("By state", byState, { cls: (k) => `tone-${stateMeta(k).tone}`, fmt: (k) => stateMeta(k).label })}
      ${hbars("By priority", byPrio, { cls: (k) => `prio-bar-${k.toLowerCase()}`, fmt: (k) => k })}
      ${byKind.length ? hbars("By kind", byKind) : ""}
    </div>
  </div>`;
}

export function renderAudit(verify, events, { loading = false } = {}) {
  const v = obj(verify);
  const verifyHtml = loading ? `<div class="skel skel-card"></div>` : verify === null
    ? `<section class="callout callout-muted">${icon("audit")}<div><strong>Chain verification unavailable</strong><p class="muted small">This server does not expose /api/verify yet.</p></div></section>`
    : v.ok
      ? `<section class="verify verify-ok">${icon("check", "verify-i")}<div><div class="verify-title">Audit chain intact</div><p class="muted small num">${esc(v.events ?? "?")} events verified · every event hash links to the previous one.</p></div><button type="button" class="btn btn-secondary btn-sm" data-reverify>${icon("history")}<span>Re-verify</span></button></section>`
      : `<section class="verify verify-bad">${icon("alert", "verify-i")}<div><div class="verify-title">Chain broken at seq ${esc(v.broken_at ?? "?")}</div><p class="small">The event log has been modified after it was written. Treat records after this point as untrusted.</p></div><button type="button" class="btn btn-secondary btn-sm" data-reverify>${icon("history")}<span>Re-verify</span></button></section>`;
  const evs = arr(events);
  const groups = [];
  for (const h of evs) {
    const day = dayLabel(h.ts);
    if (!groups.length || groups[groups.length - 1].day !== day) groups.push({ day, items: [] });
    groups[groups.length - 1].items.push(h);
  }
  return `<div class="page">
    <header class="page-head"><div><h1>Audit</h1><p class="muted">Append-only, hash-chained event log across all requests.</p></div></header>
    ${verifyHtml}
    <section class="card"><h3 class="card-title">${icon("history")}Recent events<span class="card-aside num">${evs.length}</span></h3>
      ${loading ? `<div class="skel skel-block"></div>` : evs.length ? `<div class="activity">${groups.map((g) => `<section class="act-group"><h4 class="act-day">${esc(g.day)}</h4><ol class="act-list">${g.items.map((h) => `<li class="act">
        ${avatar(h.actor || "system", "sm")}
        <div class="act-body"><div class="act-line"><span class="act-actor">${esc(parseActor(h.actor).name || "system")}</span><span class="act-type">${eventIcon(h.type)}${esc(label(h.type))}</span><a class="act-rid mono" href="#/r/${esc(h.rid)}">${esc(h.rid)}</a></div><div class="act-sum">${esc(summary(h))}</div></div>
        <div class="act-meta"><span class="num">#${esc(h.seq)}</span><time datetime="${esc(h.ts)}">${esc(clockTime(h.ts))}</time></div></li>`).join("")}</ol></section>`).join("")}</div>` : `<p class="muted small">No events yet.</p>`}
    </section>
  </div>`;
}
