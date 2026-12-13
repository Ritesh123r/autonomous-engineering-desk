# Architecture

```text
UI / HTTP ──► service (commands) ──► validate against projection ──► append events ──► SQLite (append-only)
                    │                                                        │
                    ├─► playbooks (classify, required facts)                 └─► projection.fold() ─► Request view
                    ├─► triage (priority, SLA) · similar (TF-IDF) · policy (rules table)
                    ├─► investigations ─► Run (plan + timed steps) ─► probes (read-only) ─► target_app
                    ├─► remediation ─► sandbox (temp copy, unittest, 3x runs)
                    └─► llm (optional wording/ranking assist, deterministic fallback)
reads: view / list / metrics (folds) · /verify (hash chain) · /stream (SSE, polls store version)
```

## Module map

Dependencies point inwards: `api → app → domain`, and `app → infra`. `domain/` does no I/O.

| Layer | Module | Responsibility |
|---|---|---|
| domain | `desk/domain/models.py` | `State`, `TRANSITIONS`, `can_transition`, `ROLES`, `Actor`, `Request` view, error types (`Forbidden`, `InvalidTransition`, `Precondition`, `ConcurrencyConflict`) |
| domain | `desk/domain/projection.py` | `fold(events)` rebuilds a `Request` from its event stream |
| domain | `desk/domain/playbooks.py` | `classify` (weighted signals), `PLAYBOOKS` (required facts per kind), `missing_facts` |
| domain | `desk/domain/triage.py` | `assess` (impact × urgency → P1–P4), `sla`, `active_seconds` (clock paused while waiting on the requester) |
| domain | `desk/domain/policy.py` | `RULES` (approval policy as data, `POLICY_VERSION`) and `evaluate` |
| app | `desk/app/service.py` | `Desk`: every command (`create`, `answer`, `investigate`, `approve`, `execute`, `validate`, `retry`, `generate_prd`, `raise_conflict`, `resolve_conflict`, `review`, `merge`) and read (`view`, `list`, `metrics`, `verify`) |
| app | `desk/app/investigations.py` | `investigate_bug` / `investigate_policy` / `investigate_feature`, hypothesis ranking (`score`, `confirmable`), `build_prd`, `prd_diff`, `REPEATS = 3` |
| app | `desk/app/runs.py` | `Run`: plan + timed `step`s, evidence and hypothesis events |
| app | `desk/app/remediation.py` | `missing_status_filter` (patch + reproduction test + `fingerprint`), `broken_variant` (fault injection) |
| app | `desk/app/similar.py` | TF-IDF `rank` for duplicate detection |
| app | `desk/app/metrics.py` | `compute` folds the whole log into `/api/metrics` |
| app | `desk/app/evals.py` | `run_case`, `score`, `main` for `python -m desk eval` |
| app | `desk/app/demos.py` | the five scenarios plus `seed` (backdated varied requests) |
| infra | `desk/infra/events.py` | `EventStore` (SQLite, `BEGIN IMMEDIATE` + `expected_version`), `chain_hash`, `verify`, legacy migration |
| infra | `desk/infra/probes.py` | read-only `sql` (`mode=ro`, single SELECT), `code_search`, `log_search`, `read_json` |
| infra | `desk/infra/sandbox.py` | `call` / `run_tests` in a temp copy of the target via subprocess with timeout |
| infra | `desk/infra/llm.py` | optional Anthropic Messages API client (`enabled`, `structured`, `text_field`), returns `None` on any failure |
| infra | `desk/infra/fixtures.py` | `ensure_seeded` creates the deterministic target ledger |
| infra | `desk/infra/clock.py` | patchable `now`, `shifted` for backdated seeding |
| api | `desk/api/server.py` | stdlib `ThreadingHTTPServer`: JSON routes, SSE stream, static UI, body limit, security headers/CSP |
| ui | `web/index.html`, `web/js/*.js`, `web/css/*.css` | no-build ES modules: inbox, detail tabs, diff viewer, metrics, ⌘K palette (`palette.js`), role switcher, dark mode |

## Principles

