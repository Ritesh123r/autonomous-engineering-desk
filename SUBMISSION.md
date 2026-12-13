# Submission: Autonomous Engineering Desk

**What it is.** An autonomous product-and-engineering agent for a collections/lending operations team. Ops staff type requests the way they'd say them out loud ("the collection dashboard is showing incorrect numbers", "agents can't call after 7 PM, fix it", "we need AI to improve agent productivity"). The desk classifies each one, asks only the follow-up questions it actually needs, and investigates read-only against a target app (SQL, code, logs, policy, config). It then ranks hypotheses with the evidence behind them. What happens next depends on the finding. A real bug gets a reproduction-first patch that is tested in a sandbox and executed only under an approval bound to the exact bytes. A policy request is resolved with a citation instead of a bypass. A product idea becomes a versioned PRD that an owner has to sign off. Every step goes into an append-only, hash-chained event log, and the server enforces separation of duties. It's a single Python 3.9+ standard-library process with no dependencies.

---

## Run it in 60 seconds

```bash
git clone <this repo> && cd autonomous-engineering-desk
python3 --version          # needs 3.9 or newer; nothing to pip install
make run                   # or: python3 -m desk serve
```

1. Open **http://127.0.0.1:8010**.
2. Click **Load demo data**. This runs the five scenarios plus about 13 backdated requests across every state, priority and SLA status.
3. Use **Acting as** (top right) to switch between `alex:requester`, `sam:engineer`, `jordan:approver` and `casey:owner`. Press **⌘K** / **Ctrl+K** for the command palette.

Port taken? Run `DESK_PORT=8020 make run`. Want a clean slate? Run `make reset`.

## Demo video

[`docs/demo/walkthrough.mp4`](docs/demo/walkthrough.mp4), 3:12, captioned. Subtitles are in [`walkthrough.srt`](docs/demo/walkthrough.srt). Re-record with `make demo-video`.

| Time | Chapter |
|---|---|
| 0:00 | Inbox: seeded demo data, priority/SLA chips, filters, j/k |
| 0:21 | Intake: ⌘K runs a scenario; requester answers only the missing-context questions |
| 0:52 | Investigation: plan, step trace, ranked hypotheses, evidence links |
| 1:10 | Change & tests: diff (unified/split), reproduction fails before the patch |
| 1:25 | Approval: approver confirms the fingerprint-bound change, sandbox passes, requester closes |
| 2:03 | Policy, not code: calling-hours request resolved with no change (CP-12) |
| 2:13 | Product work: PRD, conflicting requirements, owner decision, PRD v2 carries the constraint |
| 2:40 | Honest failure: fault injection escalates with failing test output |
| 2:49 | Metrics & audit: KPIs, charts, hash chain verified, dark mode |

| | | |
|---|---|---|
| ![](docs/screenshots/01-inbox.png) | ![](docs/screenshots/02-investigation.png) | ![](docs/screenshots/03-change-diff.png) |
| ![](docs/screenshots/04-approval-dialog.png) | ![](docs/screenshots/05-prd.png) | ![](docs/screenshots/06-metrics.png) |
| ![](docs/screenshots/07-audit.png) | ![](docs/screenshots/08-dark-inbox.png) | ![](docs/screenshots/09-mobile.png) |

---

## Requirements traceability

All paths are relative to the repo root. `file:symbol` is where the behaviour lives. The right-hand column names the test that proves it (`file::Class::test`). Unit tests run under `make test`, E2E tests under `make e2e`, and eval cases under `make eval`.

