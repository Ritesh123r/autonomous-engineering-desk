# HTTP API

Base URL: `http://127.0.0.1:8010`. JSON in and out, UTF-8. Identity comes from the `X-Actor: name:role` header
(roles: `requester`, `engineer`, `approver`, `owner`). That is demo-grade and is **not** authentication.

Errors always look like `{"error": "human readable message"}` with a meaningful status:
`400` bad body, `403` role/permission/policy, `404` unknown route/request/scenario, `409` invalid transition,
failed precondition or concurrency conflict, `413` body over 64 KiB, `500` unexpected.

Timestamps are ISO-8601 UTC with seconds (`2026-12-13T10:15:00+00:00`).

## Reads

### `GET /api/health`
```json
{"status": "ok", "production_access": false, "llm": "off", "version": "0.3.0"}
```
`llm` is `"on"` when `ANTHROPIC_API_KEY` is set and `DESK_LLM` is not `off`.

### `GET /api/requests`
Most recently updated first.
```json
[
  {
    "id": "REQ-1A2B3C4D",
    "text": "The collection dashboard is showing incorrect numbers.",
    "kind": "bug",
    "state": "awaiting_approval",
    "requester": "alex",
    "created_at": "2026-12-13T09:00:00+00:00",
    "updated_at": "2026-12-13T09:04:00+00:00",
    "priority": "P3",
    "sla": {"state": "ok", "due_at": "2026-12-16T09:00:00+00:00", "target": "resolve"},
    "duplicate_of": null,
    "needs": ["approver"]
  }
]
```

### `GET /api/requests/{id}`
The full request view. Fields (existing fields kept, new fields marked *):

| field | notes |
|---|---|
| `id, text, requester, created_at, updated_at, state, version, kind, confidence, rationale` | |
| `classifications[]` | each has `source: "rules" \| "llm"` * |
| `facts{}`, `next_question {key, text, source*} \| null`, `allowed_next[]` | |
| `priority*` `"P1".."P4"`, `impact*`, `urgency*` (`"high" \| "medium" \| "low"`) | impact × urgency matrix |
| `sla*` `{state, due_at, target}` | `state ∈ ok, at_risk, breached, paused, met`; `target ∈ respond, resolve` |
| `needs*` | roles who can act next, e.g. `["approver"]`; `[]` when terminal |
| `next_action*` | `{action, label, role}` or `null`; `action` is the POST action name |
| `evidence[]` | `{id*: "E1", probe, source, observation, kind, data, ts}` (ids stable by order) |
| `hypotheses[]` | `{id: "H1", statement, status: confirmed\|rejected\|open, confidence: 0..1, supports: ["E1"], contradicts: ["E3"], basis, ts}` ranked by confidence within a run |
| `hypotheses_explanation*` | `{text, source}` or `null` |
| `plan*` | `[{id: "P1", title, status: pending\|running\|done\|failed\|skipped}]` (latest run) |
| `steps*` | `[{id: "S1", name, tool, status: running\|done\|failed, started_at, finished_at, duration_ms, summary, error, plan_id}]` |
| `similar*` | `[{id, text, state, score}]`, top 3, score ≥ 0.35 |
| `duplicate_of*`, `links*` | `links: [{kind: "linked", request_id, note, ts}]` |
| `proposals[]` | `{proposal_id, summary, diff, fingerprint, base, test_module, hypothesis_id*, files_changed*: [{path, additions, deletions}]}` (file bodies are never returned) |
| `approvals[]` | `{approval_id, proposal_id, fingerprint, expires_at, status: active\|consumed, by, ts, provenance*: {proposal_id, fingerprint, hypothesis_id, test_run_seq, base}}` |
| `policy_evaluations*` | `[{allow, policy_version, results: [{rule, description, passed, detail}], ts}]` |
| `test_runs[]` | `{phase, expect, passed, command, output, runs*: [bool], flaky*: bool, seq*, ts}` |
| `prds[]` | `{version, content, diff_from_previous*: [keys], ts}` — see PRD v2 below |
| `decisions*` | `[{id: "D1", conflict_id, decision, by, ts}]` |
| `conflicts[], reviews[], history[]` | unchanged |

