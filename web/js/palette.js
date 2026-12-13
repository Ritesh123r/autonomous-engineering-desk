// Command palette (Ctrl/⌘K): fuzzy search across requests and context-aware commands.
import { esc, icon, fuzzy, $, short } from "./util.js";
import { trapFocus } from "./ui.js";
import { statePill } from "./domain.js";

let provider = () => [];
let items = [], active = 0, lastFocus = null;

export function initPalette(getItems) {
  provider = getItems;
  const input = $("#paletteInput"), ov = $("#paletteOverlay"), list = $("#paletteList");
  input.addEventListener("input", () => { active = 0; draw(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (e.key === "Enter") { e.preventDefault(); run(items[active]); }
    else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
  });
  $("#palette").addEventListener("keydown", (e) => trapFocus(e, $("#palette")));
  ov.addEventListener("mousedown", (e) => { if (e.target === ov) closePalette(); });
  list.addEventListener("click", (e) => {
    const o = e.target.closest("[data-pi]");
    if (o) run(items[+o.dataset.pi]);
  });
  list.addEventListener("mousemove", (e) => {
    const o = e.target.closest("[data-pi]");
    if (o && +o.dataset.pi !== active) { active = +o.dataset.pi; highlight(); }
  });
}

export const paletteOpen = () => !$("#paletteOverlay").hidden;

export function openPalette(prefill = "") {
  const ov = $("#paletteOverlay"), input = $("#paletteInput");
  lastFocus = document.activeElement;
  ov.hidden = false;
  requestAnimationFrame(() => ov.classList.add("open"));
  input.value = prefill;
  active = 0;
  draw();
  input.focus();
}

export function closePalette() {
  const ov = $("#paletteOverlay");
  if (ov.hidden) return;
  ov.classList.remove("open");
  ov.hidden = true;
  if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
}

function run(item) {
  if (!item) return;
  closePalette();
  setTimeout(() => item.run(), 0);
}

function move(d) {
  if (!items.length) return;
  active = (active + d + items.length) % items.length;
  highlight();
}

function highlight() {
  const list = $("#paletteList");
  list.querySelectorAll("[data-pi]").forEach((el) => {
    const on = +el.dataset.pi === active;
    el.classList.toggle("on", on);
    el.setAttribute("aria-selected", on);
    if (on) { el.scrollIntoView({ block: "nearest" }); $("#paletteInput").setAttribute("aria-activedescendant", el.id); }
  });
}

function draw() {
  const q = $("#paletteInput").value;
  const all = provider();
  let scored = all.map((it) => ({ it, s: q ? Math.max(fuzzy(q, it.title), fuzzy(q, it.keywords || "") - 5, it.sub ? fuzzy(q, it.sub) - 10 : -1) : 0 }));
  if (q) scored = scored.filter((x) => x.s >= 0).sort((a, b) => b.s - a.s);
  const order = ["Suggested", "Requests", "Actions", "Navigate", "Demo", "Switch role", "Preferences"];
  if (!q) scored.sort((a, b) => order.indexOf(a.it.section) - order.indexOf(b.it.section));
  const limited = [];
  const perSection = {};
  for (const x of scored) {
    perSection[x.it.section] = (perSection[x.it.section] || 0) + 1;
    if (!q && x.it.section === "Requests" && perSection.Requests > 5) continue;
    limited.push(x.it);
    if (limited.length >= 40) break;
  }
  items = limited;
  const list = $("#paletteList");
  if (!items.length) { list.innerHTML = `<div class="pal-empty">No results for “${esc(q)}”</div>`; return; }
  let html = "", sec = null;
  items.forEach((it, i) => {
    if (!q && it.section !== sec) { sec = it.section; html += `<div class="pal-sec" role="presentation">${esc(sec)}</div>`; }
    html += `<div class="pal-item${i === active ? " on" : ""}" role="option" id="pi-${i}" data-pi="${i}" aria-selected="${i === active}">
      <span class="pal-icon">${icon(it.icon || "arrow")}</span>
      <span class="pal-title">${esc(short(it.title, 80))}</span>
      ${it.state ? statePill(it.state) : it.sub ? `<span class="pal-sub">${esc(it.sub)}</span>` : ""}
      ${it.key ? `<kbd class="kbd">${esc(it.key)}</kbd>` : ""}
    </div>`;
  });
  list.innerHTML = html;
  highlight();
}