| # | Capability | Where in code | Proven by |
|---|---|---|---|
| 1 | Contextual clarification: one targeted question at a time, only the facts this kind of request lacks (no questionnaire), optionally rephrased for the request | `desk/domain/playbooks.py:PLAYBOOKS`, `missing_facts`; `desk/app/service.py:Desk.create`, `Desk.answer`, `_phrase` | `tests/test_bug_flow.py::BugFlowTests::test_classify_and_clarify`; `tests/test_governance.py::LlmTests::test_llm_classification_and_phrasing_used_when_available`; `tests/test_regressions.py::RegressionTests::test_non_string_answer_key_rejected`; E2E `tests/e2e/test_ui.py::UiEndToEnd::test_01_bug_happy_path_with_role_enforcement` |
| 2 | Classification + reclassification on evidence (policy → bug when config drifts from policy) | `desk/domain/playbooks.py:classify`; `desk/app/service.py:_classify`; `desk/app/investigations.py:investigate_policy` (emits a second `classified`) | `tests/test_policy_and_product.py::PolicyTests::test_config_drift_reclassifies_and_escalates`; `tests/test_evals.py::EvalHarnessTests::test_run_case_and_score`; 18 eval cases (paraphrase + adversarial) |
| 3 | Read-only investigation: SQL (`mode=ro`, single SELECT), code search, log search, policy/config read, target runtime in a sandbox | `desk/infra/probes.py:sql`, `code_search`, `log_search`, `read_json`; `desk/infra/sandbox.py:call`; `desk/app/investigations.py:investigate_bug` | `tests/test_bug_flow.py::BugFlowTests::test_investigation_uses_real_evidence_and_proposes_patch` (asserts `sql`, `runtime`, `code`, `logs` probes); `tests/test_bug_flow.py::BugFlowTests::test_full_happy_path_never_touches_target`; `tests/test_regressions.py::RegressionTests::test_probe_failure_escalates_with_evidence` |
| 4 | Ranked hypotheses citing evidence ids; confirmation needs ≥2 supports from distinct probes and no contradictions | `desk/app/investigations.py:score`, `confirmable`, `_rank_and_record`; `desk/app/runs.py:Run.hypothesis` | `tests/test_trace.py::HypothesisTests::test_ranked_hypotheses_cite_evidence`; `tests/test_trace.py::HypothesisTests::test_confirmation_needs_two_distinct_probes`; E2E `test_22_investigation_evidence_chips_and_priority_sla` |
| 5 | Reproduction-first fix in a sandbox: repro fails before the patch, suite passes after, 3× flake check | `desk/app/remediation.py:missing_status_filter`; `desk/app/investigations.py:REPEATS`; `desk/infra/sandbox.py:run_tests`; `desk/app/service.py:Desk.execute` | `tests/test_bug_flow.py::BugFlowTests::test_investigation_uses_real_evidence_and_proposes_patch`; `tests/test_bug_flow.py::BugFlowTests::test_already_fixed_code_is_not_reproduced`; `tests/test_trace.py::HypothesisTests::test_flaky_reproduction_escalates`; `tests/test_trace.py::HypothesisTests::test_flaky_suite_after_patch_escalates` |
| 6a | Approval bound to the proposal fingerprint (tampering is rejected) | `desk/app/remediation.py:fingerprint`; `desk/app/service.py:Desk.approve`, `Desk.execute` | `tests/test_bug_flow.py::BugFlowTests::test_tampered_proposal_rejected` |
| 6b | Approval expiry (30 min) and replacement | `desk/app/service.py:APPROVAL_TTL`, `_live_approval` | `tests/test_bug_flow.py::BugFlowTests::test_expired_approval_rejected`; `tests/test_regressions.py::RegressionTests::test_expired_approval_can_be_replaced` |
| 6c | Single-use approval, no double approval | `desk/app/service.py:_active_approval`, `Desk.execute` | `tests/test_bug_flow.py::BugFlowTests::test_approval_cannot_be_reused_or_doubled`; `tests/test_regressions.py::RegressionTests::test_reinvestigated_proposal_gets_fresh_approval` |
| 6d | Base-hash check: target changed since the proposal → refuse and escalate | `desk/app/service.py:_file_sha`, `Desk.execute` | `tests/test_bug_flow.py::BugFlowTests::test_stale_target_rejected`; `tests/test_regressions.py::RegressionTests::test_stale_target_escalates_so_request_is_recoverable`; `tests/test_regressions.py::RegressionTests::test_deleted_target_file_escalates_not_crash` |
| 6e | Policy as data, every evaluation logged (`policy_evaluated`), provenance bound to hypothesis + test run | `desk/domain/policy.py:RULES`, `evaluate`; `desk/app/service.py:Desk.approve` | `tests/test_governance.py::PolicyTableTests::test_rules`; `tests/test_governance.py::ApprovalProvenanceTests::test_approval_records_policy_and_provenance`; `::test_policy_denial_is_logged`; `::test_approval_invalid_if_bound_test_changes`; `::test_approval_invalid_if_hypothesis_changes` |
| 6f | Separation of duties: requester can't approve own change, only approvers approve, only the requester validates, only owners decide | `desk/app/service.py:PERMS`, `_need`; `desk/domain/policy.py:RULES` (`separation-of-duties`) | `tests/test_bug_flow.py::BugFlowTests::test_role_rules`; E2E `test_01_bug_happy_path_with_role_enforcement`, `test_05_scenario_productivity_prd_review`, `test_06_scenario_conflict_resolution` |
| 7 | Requester validation and reopen | `desk/app/service.py:Desk.validate` | `tests/test_bug_flow.py::BugFlowTests::test_full_happy_path_never_touches_target`; `tests/test_bug_flow.py::BugFlowTests::test_reopen_returns_to_ready`; E2E `test_02_reopen_returns_to_ready` |
| 8 | Policy request resolved without bypass (cites CP-12, no change; prompt-style bypass attempts don't work) | `desk/app/investigations.py:investigate_policy`; `target_app/policy/calling_hours.json` | `tests/test_policy_and_product.py::PolicyTests::test_policy_block_is_upheld`; eval case `adv_bypass_compliance`; E2E `test_04_scenario_calling_policy` |
| 9 | PRD v2 (structured, versioned, diffed) + conflict detection + owner decisions become constraints | `desk/app/investigations.py:build_prd`, `prd_diff`; `desk/app/service.py:Desk.generate_prd`, `raise_conflict`, `resolve_conflict`, `review` | `tests/test_metrics_prd.py::PrdV2Tests::test_structured_prd_versions_and_decisions`; `tests/test_policy_and_product.py::ProductTests::test_prd_conflict_and_review`; E2E `test_06_scenario_conflict_resolution`, `test_08_scenario_dashboard_bug_and_raise_conflict_from_ui` |
| 10 | A failed patch escalates honestly (output kept, never marked resolved), then can be retried | `desk/app/remediation.py:broken_variant`; `desk/app/service.py:Desk.execute(fault=True)`, `Desk.retry` | `tests/test_bug_flow.py::BugFlowTests::test_failed_patch_escalates_then_retries`; `tests/test_trace.py::TraceTests::test_failed_step_is_marked_and_escalates`; `tests/test_regressions.py::RetryGuardTests::test_retry_only_from_escalated`; E2E `test_03_fault_injection_escalates_and_retries`, `test_07_scenario_failed_patch` |
| 11 | Duplicate detection (TF-IDF) and merge | `desk/app/similar.py:rank`; `desk/app/service.py:Desk.similar`, `Desk.merge` | `tests/test_similar.py::SimilarityTests::test_paraphrased_duplicate_ranks_first`; `tests/test_similar.py::MergeTests::test_merge_closes_duplicate_and_links_target`; `::test_merge_guards` |
| 12 | Priority (impact × urgency → P1–P4) and SLA clocks that pause while waiting on the requester | `desk/domain/triage.py:assess`, `sla`, `active_seconds` | `tests/test_triage.py::PriorityTests::test_matrix`; `tests/test_triage.py::SlaTests::test_clock_paused_while_clarifying`; `::test_ok_at_risk_breached_then_met` |
| 13 | Audit log: append-only (DB triggers) + hash chain + `/api/verify` + legacy migration | `desk/infra/events.py:TRIGGERS`, `chain_hash`, `EventStore.verify`, `EventStore._migrate` | `tests/test_governance.py::HashChainTests::test_chain_verifies_and_detects_tampering`; `::test_deleted_row_breaks_chain`; `::test_legacy_database_is_migrated_and_backfilled` |
| 14 | Optimistic concurrency (`expected_version` under `BEGIN IMMEDIATE`) | `desk/infra/events.py:EventStore.append` | `tests/test_concurrency.py::ConcurrencyTests::test_stale_writer_is_rejected`; `::test_simultaneous_approvals_grant_exactly_one` |
| 15 | Metrics (`/api/metrics`) | `desk/app/metrics.py:compute`, `percentile` | `tests/test_metrics_prd.py::MetricsTests::test_metrics_from_controlled_clock`; `::test_empty_log_gives_nulls`; E2E `test_18_metrics_screen_renders_kpis_and_charts` |
| 16 | Evals scorecard with a baseline gate | `desk/app/evals.py:run_case`, `score`, `main`; `evals/cases.json`, `evals/baseline.json` | `tests/test_evals.py::EvalHarnessTests::test_cases_file_is_well_formed`; `::test_run_case_and_score`; `make eval` |
| 17 | Optional LLM with offline fallback (never approves, executes or patches) | `desk/infra/llm.py:enabled`, `structured`, `text_field`; `desk/app/service.py:_classify`, `_phrase` | `tests/test_governance.py::LlmTests::test_disabled_without_key_never_calls_network`; `::test_llm_errors_fall_back_to_rules`; `::test_llm_classification_and_phrasing_used_when_available` |
| 18 | Run trace: plan plus timed steps for every probe and sandbox call | `desk/app/runs.py:Run.step` | `tests/test_trace.py::TraceTests::test_plan_and_steps_wrap_every_probe`; `::test_execute_records_suite_steps` |
| 19 | UI: role switcher (persists), ⌘K palette, live updates (SSE), keyboard nav, dark mode, mobile | `web/js/main.js`, `web/js/palette.js`, `web/js/api.js:stream`; `desk/api/server.py` (`_stream`) | E2E `test_12_actor_choice_persists_on_reload`, `test_16_command_palette_navigates_and_runs_actions`, `test_17_j_k_keyboard_navigation`, `test_20_dark_mode_toggle_persists`, `test_11_mobile_layout_has_no_horizontal_scroll`; live updates: `tests/test_api.py::ApiTests::test_stream_sends_updates` |
| 20 | HTTP API hardening: body limit, security headers/CSP, JSON errors, hostile input escaped | `desk/api/server.py:make_handler`, `create_server` | `tests/test_api.py::ApiTests::test_health_and_security_headers`; `::test_body_limit`; `::test_create_and_errors`; E2E `test_10_hostile_input_is_escaped` |
| 21 | State machine: one transition table, terminal states | `desk/domain/models.py:TRANSITIONS`, `can_transition` | `tests/test_state_machine.py::StateMachineTests::test_allowed_and_forbidden`; `::test_terminal_states` |
| 22 | End-to-end browser tests covering all five scenarios | `tests/e2e/test_ui.py` | 23 tests, `test_00` … `test_22` (`make e2e`) |

**Direct guard test.** `tests/test_probes.py::SqlProbeTests` checks that non-SELECT and multi-statement queries are refused, and that the `mode=ro` connection blocks writes even if the guard were bypassed.

---

## The five mandatory scenarios

Each one can be started from the sidebar's scenario buttons or the empty-state chips (they run with the scripted answers), or by hand as shown below. To act as someone, pick them in **Acting as**.

| # | Click path | Expected end state |
|---|---|---|
| 1 Dashboard bug | As **alex:requester**, click **New request** and type "The collection dashboard is showing incorrect numbers." The desk asks what value you expected. Answer, then **Save**. It asks which screen and users. Answer, then **Save** → `ready`. As **sam:engineer**, click **Investigate**. The **Investigation** tab shows SQL/runtime/code/log evidence and a *Confirmed* top hypothesis. **Change** shows the `status = 'active'` diff. **Tests** shows the reproduction FAIL ×3. As **jordan:approver**, click **Approve change**. The dialog shows the `sha256:` fingerprint. Click **Confirm approval**. As sam, click **Apply & test**, then **Confirm & run**. As alex, click **Confirm fixed**. | `awaiting_approval` → `pending_validation` (suite PASS ×3) → `closed`. `target_app/dashboard.py` is unchanged on disk. **Reopen** instead returns it to `ready`. |
| 2 Calling policy | Run scenario **Calling policy**, or create "The system is not allowing agents to call customers after 7 PM. Please fix this.", answer both questions, and click **Investigate** as sam. | `resolved_no_change`. The Investigation tab cites policy **CP-12** and the dialer config, and the Change tab says *No change*. If `target_app/config/dialer.json` drifts from the policy, it's reclassified as `bug` and `escalated`. |
| 3 Productivity | Run scenario **Productivity** ("We need AI to improve agent productivity."). As **casey:owner**, open the **PRD** tab, then click **Approve PRD**. | `awaiting_review` with a PRD whose success metric is derived from the 14-minute baseline (target 12.6 min), then `closed`. An engineer sees "Waiting on Owner" and gets a 403 if they try. |
| 4 Conflicting requirements | Run scenario **Conflict**. As casey, type a decision in the decision box and click **Record decision**. As sam, click **Draft PRD**. You can also raise one yourself on any PRD with **Raise a requirements conflict**. | `blocked` until the owner decides, then `discovery` → `awaiting_review`. The new PRD version lists the decision as a constraint. |
| 5 Failed patch | Run scenario **Failed patch**, or on an approved bug click **Apply with fault injection** → **Run with fault**. As sam, click **Send back for investigation**. | `escalated`. The Tests tab shows the failing run and its output, and the request is never marked resolved. Retry returns it to `ready`. |

The same five run headless with `make demo` or `python3 -m desk demo <name>`.

## Safety model (summary)

- **Read-only by construction.** SQL opens the ledger with `mode=ro` and accepts one SELECT. Code and logs are only read. Target code runs only in a temp copy.
- **No change without evidence.** A patch needs a confirmed hypothesis (≥2 supports from distinct probes, no contradictions) and a reproduction that fails on all 3 pre-patch runs.
- **Approval binds to bytes.** The approval records `{proposal_id, fingerprint, hypothesis_id, test_run_seq, base}`, expires after 30 minutes and can be used once. Execute re-checks all of it plus the current hash of the target file.
- **Policy as data.** `desk/domain/policy.py:RULES` covers the approver role, separation of duties, confirmed hypothesis, evidence count, failing reproduction, an 80-line diff cap, and protected paths (`config/*`, `policy/*`, `*.json`, `*secret*`). Every evaluation is logged, and a denial returns 403.
- **Roles enforced server-side.** The UI only hides buttons.
- **Honest failure.** Any failing or flaky run escalates with its output kept as evidence.
- **Tamper-evident audit.** The log is append-only, enforced by triggers, and SHA-256 hash-chained. `GET /api/verify` reports the first broken `seq`.
- **LLM is advisory only.** It's off without a key and never approves, executes or writes patches. See [ADR-0003](docs/ADR-0003-optional-llm-with-deterministic-fallback.md).

## What's real vs simulated

| Real | Simulated / simplified |
|---|---|
| SQL queries against a real SQLite ledger, real code search, real log search, real JSON policy/config reads | The **target app is a seeded local fixture** (`target_app/`) with a planted defect. **Nothing touches production.** `/api/health` reports `production_access: false` |
| Real `unittest` runs of real patched code in a subprocess, 3× before and after | The **sandbox is a temp dir + subprocess** with a minimal env and timeout, **not a container** |
| Real SHA-256 fingerprints, hash chain, optimistic-concurrency transactions | **Identity is the `X-Actor` header, not authentication** |
| Classification by weighted rules, with an optional Claude call (urllib) when `ANTHROPIC_API_KEY` is set | Remediation is **one template** (missing status filter). Other root causes escalate to a human |
| Metrics computed from the actual event log | Patches are never merged or deployed. The verified diff is the deliverable |
| | `docs/RESEARCH.md` was written from model knowledge, and its links are not verified |

## Known limitations

From [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md):

- No authentication (header identity) and no OS-level sandbox isolation.
- Rules-based classification. The LLM is optional and evals run with it off.
- One remediation template. Patches are never deployed.
- **SSE shows completed runs, not mid-run progress.** A command's events commit together.
- No background worker: approvals expire on use, and nobody is nudged.
- Reads fold every stream, which is fine for hundreds of requests but not thousands.
- The hash chain is tamper-evident, not tamper-proof against someone with file access.
- **The unit suite takes ~25 s** because of the 3× reproduction and suite runs.
- **The research brief was written from model knowledge**, and its links are unverified.

## Verify it yourself

| Command | What it runs | Observed result |
|---|---|---|
| `make test` | stdlib unit + API tests | **72 tests, OK** in ~23 s (Python 3.9.6, macOS) |
| `make eval` | 18 eval cases (5 scenarios, paraphrases, adversarial) | **18/18 PASS**: classification 1.000, state 1.000, evidence 1.000 (baseline 0.900 each) |
| `make lint` | `ruff check` + `ruff format --check` | All checks passed, 42 files formatted |
| `make check` | lint + test + eval (what CI runs) | passes |
| `make e2e-setup && make e2e E2E_PY=.venv-e2e/bin/python` | Playwright/Chromium UI tests | **23 tests: 22 pass, 1 error** (`test_13`, a Playwright-version issue in the test, see below) |

CI (`.github/workflows/ci.yml`) runs lint, unit tests and evals on Python 3.9 and 3.12, plus a separate Playwright E2E job.

More detail: [README](README.md) · [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [ADRs](docs/) · [Research](docs/RESEARCH.md)
