// Toasts and modal dialogs with focus management.
import { esc, icon, $, reducedMotion } from "./util.js";

export function toast(message, { type = "info", action = null, timeout = 4200 } = {}) {
  const host = $("#toasts");
  const el = document.createElement("div");
  el.className = `toast toast-${type}`;
  const ic = type === "error" ? "alert" : type === "success" ? "check" : "zap";
  el.innerHTML = `${icon(ic, "toast-i")}<span class="toast-msg">${esc(message)}</span>`;
  if (action) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "toast-action";
    b.textContent = action.label;
    b.addEventListener("click", () => { action.fn(); dismiss(); });
    el.appendChild(b);
  }
  const close = document.createElement("button");
  close.type = "button";
  close.className = "toast-close";
  close.setAttribute("aria-label", "Dismiss");
  close.innerHTML = icon("x");
  close.addEventListener("click", () => dismiss());
  el.appendChild(close);
  host.appendChild(el);
  while (host.children.length > 4) host.firstElementChild.remove();
  requestAnimationFrame(() => el.classList.add("in"));
  let timer = setTimeout(dismiss, timeout);
  el.addEventListener("mouseenter", () => clearTimeout(timer));
  el.addEventListener("mouseleave", () => { timer = setTimeout(dismiss, 1800); });
  function dismiss() {
    clearTimeout(timer);
    el.classList.remove("in");
    setTimeout(() => el.remove(), reducedMotion() ? 0 : 180);
  }
  return dismiss;
}

// ---- Dialog
let lastFocus = null;
let onCloseCb = null;

export function openDialog(html, { onClose, initialFocus, wide = false } = {}) {
  const ov = $("#dialogOverlay"), dlg = $("#dialog");
  if (ov.hidden) lastFocus = document.activeElement;
  dlg.className = `dialog${wide ? " dialog-wide" : ""}`;
  dlg.innerHTML = html;
  ov.hidden = false;
  requestAnimationFrame(() => ov.classList.add("open"));
  onCloseCb = onClose || null;
  const target = (initialFocus && dlg.querySelector(initialFocus)) || dlg.querySelector("textarea, input, [data-autofocus], button:not(.dialog-x)") || dlg;
  setTimeout(() => target.focus(), 0);
  return dlg;
}

export function closeDialog(result) {
  const ov = $("#dialogOverlay");
  if (ov.hidden) return;
  ov.classList.remove("open");
  ov.hidden = true;
  $("#dialog").innerHTML = "";
  const cb = onCloseCb; onCloseCb = null;
  if (cb) cb(result);
  if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
}

export const dialogOpen = () => !$("#dialogOverlay").hidden;

export function trapFocus(e, container) {
  if (e.key !== "Tab") return;
  const f = Array.from(container.querySelectorAll("button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])")).filter((x) => !x.disabled && x.offsetParent !== null);
  if (!f.length) return;
  const first = f[0], last = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

export function dialogFrame(title, body, footer = "", sub = "") {
  return `<div class="dialog-head"><div><h2 id="dialogTitle">${esc(title)}</h2>${sub ? `<p class="dialog-sub">${esc(sub)}</p>` : ""}</div><button type="button" class="icon-btn dialog-x" data-close aria-label="Close">${icon("x")}</button></div>
  <div class="dialog-body">${body}</div>${footer ? `<div class="dialog-foot">${footer}</div>` : ""}`;
}

// Confirm dialog. `body` is trusted HTML assembled by callers with esc().
export function confirmDialog({ title, sub = "", body = "", confirm = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    const dlg = openDialog(
      dialogFrame(title, body, `<button type="button" class="btn btn-secondary" data-close>Cancel</button><button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" data-confirm data-autofocus>${esc(confirm)}</button>`, sub),
      { onClose: (r) => resolve(r === true), initialFocus: "[data-confirm]" },
    );
    dlg.querySelector("[data-confirm]").addEventListener("click", () => closeDialog(true));
  });
}