Example (abridged):
```json
{
  "id": "REQ-1A2B3C4D",
  "state": "awaiting_approval",
  "priority": "P3", "impact": "medium", "urgency": "medium",
  "sla": {"state": "ok", "due_at": "2026-12-16T09:00:00+00:00", "target": "resolve"},
  "needs": ["approver"],
  "next_action": {"action": "approve", "label": "Approve change", "role": "approver"},
  "evidence": [{"id": "E1", "probe": "sql", "source": "ledger.accounts by status", "observation": "...", "kind": "observed_data", "data": {}, "ts": "..."}],
  "hypotheses": [
    {"id": "H1", "statement": "Non-active (cancelled/settled) accounts are included in the dashboard total.",
     "status": "confirmed", "confidence": 0.86, "supports": ["E1", "E2", "E3"], "contradicts": [], "basis": "..."},
    {"id": "H2", "statement": "Stale cache or data lag.", "status": "rejected", "confidence": 0.08,
     "supports": [], "contradicts": ["E2"], "basis": "..."}
  ],
  "plan": [{"id": "P1", "title": "Query ledger totals by status", "status": "done"}],
  "steps": [{"id": "S1", "name": "Query ledger totals by status", "tool": "sql", "status": "done",
             "started_at": "...", "finished_at": "...", "duration_ms": 3, "summary": "3 rows", "error": null, "plan_id": "P1"}],
  "similar": [{"id": "REQ-9F8E7D6C", "text": "Dashboard totals look wrong", "state": "closed", "score": 0.52}],
  "proposals": [{"proposal_id": "CHG-1234ABCD", "summary": "...", "diff": "--- a/dashboard.py ...",
                 "fingerprint": "sha256hex", "files_changed": [{"path": "dashboard.py", "additions": 2, "deletions": 2}]}],
  "approvals": [{"approval_id": "APR-...", "status": "active", "by": "jordan:approver",
                 "provenance": {"proposal_id": "CHG-1234ABCD", "fingerprint": "...", "hypothesis_id": "H1",
                                "test_run_seq": 31, "base": {"dashboard.py": "sha256hex"}}}],
  "decisions": []
}
```

#### PRD v2 (`prds[-1].content`)
```json
{
  "version": 2,
  "problem": "We need AI to improve agent productivity.",
  "users": "Collections agents during delinquency calls.",
  "baseline": "Average handling time is 14 minutes.",
  "goals": ["Reduce average handling time without lowering QA score."],
  "non_goals": ["Changing calling-hours policy or compliance controls."],
  "options": [{"title": "Call summarisation", "pros": ["..."], "cons": ["..."]}],
  "success_metrics": [{"metric": "Average handling time", "baseline": "14", "target": "12.6 (-10%) in a 4-week pilot"}],
  "constraints": [{"text": "Show 90 days of history only.", "decision_id": "D1"}],
  "risks": ["..."],
  "open_questions": ["Which option to pilot first?"],
  "evidence_refs": ["E1", "E2", "E3"],
  "source": "rules"
}
```
`prds[-1].diff_from_previous` lists the top-level content keys that changed versus the previous version
(present only when `version > 1`).

### `GET /api/requests/{id}/stream`
Server-Sent Events (`Content-Type: text/event-stream`). On connect:
```
event: update
data: {...full request view...}

```
Another `update` is sent whenever new events are appended for that request (polled every ~0.5 s by version).
`: keepalive` comments are sent every 15 s. Unknown request → `404` JSON before the stream starts.

### `GET /api/metrics`
All derived from the event log; any value is `null` when there is no data for it.
```json
{
  "total": 12,
  "by_state": {"closed": 3, "awaiting_approval": 2},
  "by_kind": {"bug": 6, "policy": 3, "feature": 3},
  "by_priority": {"P2": 3, "P3": 6, "P4": 3},
  "automation_rate": 0.67,
  "reopen_rate": 0.25,
  "ttfr_p50_s": 600,
  "mttr_p50_s": 86400, "mttr_p90_s": 172800,
  "approval_wait_p50_s": 1800,
  "sla_attainment": 0.8,
  "open_breaches": 1,
  "throughput_7d": [{"date": "2026-12-07", "created": 2, "closed": 1}]
}
```
Definitions: *first response* = first plan/step/evidence event, or leaving `ready`. *Resolved* = reaching
`closed` or `resolved_no_change`. *Automation rate* = resolved requests never escalated ÷ resolved.
*Reopen rate* = rejected validations ÷ validations. *SLA attainment* = resolved within the resolve target ÷ resolved.

### `GET /api/verify`
```json
{"ok": true, "events": 214, "broken_at": null}
```
Recomputes the SHA-256 hash chain over the whole event log; `broken_at` is the first bad `seq`.

### `GET /api/scenarios`
`{"scenarios": ["dashboard_bug", ..., "seed"], "actors": ["alex:requester", ...]}`

## Commands (`POST`, JSON body, `X-Actor` required)

| route | body | who |
|---|---|---|
| `/api/requests` | `{text}` | anyone |
| `/api/requests/{id}/answer` | `{text, key?}` | anyone (requester normally) |
| `/api/requests/{id}/investigate` | `{}` | anyone |
| `/api/requests/{id}/approve` | `{}` | approver, not the requester; policy-checked |
| `/api/requests/{id}/execute` | `{fault?: bool}` | engineer, approver |
| `/api/requests/{id}/validate` | `{accepted: bool, note?}` | original requester |
| `/api/requests/{id}/retry` | `{}` | engineer, approver |
| `/api/requests/{id}/prd` | `{}` | engineer, owner |
| `/api/requests/{id}/conflict` | `{a, b}` | anyone |
| `/api/requests/{id}/resolve` | `{decision}` | owner |
| `/api/requests/{id}/review` | `{approved: bool, note?}` | owner |
| `/api/requests/{id}/merge` | `{into}` | requester or engineer; only from `clarifying`/`ready` |
| `/api/demo/{name}` | `{}` | no actor needed |

Every command returns the updated request view. `merge` closes the request with reason
`Duplicate of {into}` and records a `linked` note on the target. `POST /api/demo/seed` creates ~12 requests
across states, priorities and timestamps and returns the last one's view plus `seeded: [ids]`.
