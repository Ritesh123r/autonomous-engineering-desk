# Autonomous Engineering Desk

**Turns vague ops requests into verified outcomes:** evidence-backed bug fixes behind approvals bound to the exact bytes, policy answers that cite the rule, and PRDs that an owner signs off. Every step goes into a tamper-evident log.

![Inbox with seeded requests, priorities and SLA status](docs/screenshots/01-inbox.png)

Built for a collections/lending operations team. Standard-library Python 3.9+, no dependencies, no network unless you opt in to the LLM assist. **Graders: start with [SUBMISSION.md](SUBMISSION.md)**. It has the requirements traceability table, the scenario walkthroughs and an honest real-vs-simulated breakdown. Demo video: [Demo_Video/walkthrough.mp4](Demo_Video/walkthrough.mp4).

## Quick start

```bash
cd autonomous-engineering-desk
make run              # or: python3 -m desk serve   → http://127.0.0.1:8010
```

Open the page, click **Load demo data**, then switch roles with **Acting as** (`alex:requester`, `sam:engineer`, `jordan:approver`, `casey:owner`). **⌘K** / **Ctrl+K** opens the command palette. `make help` lists every command.

## Features

**Intake**
- Rule-based classification (bug / policy / feature), optionally refined by an LLM, with confidence and rationale.
- Contextual clarification: one targeted question at a time, only for the facts that kind of request still lacks.
- Priority (impact × urgency → P1–P4) and SLA clocks that pause while the desk is waiting on the requester.
- TF-IDF duplicate detection on every request, with **Merge as duplicate**.

**Investigate**
- Read-only probes against the target app: SQL (`mode=ro`, single SELECT), code search, log search, policy and config reads, and runtime calls in a sandbox.
- Ranked hypotheses that cite evidence ids. Confirmation needs ≥2 supports from distinct probes and no contradictions.
- Reclassification on evidence: a "policy" complaint becomes a bug if the config has drifted from the policy.
- A run trace (plan plus timed steps) for every probe and sandbox call.

**Fix safely**
- Reproduction first: the test must **fail before** the patch (3×) and the suite must **pass after** it (3×). Any mixed result is flagged as flaky and escalates.
- An approval is bound to the proposal's SHA-256 fingerprint, the hypothesis, the test run and the target's base hash. It expires after 30 minutes and can be used once.
- Policy as data (`desk/domain/policy.py`), with every evaluation logged. Separation of duties is enforced server-side.
- A failed patch escalates honestly, with its output kept. The requester validates the fix or reopens the request.

**Product**
- A policy request is resolved without a bypass: it cites CP-12 and changes nothing.
- Structured, versioned PRDs (v1 → v2 diff) with a success metric derived from the baseline.
- Requirement conflicts block the PRD until an owner decides, and the decision becomes a PRD constraint.

**Observe**
- An append-only, hash-chained event log with `GET /api/verify`.
- Optimistic concurrency: five simultaneous approvals produce exactly one.
- `/api/metrics` (automation and reopen rates, time-to-first-response and resolution percentiles, approval wait, SLA attainment, 7-day throughput), live updates over SSE, and an eval scorecard with a baseline gate.

| Investigation | Change and reproduction |
|---|---|
| ![Investigation tab with evidence and ranked hypotheses](docs/screenshots/02-investigation.png) | ![Diff viewer with the proposed patch](docs/screenshots/03-change-diff.png) |
| **Metrics** | **Dark mode** |
| ![Metrics dashboard](docs/screenshots/06-metrics.png) | ![Inbox in dark mode](docs/screenshots/08-dark-inbox.png) |

## Architecture

```text
 Browser UI (web/, no build)      CLI (python -m desk)
          │  JSON + SSE, X-Actor header       │
          ▼                                   ▼
 api/server.py ──► app/service.Desk (commands) ──► domain: models.TRANSITIONS, policy.RULES,
          │              │                           playbooks, triage, projection.fold
          │              ├─► app/investigations ─► app/runs ─► infra/probes (read-only) ─► target_app/
          │              ├─► app/remediation ─► infra/sandbox (temp copy, subprocess, 3× runs)
          │              ├─► app/similar · app/metrics · app/evals · app/demos
          │              └─► infra/llm (optional; None → rules)
          ▼
 infra/events.EventStore ── SQLite, append-only triggers, hash chain, expected_version
```

