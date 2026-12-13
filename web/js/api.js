// Thin fetch wrapper. POSTs carry the acting role in X-Actor; the server enforces every permission.
let actorFn = () => "";
export const setActorSource = (fn) => { actorFn = fn; };

export class ApiError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}

export async function api(path, body) {
  const opts = body === undefined
    ? { headers: { Accept: "application/json" } }
    : { method: "POST", headers: { "Content-Type": "application/json", "X-Actor": actorFn() }, body: JSON.stringify(body) };
  let res;
  try { res = await fetch(path, opts); }
  catch (e) { throw new ApiError("Network error: the desk server is unreachable.", 0); }
  const data = await res.json().catch(() => ({ error: res.ok ? "Invalid server response" : `${res.status} ${res.statusText}` }));
  if (!res.ok) throw new ApiError((data && data.error) || res.statusText || "Request failed", res.status);
  return data;
}

// For endpoints the backend may not have yet: resolves to null instead of throwing.
export async function optional(path) {
  try { return await api(path); } catch (e) { return null; }
}

// Server-sent events over fetch (EventSource cannot detect a 404 without logging a console error).
// Calls onUpdate(view) per `update` event. Resolves when the stream ends; rejects if unsupported.
export async function stream(path, onUpdate, signal) {
  const res = await fetch(path, { headers: { Accept: "text/event-stream" }, signal });
  const type = res.headers.get("content-type") || "";
  if (!res.ok || !type.includes("text/event-stream") || !res.body) {
    try { await res.body?.cancel(); } catch (e) { /* ignore */ }
    throw new ApiError("stream unavailable", res.status);
  }
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buf += dec.decode(value, { stream: true }).replace(/\r\n/g, "\n");
    let cut;
    while ((cut = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, cut);
      buf = buf.slice(cut + 2);
      let event = "message", data = "";
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) data += line.slice(5).replace(/^ /, "") + "\n";
      }
      if ((event === "update" || event === "message") && data.trim()) {
        try { onUpdate(JSON.parse(data)); } catch (e) { /* malformed frame: ignore */ }
      }
    }
  }
}