1. **State is derived.** The `events` table is the only source of truth. `fold()` rebuilds a request from its events, which gives a complete audit trail and replay.
2. **One transition table.** `models.TRANSITIONS` lists every legal move, and `service._move` rejects anything else.
3. **Evidence before action.** Investigations only read. SQL opens the ledger with `mode=ro` and accepts a single SELECT. Target code runs only in a temporary copy.
4. **Approval binds to bytes.** An approval records the proposal's SHA-256 fingerprint over the exact files. Execution recomputes it, checks expiry (30 min), checks that the target file hasn't changed since the proposal, and consumes the approval.
5. **Separation of duties.** Requesters can't approve their own change. Only approvers approve, engineers or approvers execute, owners resolve conflicts and accept PRDs, and only the requester validates the outcome.
6. **Optimistic concurrency.** `EventStore.append(..., expected_version)` checks the stream version under `BEGIN IMMEDIATE`, so concurrent commands can't both pass a precondition.
7. **Honest failure.** A reproduction test must fail before the patch and pass after it. Any test failure escalates, with the output kept as evidence.
8. **Evidence-cited hypotheses.** Bug investigations rank ≥2 hypotheses by supporting vs contradicting evidence ids. Only the top one can be confirmed, and only with ≥2 supporting items from distinct probes and no contradictions. No confirmed hypothesis, no patch.
9. **Flakiness guard.** The reproduction runs 3× before the patch (all must fail) and the full suite 3× after (all must pass). Mixed results set `flaky: true` and escalate.
10. **Policy as data.** `domain/policy.py` holds a declarative rules table (approver role, separation of duties, confirmed hypothesis, evidence count, failing reproduction, max diff size, protected paths). Every approval attempt records `policy_evaluated`; a denial is logged and returns 403.
11. **Approval provenance.** An approval binds `{proposal_id, fingerprint, hypothesis_id, test_run_seq, base}`. Execute re-checks every field; if the hypothesis, reproduction run or base changed, the approval is unusable.
12. **Tamper-evident log.** Each event stores `prev_hash` and `hash = sha256(prev_hash ␟ type ␟ actor ␟ data ␟ ts)`, chained over the whole log in `seq` order. Pre-0.3 databases are migrated (columns added, chain backfilled) on startup. `GET /api/verify` reports the first broken `seq`.
13. **LLM is optional and advisory.** `infra/llm.py` (urllib, `claude-sonnet-5-5`, tool-use JSON) is only used for classification assist, clarifying-question phrasing, hypothesis-ranking explanations and PRD problem text. It never approves, executes or writes patches. Any error or missing key falls back to rules; events record `source: "llm" | "rules"`.

## Request lifecycle

```text
clarifying | ready ──(merge as duplicate)──→ closed
clarifying → ready ─┬→ awaiting_approval → pending_validation → closed
                    │          └→ escalated → ready      └→ ready (reopened)
                    ├→ resolved_no_change
                    ├→ escalated
                    └→ discovery ⇄ blocked
                         └→ awaiting_review → closed | discovery | blocked
```

## Extension points

- **Probes**: add a function in `probes.py` and call it from a playbook.
- **Remediations**: a function returning `{files, diff, fingerprint, base, test_module}` or `None`. An LLM-backed proposer can slot in here. Everything downstream (repro must fail, approval, sandbox) stays the same.
- **Classifier**: `playbooks.classify` returns `{kind, confidence, rationale}`. It can be replaced or combined with a model.

## Triage and SLA

`domain/triage.py` derives impact (money/compliance/"all users" → high; dashboard/team/customers → medium) and
urgency ("blocked", "cannot", "now" → high; bugs/policies → medium) and maps impact × urgency to P1–P4. SLA targets
(respond / resolve): P1 15m/4h, P2 1h/1d, P3 4h/3d, P4 1d/7d. The clock runs only outside `clarifying` and
`pending_validation` (waiting on the requester); `at_risk` means under 25% of the target left. Time comes from
`infra/clock.py` (patchable in tests; `clock.shifted()` backdates demo seeding per thread).

## Run trace

An investigation emits `plan_proposed`, then `step_started`/`step_finished` around every probe and sandbox call
(execute's suite runs are steps too), with timestamps, `duration_ms`, a summary and any error. A failing step is
recorded as failed, later plan items become `skipped`, and the request escalates as before. All events of one
command are committed together, so the stream shows a run once it has finished.

## Metrics and evals

`app/metrics.py` folds the whole log into the `/api/metrics` numbers (definitions in `docs/API.md`).
`python -m desk eval` runs `evals/cases.json` (scenarios, paraphrases, adversarial inputs) in throwaway target
copies and fails below `evals/baseline.json`; CI runs it.