The event log is the only source of truth, and every view is `fold(events)`. Details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and the ADRs ([0001 modular monolith](docs/ADR-0001-modular-monolith.md), [0002 hash chain + concurrency](docs/ADR-0002-hash-chain-and-optimistic-concurrency.md), [0003 optional LLM](docs/ADR-0003-optional-llm-with-deterministic-fallback.md)). The HTTP API is documented in [docs/API.md](docs/API.md).

## Repository layout

```text
desk/
  domain/     pure rules: models (states, TRANSITIONS, roles), projection (fold), playbooks, triage, policy
  app/        use cases: service, investigations, runs, remediation, similar, metrics, evals, demos
  infra/      side effects: events (store + hash chain), probes, sandbox, llm, fixtures, clock
  api/        server.py: stdlib HTTP API, SSE stream, static UI
  config.py   settings from the environment;  __main__.py  CLI: serve | demo <name> | reset | eval
web/          index.html, js/ (ES modules), css/. No build step, CSP-safe
target_app/   the system under investigation: dashboard.py (seeded defect), ledger, logs, policy, config
evals/        cases.json + baseline.json
tests/        unit, API, concurrency, governance, tampering;  tests/e2e/ = Playwright browser tests
scripts/      setup_e2e.sh, record_demo.py
docs/         architecture, API, ADRs, research, limitations, screenshots/, demo/
_legacy/      the original prototype, kept for comparison only
```

## Tests and evals

```bash
make test        # 72 stdlib unit + API tests (~25 s: reproductions and suites run 3×)
make eval        # 18 cases (scenarios, paraphrases, adversarial) → scorecard; fails below evals/baseline.json
make lint        # ruff check + ruff format --check   (pip install ruff)
make check       # lint + test + eval, which is what CI runs
make e2e-setup   # once: .venv-e2e with Playwright + Chromium
make e2e E2E_PY=.venv-e2e/bin/python   # 23 browser tests (see SUBMISSION.md for one known test-harness issue)
```

CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs lint, unit tests and evals on Python 3.9 and 3.12, plus a Playwright E2E job.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `DESK_DB` | `data/desk.db` | SQLite event log (created on first run) |
| `DESK_TARGET` | `target_app/` | The app under investigation |
| `DESK_HOST` | `127.0.0.1` | Bind address |
| `DESK_PORT` | `8010` | HTTP port (`python3 -m desk serve --port N` also works) |
| `ANTHROPIC_API_KEY` | unset | Enables the optional LLM assist |
| `DESK_LLM` | unset | Set to `off` to force rules even with a key |

## Troubleshooting

- **Port already in use**: `DESK_PORT=8020 make run`, or find the old process with `lsof -i :8010`.
- **E2E tests are skipped or fail to import Playwright**: run `make e2e-setup` (or `scripts/setup_e2e.sh`), then `make e2e E2E_PY=.venv-e2e/bin/python`. On Linux you may need `python -m playwright install --with-deps chromium`.
- **Reset data**: `make reset` deletes `data/desk.db`. The target ledger (`target_app/data/ledger.db`) is recreated automatically if you delete it.
- **`ruff: command not found`**: `pip install ruff`. The Makefile falls back to `python3 -m ruff`.

## Honest caveats

The target app is a seeded local fixture, the sandbox is a temp directory plus a subprocess (not a container), and the `X-Actor` header is identity, not authentication. The research brief ([docs/RESEARCH.md](docs/RESEARCH.md)) was written from model knowledge, and its links and product claims have not been independently verified. See [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## Patterns this borrows

Event sourcing with optimistic concurrency (as in the `eventsourcing` library), reproduce-then-patch in a sandbox (SWE-agent, OpenHands), an explicit workflow state machine (Temporal, Step Functions), and the domain / application / infrastructure layering of clean architecture.
