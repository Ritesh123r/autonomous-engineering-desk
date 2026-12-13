// Unified diff parser + unified/split renderer with line numbers.
import { esc, icon, arr } from "./util.js";

export function parseDiff(text) {
  const files = [];
  let file = null, hunk = null, oldNo = 0, newNo = 0;
  const lines = String(text || "").split("\n");
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i];
    if (l.startsWith("--- ") && (lines[i + 1] || "").startsWith("+++ ")) {
      const from = l.slice(4).replace(/^a\//, "");
      const to = lines[i + 1].slice(4).replace(/^b\//, "");
      file = { from, to, path: to === "/dev/null" ? from : to, isNew: from === "/dev/null", isDeleted: to === "/dev/null", hunks: [], additions: 0, deletions: 0 };
      files.push(file);
      hunk = null;
      i++;
      continue;
    }
    const m = l.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$/);
    if (m && file) {
      oldNo = +m[1]; newNo = +m[2];
      hunk = { header: l, context: m[3].trim(), rows: [] };
      file.hunks.push(hunk);
      continue;
    }
    if (!hunk) continue;
    if (l.startsWith("+")) { hunk.rows.push({ t: "add", n: newNo++, text: l.slice(1) }); file.additions++; }
    else if (l.startsWith("-")) { hunk.rows.push({ t: "del", o: oldNo++, text: l.slice(1) }); file.deletions++; }
    else if (l.startsWith("\\")) { /* "\ No newline at end of file" */ }
    else if (l === "" && i === lines.length - 1) { /* trailing newline */ }
    else { hunk.rows.push({ t: "ctx", o: oldNo++, n: newNo++, text: l.startsWith(" ") ? l.slice(1) : l }); }
  }
  return files;
}

const code = (t) => `<span class="code-text">${esc(t) || " "}</span>`;
const sign = { add: "+", del: "−", ctx: " " };

function unifiedRows(h) {
  return h.rows.map((r) => `<tr class="d-${r.t}"><td class="ln ln-old">${r.o ?? ""}</td><td class="ln ln-new">${r.n ?? ""}</td><td class="sg" aria-hidden="true">${sign[r.t]}</td><td class="cd">${code(r.text)}</td></tr>`).join("");
}

function splitRows(h) {
  const out = [];
  const rows = h.rows;
  for (let i = 0; i < rows.length;) {
    if (rows[i].t === "ctx") {
      const r = rows[i++];
      out.push([r, r]);
      continue;
    }
    const dels = [], adds = [];
    while (i < rows.length && rows[i].t === "del") dels.push(rows[i++]);
    while (i < rows.length && rows[i].t === "add") adds.push(rows[i++]);
    for (let k = 0; k < Math.max(dels.length, adds.length); k++) out.push([dels[k] || null, adds[k] || null]);
  }
  const cell = (r, side) => {
    if (!r) return `<td class="ln d-empty"></td><td class="cd d-empty"></td>`;
    const t = r.t === "ctx" ? "ctx" : r.t;
    return `<td class="ln d-${t}">${side === "old" ? r.o ?? "" : r.n ?? ""}</td><td class="cd d-${t}"><span class="sg-inline" aria-hidden="true">${sign[t]}</span>${code(r.text)}</td>`;
  };
  return out.map(([a, b]) => `<tr>${cell(a, "old")}${cell(b, "new")}</tr>`).join("");
}

export function renderDiff(diffText, { mode = "unified", filesMeta = [] } = {}) {
  const files = parseDiff(diffText);
  if (!files.length) return `<pre class="raw-diff">${esc(diffText)}</pre>`;
  const meta = new Map(arr(filesMeta).map((f) => [f.path, f]));
  return files.map((f, fi) => {
    const m = meta.get(f.path) || {};
    const adds = m.additions ?? f.additions, dels = m.deletions ?? f.deletions;
    const tag = f.isNew ? `<span class="file-tag file-new">new</span>` : f.isDeleted ? `<span class="file-tag file-del">deleted</span>` : "";
    const total = Math.max(1, adds + dels);
    const blocks = 5, addBlocks = Math.round((adds / total) * blocks);
    const delBlocks = dels ? blocks - addBlocks : 0;
    const bar = Array.from({ length: blocks }, (_, i) => `<i class="${i < addBlocks ? "b-add" : i < addBlocks + delBlocks ? "b-del" : ""}"></i>`).join("");
    const body = f.hunks.map((h) => {
      const head = `<tr class="d-hunk"><td colspan="4">${esc(h.header)}</td></tr>`;
      return head + (mode === "split" ? splitRows(h) : unifiedRows(h));
    }).join("");
    return `<section class="diff-file" id="file-${fi}">
      <header class="diff-file-head">
        ${icon("file")}<span class="diff-path" title="${esc(f.path)}">${esc(f.path)}</span>${tag}
        <span class="diff-stat"><span class="add-n">+${adds}</span><span class="del-n">−${dels}</span><span class="diff-bar" aria-hidden="true">${bar}</span></span>
      </header>
      <div class="diff-scroll"><table class="diff diff-${mode}" aria-label="Changes in ${esc(f.path)}">
        ${mode === "split" ? `<colgroup><col class="c-ln"><col><col class="c-ln"><col></colgroup>` : `<colgroup><col class="c-ln"><col class="c-ln"><col class="c-sg"><col></colgroup>`}
        <tbody>${body}</tbody></table></div>
    </section>`;
  }).join("");
}

export function diffTotals(diffText) {
  const files = parseDiff(diffText);
  return { files: files.length, additions: files.reduce((a, f) => a + f.additions, 0), deletions: files.reduce((a, f) => a + f.deletions, 0), list: files };
}
