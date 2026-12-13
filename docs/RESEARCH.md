# Research brief: revamping the Autonomous Engineering Desk

Scope: intake → investigation → fix → governance → PRD → observability → UI. The recommendations map onto the current code: `desk/domain/{models,playbooks,projection}.py`, `desk/app/{service,investigations,remediation,demos}.py`, `desk/infra/{events,probes,sandbox}.py`, `desk/api/server.py`, `web/{index.html,app.js,style.css}`.

> Note on sources: this brief was written from model knowledge of these products and papers. **No pages were fetched while writing it**, so the links and product claims are unverified. Check them before quoting in public material.

---

## Executive summary: 10 highest-impact changes (ranked)

| # | Change | Level | Effort |
|---|---|---|---|
| 1 | Rebuild the UI as a three-pane **inbox + detail + activity rail** with a ⌘K command palette, keyboard nav, a status pipeline and a real token system. Red is the accent, yellow is used only for "needs you" highlights. | 6 UI | L |
| 2 | **Live agent run timeline**: each probe, hypothesis, test run and approval is a step with a start/end time, inputs, output summary and duration, streamed over **Server-Sent Events** (`GET /api/requests/{id}/stream`) | 2/5/6 | M |
| 3 | **Ranked hypotheses with evidence citations and confidence** (`hypothesis_proposed` / `hypothesis_confirmed` / `hypothesis_rejected` events). The confirmed one must cite ≥2 evidence ids. | 2 | M |
| 4 | **Similar-request detection** at intake (offline TF-IDF/Jaccard over past requests, plus an optional LLM rerank), shown as "Possible duplicate of #12" with link/merge actions | 1 | S |
| 5 | **Priority + SLA timers** (P1–P4 from impact × urgency, time-to-first-response and time-to-resolve targets, breach warnings in the list) | 1/5 | S |
| 6 | **Side-by-side diff viewer** with line numbers, the fingerprint chip and the before/after test verdicts on the approval card. Approval binds to `{diff_sha, test_sha, base_sha}`, shown as a provenance "attestation" block. | 3/6 | M |
| 7 | **Optional LLM layer** (urllib → Anthropic Messages API, `claude-sonnet-5-5`, tool/JSON-schema structured output) for classification, clarifying questions, hypothesis wording and PRD drafting. Rules stay the deterministic fallback, and every LLM output is labelled and validated. | 7 | M |
| 8 | **Metrics dashboard** (`GET /api/metrics`): MTTR, time to first response, automation rate, approval latency, reopen rate and SLA attainment, computed by folding the event log | 5 | S |
| 9 | **Scenario eval harness with scorecard** (`python -m desk eval`): each scenario has expected class, state, root-cause file and test verdicts, and the output is a pass-rate table that CI checks | 5 | S |
| 10 | **PRD v2 + decision log**: a structured PRD (problem, evidence, goals/non-goals, options, metrics, risks, open questions), ADR-style decision records for conflicts, and named stakeholder sign-off per version | 4 | M |

---

## 1. Intake & triage

### What leading teams do
- **Linear Triage** sends new issues from integrations and external users to a team Triage inbox. A triager accepts, declines, merges (marks as duplicate) or snoozes each one. Triage Intelligence (2025) suggests team, assignee, labels and **likely duplicates/related issues** using past issues. https://linear.app/docs/triage · https://linear.app/docs/triage-intelligence
- **Linear Asks** turns Slack messages into issues using per-channel templates with required fields, so missing context gets collected up front. https://linear.app/docs/linear-asks
- **incident.io** classifies severity with explicit, customer-impact-based definitions, and its AI (Scribe/"Investigations") summarises the incident, finds **similar past incidents** and proposes likely causes. https://incident.io/guide · https://incident.io/ai
- **PagerDuty** groups alerts into one incident with Intelligent/Content-Based Alert Grouping and calculates **priority** separately from urgency. Its Event Orchestration routes events by rules. https://support.pagerduty.com/main/docs/intelligent-alert-grouping · https://support.pagerduty.com/main/docs/event-orchestration
- **Zendesk Intelligent Triage** predicts intent, sentiment and language for every ticket, and triggers then route on those fields. **Intercom Fin** asks clarifying questions before answering or handing off. https://support.zendesk.com/hc/en-us/articles/4550640560538 · https://www.intercom.com/help/en/articles/7120684-fin-ai-agent-explained
- **Jira Service Management** sets priority from an **impact × urgency matrix** and attaches **SLA goals** with calendars and pause conditions, for example "waiting for customer". https://support.atlassian.com/jira-service-management-cloud/docs/create-service-level-agreements-slas/

### Recommendations for this codebase
- **Classifier output contract** (`desk/domain/playbooks.py`). `classify(text) -> {kind, confidence, matched_rules[], priority, impact, urgency, missing_facts[]}`. Rules return confidence `0.6 + 0.1*hits`, capped at 0.95. Below 0.6, the desk asks a single disambiguation question with multiple-choice options (bug / policy question / feature idea).
- **Priority** (new `desk/domain/triage.py`). `impact ∈ {org, team, individual}` comes from keywords and facts such as "dashboard", "all agents" or "regulatory". `urgency ∈ {now, today, later}` comes from words like "blocked", "after 7 PM" or "since yesterday". A 3×3 matrix maps to P1–P4, and the result goes into the `classified` event. An engineer can override it with `priority_changed {from,to,reason}`.
- **SLA** (`desk/config.py` + projection). The defaults are P1 15m/4h, P2 1h/1d, P3 4h/3d and P4 1d/10d (first response / resolve). The clock pauses in `clarifying` while the desk waits on the requester, the same "pending customer" pause JSM uses. The projection computes `sla.first_response_due`, `sla.resolve_due`, `sla.state ∈ {ok, at_risk(<25% left), breached}`. Time comes from `infra/clock.py`, so tests stay deterministic.
- **Duplicate detection** (new `desk/app/similar.py`, stdlib only). Tokenise, drop stopwords and run TF-IDF cosine against every non-terminal request plus closed requests from the last 30 days. When the score is ≥0.55, emit `similar_found {request_id, score, shared_terms[]}`. New actions: `POST /api/requests/{id}/merge {into}` (engineer) emits `merged_into` and moves the request to CLOSED with reason "duplicate". This needs a new transition, `CLARIFYING|READY → CLOSED`, added to `TRANSITIONS` with a test.
- **Clarifying questions.** Keep "ask only what's missing", but make each question carry `{key, prompt, why, options?[]}`. The UI renders option chips and keeps free text available. Never ask more than 3 questions at a time. Facts already in the text (time, team, metric name) get pre-filled with regex extractors and shown as "We understood: 7 PM, dialer" so the user can confirm or edit them.
- **Acceptance**: the dedup test returns the duplicate pair for "dashboard numbers wrong" vs "dashboard shows incorrect totals". Priority is deterministic for all 5 demos. The SLA breach flag flips when the clock is advanced in tests.

---

## 2. Agentic investigation & fixing

### What leading teams do
- **Anthropic, "Building effective agents"**: prefer simple, composable workflows (prompt chaining, routing, evaluator-optimizer) over autonomous agents. Make planning steps transparent, design the agent-computer interface carefully and keep a human in the loop at checkpoints. https://www.anthropic.com/engineering/building-effective-agents
- **SWE-agent** shows that a purpose-built Agent-Computer Interface (constrained search/view/edit commands, linting on edit) matters more than the raw model. **OpenHands** runs every action in a sandboxed runtime and records an event stream of actions and observations. https://arxiv.org/abs/2405.15793 · https://docs.all-hands.dev/
- **GitHub Copilot coding agent** works in an ephemeral GitHub Actions environment, can push only to its own `copilot/*` branch and opens a **draft PR**. A human has to approve before CI workflows run, and the PR shows the **session log** of the agent's steps. https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent
- **Devin** shows a plan before acting, then a live "work log" with shell, browser and editor panes, and asks the user mid-task when it's unsure. **Factory Droids** structure work as plan → implement → verify with explicit validation steps. https://docs.devin.ai/ · https://docs.factory.ai/
- **Meta TestGen-LLM** only keeps a generated test if it builds, **passes reliably** across repeated runs and **increases coverage**, so generated tests are filtered rather than trusted. Meta's later "mutation-guided" ACH work generates tests that kill specific faults. https://arxiv.org/abs/2402.09171 · https://arxiv.org/abs/2501.12862
- **Google**: AutoCommenter enforces best practices in code review with an LLM. "Resolving code review comments with ML" reports reviewers accept ML-suggested edits for a meaningful share of comments, with **confidence thresholds** controlling what gets shown. https://arxiv.org/abs/2405.13565 · https://research.google/blog/resolving-code-review-comments-with-ml/

### Recommendations for this codebase
- **Explicit run model** (`desk/app/investigations.py`). Wrap each investigation in a `run_id`. Each probe emits `step_started {run_id, step_id, tool, input}` and `step_finished {step_id, status, duration_ms, output_summary, evidence_ids[]}`. These are the "action/observation" transcript. Keep the probes read-only (`infra/probes.py`) and record the exact SQL, grep pattern and file paths in `input`.
- **Plan first.** Before probing, emit `plan_proposed {steps:[{tool, why}]}` from the playbook. The UI shows the plan as a checklist that fills in live. An engineer can re-run the plan (`retry`), but probes can't be edited from the UI. That keeps the probe surface fixed and auditable.
- **Hypotheses.** The playbook (or the optional LLM) proposes 1–3 hypotheses: `hypothesis_proposed {hid, statement, confidence, supporting[], contradicting[]}`. Confirmation needs ≥2 supporting evidence ids from different sources (e.g., SQL + code) and 0 unexplained contradicting ones. Otherwise the state stays READY with "insufficient evidence", or escalates. Show confidence as a word (Low/Medium/High), with the number in a tooltip, to avoid false precision.
- **Reproduction first** is already the core invariant, so make it visible. The `test_run` events for `repro_before_patch(expect=fail)` and `full_suite_after_patch(expect=pass)` render as two verdict chips. Add a **flakiness guard** in the TestGen-LLM style: run the repro test 3× before the patch, and it must fail all 3 times. Run it 3× after, and it must pass all 3 times. Record `runs:[...]`.
- **Hidden/holdout checks** (`desk/infra/sandbox.py`). Besides the proposed repro test, run a fixed set of target_app tests the patch generator never sees. The patch passes only if both the visible and hidden tests pass. This guards against "teaching to the test".
- **Uncertainty handoff.** If no hypothesis reaches High confidence, or a probe errors, emit `needs_human {question}` and stay READY. Don't fabricate a patch. (The failed-patch demo already escalates. Keep that.)
- **Acceptance**: every evidence row in the UI links to the step that produced it. A patch can't be proposed without a confirmed hypothesis id, and this is enforced in `service.py` with a test. The flakiness test is covered by a deliberately flaky fixture.

---

## 3. Governance & safety

### What leading teams do
- **Two-person rule / CODEOWNERS**: GitHub branch protection and rulesets require approval from code owners and can **dismiss stale approvals when new commits are pushed**. The person who pushed last can't approve their own push ("require approval of the most recent reviewable push"). https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches · https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners
- **Policy as code**: OPA/Rego (and Conftest) evaluates admission decisions in a declarative way, with decision logs for audit. https://www.openpolicyagent.org/docs/latest/ · https://www.openpolicyagent.org/docs/latest/management-decision-logs/
- **Provenance**: SLSA v1.0 build provenance and in-toto attestations bind a subject digest (sha256) to who/what produced it and how. Sigstore makes the signing practical. https://slsa.dev/spec/v1.0/provenance · https://github.com/in-toto/attestation
- **Audit logs**: append-only, tamper-evident logs (hash chains, Merkle trees as in Certificate Transparency / Trillian). https://transparency.dev/
- **Break-glass**: time-boxed elevated access that requires justification, is auto-revoked and is reviewed afterwards (e.g., AWS guidance, Azure PIM). https://docs.aws.amazon.com/whitepapers/latest/organizing-your-aws-environment/break-glass-access.html
- **Agent sandboxing**: Anthropic's Claude Code sandboxing (filesystem + network isolation). Copilot agent uses ephemeral runners with a firewall/allowlist. OpenHands uses Docker runtimes. https://www.anthropic.com/engineering/claude-code-sandboxing · https://docs.github.com/en/copilot/customizing-copilot/customizing-or-disabling-the-firewall-for-copilot-coding-agent

### Recommendations for this codebase
- **Approval = attestation** (`service.approve`). Today the approval binds a SHA-256 of the files. Extend it to an in-toto-shaped statement stored in `approval_granted`: `{subject:[{name, sha256}], predicate:{diff_sha, repro_test_sha, base_tree_sha, hypothesis_id, policy_version, approver, expires_at}}`. Execute recomputes every digest, and any mismatch gives `stale_base` (already present) or `artifact_changed`. Show it in the UI as a collapsible "Attestation" block with a copy-JSON button.
- **Hash-chain the event log** (`desk/infra/events.py`). Each event stores `prev_hash` and `hash = sha256(prev_hash + canonical_json(event))`. Add `GET /api/requests/{id}/verify` → `{ok, broken_at?}` and a UI badge "Log verified ✓". This builds on the existing tampering tests.
- **Policy as data** (new `desk/domain/policy.py` + `target_app/config/approval_policy.json`). Rules such as `paths matching dashboard/** need role approver`, `max_changed_lines: 80`, `forbid paths: config/secrets*` and `require_two_approvers if priority == P1`. A pure-function evaluator returns `{allow, reasons[]}`, and the decision goes into the log as `policy_evaluated`. That gives you OPA-style decision logs without OPA.
- **Separation of duties** (already enforced: the requester can't approve and the approver must differ from the proposer). Add the GitHub-style "last pusher can't approve": if the patch is regenerated (retry), earlier approvals are invalidated with `approval_revoked {reason: "artifact changed"}`.
- **Break-glass** (optional, owner only). `POST /api/requests/{id}/break_glass {justification}` grants a 15-minute single-use approval bypass of one rule. It is logged prominently and needs a post-hoc review event within 24h, and the metrics dashboard counts it. If this feels like too much for the demo, document it as a deliberate non-goal.
- **Sandbox**: keep the temp-dir copy. Add a wall-clock timeout, `env={}` scrubbing (no `ANTHROPIC_API_KEY` inside the sandbox) and a `-I` isolated interpreter. Record these in `test_run.sandbox = {timeout_s, isolated: true, network: "not provided"}`.
- **Acceptance**: changing one byte of the diff after approval blocks execute. Editing an event row in sqlite makes `/verify` fail. The policy evaluator has a table-driven test.

---

## 4. Product / PRD workflows

### What leading teams do
- **ChatPRD** produces PRDs from templates (problem, users, goals, requirements, success metrics, open questions) and reviews drafts for gaps. https://www.chatprd.ai/
- **Linear Projects / Documents** keep specs next to execution: project updates, health (on track / at risk / off track) and milestones. https://linear.app/docs/project-documents · https://linear.app/docs/initiative-and-project-updates
- **Notion AI** and **Productboard** connect feature ideas to customer evidence. Productboard links insights (quotes) to features and scores them by evidence count. https://www.productboard.com/product/insights/
- **ADRs** (Michael Nygard) use the format: context, decision, status, consequences. They are immutable once accepted and get superseded rather than edited. https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions · https://adr.github.io/
- **RFC processes** (e.g., Rust RFCs, Oxide RFD) have explicit states (draft → discussion → accepted/abandoned) and named approvers. https://rfd.shared.oxide.computer/rfd/0001 · https://github.com/rust-lang/rfcs
- **DACI/RAPID** name a single Driver/Approver to break ties, which is the standard way to resolve conflicting requirements. https://www.atlassian.com/team-playbook/plays/daci

### Recommendations for this codebase
- **PRD schema** (`desk/domain/playbooks.py::build_prd` → structured dict, rendered in the UI). `{title, problem, evidence:[evidence_id], users, goals[], non_goals[], options:[{name, pros, cons, effort}], recommendation, success_metric:{name, baseline, target, window}, risks[], open_questions[], constraints:[from decisions], version, status}`. Each claim in `problem` links to the evidence ids from the knowledge probe, Productboard style.
- **Versioning & diff**: `prd_versioned` already exists. Add a version selector and a text diff between versions, reusing the diff component.
- **Decision records**: `conflict_resolved` becomes an ADR `{adr_id, context:[a,b], decision, decider, status: accepted, supersedes?}`, listed in a "Decisions" tab and auto-injected into `constraints`. A new conflict on the same topic can set `supersedes`.
- **Sign-off**: the review step records `{reviewer, role, verdict, note}`. The status becomes `approved` only once the owner signs off, which follows DACI with the owner as Approver. Show a sign-off strip with avatars/initials and their states.
- **Acceptance**: the PRD renders every section, and an empty section shows an "Open question" placeholder rather than disappearing. The conflict → decision → constraint chain is visible and tested.

---

## 5. Observability & quality

### What leading teams do
- **OpenTelemetry GenAI semantic conventions** define spans for model calls (`gen_ai.operation.name`, `gen_ai.request.model`, `gen_ai.usage.input_tokens`/`output_tokens`) and agent/tool spans (`invoke_agent`, `execute_tool`). https://opentelemetry.io/docs/specs/semconv/gen-ai/
- **LangSmith** and **Langfuse** show runs as nested trace trees with latency, cost, inputs and outputs per step. They also attach datasets + evaluators (LLM-as-judge or heuristic) and track scores over time. https://docs.smith.langchain.com/ · https://langfuse.com/docs/tracing
- **Anthropic eval guidance** says to define success criteria first, build task-specific evals and grade with code where possible. SWE-bench Verified is the canonical "hidden tests" agent eval. https://docs.anthropic.com/en/docs/test-and-evaluate/develop-tests · https://openai.com/index/introducing-swe-bench-verified/
- **DORA metrics** (lead time, deployment frequency, change failure rate, time to restore) are the shared vocabulary for delivery health. https://dora.dev/guides/dora-metrics-four-keys/
- **Support/ITSM metrics**: first response time, resolution time, reopen rate, deflection/automation rate (Zendesk, Intercom Fin "resolution rate"). https://www.zendesk.com/blog/customer-service-metrics/

### Recommendations for this codebase
- **Trace shape**: map `run_id`/`step_id` to OTel-compatible fields (`trace_id`, `span_id`, `parent_span_id`, `name`, `start`, `end`, `attributes`). `GET /api/requests/{id}/trace` returns the spans as JSON. This needs no OTel dependency, and the export format is documented so it can be shipped to Langfuse/an OTel collector later.
- **Metrics** (new `desk/app/metrics.py`, a pure fold over every stream). It computes:
  - time to first response (created → first desk event other than created/classified, or first question)
  - MTTR (created → closed/resolved_no_change), p50/p90
  - automation rate = resolved without an engineer "retry" or manual escalation ÷ total
  - approval latency (awaiting_approval → approval_granted)
  - reopen rate = `pending_validation → ready` (rejected validation) ÷ validated
  - SLA attainment per priority, plus break-glass count
  `GET /api/metrics?window=7d`.
- **Eval harness** (`desk/evals/` + `python -m desk eval`). YAML isn't stdlib, so cases are JSON: `{text, answers[], expect:{kind, priority, final_state, root_cause_file?, repro_fails_before: true, suite_passes_after: true}}`. Add 10–20 paraphrase variants per scenario to stress the classifier. The output is a scorecard table (accuracy per field, per scenario) plus `evals/last.json`. CI fails if the pass rate drops below the baseline. When the LLM is enabled, the same suite runs in both modes and reports the delta.
- **Acceptance**: `/api/metrics` numbers match a hand-computed fixture. Eval runs offline in <10s.

---

## 6. UI/UX research

### What leading teams do
- **Linear** is keyboard-first (⌘K, single-letter shortcuts, `?` cheat sheet), with an inbox/list + detail split, dense rows, quiet neutrals and one accent colour. The 2024 redesign used LCH-based theme generation with reduced chroma for calm surfaces. https://linear.app/now/how-we-redesigned-the-linear-ui · https://linear.app/docs/keyboard-shortcuts
- **Vercel / Geist** uses a strict type scale, 4px grid, neutral gray scale, subtle 1px borders over heavy shadows, and live deployment logs/status timelines. https://vercel.com/geist/introduction · https://vercel.com/geist/colors
- **incident.io** has a timeline as the primary object, status pills, a live activity feed and clear severity colour coding used sparingly. https://incident.io/
- **Raycast** uses a command palette with sections, fuzzy search, shown hotkeys and an action panel (⌘K inside an item). https://manual.raycast.com/
- **GitHub PR UI** offers split/unified diff toggles, line numbers, file tree, "Viewed" checkboxes, checks summary and review states. https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/reviewing-proposed-changes-in-a-pull-request
- **Radix Colors** use a 12-step scale with defined roles (1–2 backgrounds, 3–5 component states, 6–8 borders, 9–10 solid, 11–12 text), which is a good model for a tasteful yellow/red system. https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale

(Recommendations are in the UI/UX spec below.)

---

## 7. Newer ideas worth adopting now

### What leading teams do
- **Structured outputs / tool use** for reliable JSON from LLMs. https://docs.anthropic.com/en/docs/build-with-claude/tool-use · https://docs.anthropic.com/en/docs/test-and-evaluate/strengthen-guardrails/increase-consistency
- **Citations grounded in provided documents** (Anthropic Citations API) to tie claims to evidence. https://docs.anthropic.com/en/docs/build-with-claude/citations
- **Similar-incident retrieval** (incident.io, PagerDuty "Past Incidents"). https://support.pagerduty.com/main/docs/past-incidents
- **SSE for live progress**: EventSource is native and simple and works through CSP `connect-src 'self'`. https://html.spec.whatwg.org/multipage/server-sent-events.html
- **Nudges/follow-ups**: Linear reminders and Zendesk automations re-notify after N hours of inactivity. https://linear.app/docs/reminders

### Recommendations for this codebase
- **Optional LLM adapter** (new `desk/infra/llm.py`, about 80 lines). This is the only place that touches the network.
  - Enabled only if `ANTHROPIC_API_KEY` is set and `DESK_LLM != "off"`. It sends `POST https://api.anthropic.com/v1/messages` with headers `x-api-key`, `anthropic-version: 2023-06-01`, `content-type: application/json`, model `claude-sonnet-5-5`, `max_tokens` ≤1024, a 20s timeout and a single tool whose `input_schema` is the expected JSON, with `tool_choice: {type: "tool", name: ...}`.
  - Validate the output against a hand-written schema check. On any error, timeout or schema miss, fall back to the deterministic function and emit `llm_fallback {reason}`.
  - The functions are `classify`, `clarifying_questions`, `rank_hypotheses(evidence[])` (it must cite evidence ids from the given list, and unknown ids are dropped), `draft_prd`. **The LLM never writes patches or approves anything, and its output never bypasses** a confirmation rule or test gate.
  - Every LLM-derived event carries `source: "llm"|"rules"` plus `model`, `input_tokens` and `output_tokens`, and the UI shows a small "AI-suggested" badge.
  - Pass only the request text, facts and evidence summaries. Never send file contents outside target_app. Document this in KNOWN_LIMITATIONS.
- **SSE** (`server.py`). `GET /api/requests/{id}/stream` sends `text/event-stream` and emits `event: desk` with `{version, type}` whenever the stream version changes (poll the store every 500ms server-side under ThreadingHTTPServer, plus a heartbeat comment every 15s). The client uses `new EventSource(...)`, refetches the view on each event, and falls back to 3s polling on error.
- **Nudges**: a projection-derived `nudge_due` appears when a request sits in `clarifying` or `pending_validation` for longer than N hours. The list shows a "Waiting on you" badge for the current actor. `POST .../nudge` records `nudge_sent` (no email, so it's demo-safe).
- **Similar-incident retrieval** reuses `similar.py` on closed requests and shows "Resolved before: #7, root cause dashboard.py:42, fix approved by jordan" in the investigation panel.

---

## UI/UX spec

### Information architecture
1. **Top bar** (48px): logo mark + "Engineering Desk", global search/⌘K trigger ("Search or run a command… ⌘K"), the "Acting as" role switcher (avatar + role chip), and a theme toggle.
2. **Left rail / Inbox** (320px, resizable 280–420): view tabs `Needs me · All open · Closed`, filter chips (kind, priority, SLA at-risk) and a compact list of rows (40px). Each row shows a priority glyph, title, kind icon, state pill and SLA timer/age on the right, plus a "duplicate" or "AI" marker. The selected row gets a 2px red left bar and a raised surface.
3. **Center / Detail** (fluid, content max 880px):
   - Header: `#id`, title (editable for the requester before triage), meta line (requester · created · priority · kind with confidence).
   - **Status pipeline**: horizontal stepper Intake → Clarify → Investigate → Fix/PRD → Approve → Validate → Done. It shows the current step, completed steps with checks, and blocked/escalated as a red segment. The steps differ by kind (feature: Intake → Clarify → Discovery → Review → Done).
   - **Next action card**: the single primary CTA for the current role, e.g. "Approve patch" or "Answer 2 questions". If the role can't act, it shows "Waiting on jordan (approver)". It uses a yellow-tinted surface, the only big yellow area.
   - Tabs: `Overview · Evidence · Hypotheses · Patch · Tests · PRD · Decisions · Log`.
4. **Right rail / Activity** (360px, collapsible with `]`): a live timeline of steps (icon, label, duration, status). Running steps get a spinner and a shimmer bar. Clicking a step scrolls to and highlights its evidence. A "Log verified ✓" footer shows below it.
5. **Metrics screen** (`g m`): KPI tiles (MTTR p50, TTFR p50, automation rate, reopen rate, SLA attainment) and a 14-day sparkline per tile using inline SVG (no library). The table is broken down by kind.
6. **Command palette** (overlay, 640px wide, top 20vh): sections Requests (fuzzy by title/id), Actions (context-aware: Approve, Execute, Answer, Generate PRD, Merge duplicate), Navigate, Demos, Switch role. Each row shows its shortcut.

### Grid & layout
- 4px base unit, with spacing tokens `--s-1:4px --s-2:8px --s-3:12px --s-4:16px --s-5:20px --s-6:24px --s-8:32px --s-10:40px --s-12:48px`.
- Desktop ≥1280: 3 panes. 1024–1279: right rail becomes a drawer. <820: a single column where the list is the home and the detail is pushed as a page with a back button, and tabs become a horizontally scrollable bar.
- Panes scroll independently (`height:100dvh; overflow:auto` per pane), and the header is sticky inside the detail.

### Components
Button (primary/secondary/ghost/danger; sm 28px, md 32px), IconButton, Kbd, Pill/StatusBadge, PriorityGlyph (P1 red filled, P2 red outline, P3 neutral, P4 muted), SLA timer chip (ok neutral / at-risk amber / breached red), Avatar+initials, Tabs, Stepper, Card, Callout (info/warn/danger), EvidenceRow (source icon, probe name, summary, "view raw" disclosure, linked step), HypothesisCard (statement, confidence meter of 3 segments, supporting/contradicting chips → evidence), DiffViewer, TestVerdict chips, AttestationBlock, Timeline/ActivityItem, CommandPalette, Toast (with action), Skeleton, EmptyState, Dialog (confirm, approval reason), Tooltip (CSS-only via `[data-tip]`), Sparkline (SVG), KPI tile.

**DiffViewer**: a unified/split toggle (`s`) and per-file headers with +/− counts and a "Viewed" checkbox. It's a two-column table in split mode: old line no · old code | new line no · new code. Line-number columns are 48px monospace, muted and right-aligned. Added rows get `--add-bg` and removed rows `--del-bg`, with intraline changes highlighted via a stronger tint. Long lines scroll horizontally per file, not per page. Unchanged hunks are collapsed with a "Show 14 lines" expander. The fingerprint chip in the header shows `sha256:3f9a…c21` and copies on click.

### Key interactions (keyboard)
| Key | Action |
|---|---|
| ⌘K / Ctrl+K | Command palette |
| `/` | Focus search/filter |
| `j` / `k` | Next / previous request in the list |
| `Enter` | Open selected · `Esc` close overlay / back |
| `c` | New request (focus composer) |
| `1`–`8` | Switch detail tab |
| `a` | Primary next action (opens a confirm dialog for approve/execute) |
| `s` | Toggle diff split/unified |
| `]` | Toggle activity rail |
| `g i` / `g m` | Go to inbox / metrics |
| `?` | Shortcut cheat sheet |
Shortcuts are disabled while typing in inputs. Every shortcut also has a visible button.

**Toasts with undo**: use these for reversible, non-safety actions only, such as answer edits, filters or merge (merge is delayed 5s before the POST, with Undo). **Approve and Execute are never optimistic or undoable.** They use a confirm dialog that shows the fingerprint, expiry and policy result.

### States
- **Loading**: skeleton rows (list) and skeleton blocks (detail) appear after 150ms, so fast responses don't flash. Running steps in the timeline show a determinate count "3/5 probes".
- **Empty**: the inbox shows an illustration-free empty state with a one-line explanation, the composer and 5 demo scenario chips ("Try: Dashboard bug"). Tabs with no data say why ("No patch, because this request was resolved by policy CP-12").
- **Error**: an inline callout carries the server `error` message and a Retry. A 409 optimistic-concurrency conflict shows "This request changed while you were looking. Refreshed." and refetches automatically. If SSE disconnects, a subtle "Live updates paused, reconnecting" bar appears.
- **Permission**: actions the current role can't perform are hidden, not disabled, and replaced with "Waiting on <role>". The server still enforces roles.

### Design tokens

**Brand intent**: neutral warm-gray surfaces, **red = brand/primary action/focus/critical**, **yellow = attention highlights only** (next-action card background, "needs you" dot, at-risk SLA, search match highlight). Never use yellow text on white, and never use large saturated yellow fills.

Light theme:
```
--bg:            #FAFAF7   (app background, warm off-white)
--surface:       #FFFFFF
--surface-2:     #F4F3EE   (hover, selected-row base, code bg)
--border:        #E6E3DA
--border-strong: #D3CFC2
--text:          #1C1A16   (16.9:1 on #FFF)
--text-muted:    #6B665A   (5.6:1 on #FFF: AA)
--text-subtle:   #8A8576   (3.6:1, only for ≥14px bold/large or non-essential meta)
--red-600:       #C8102E   brand/primary bg; white text on it = 5.9:1 (AA)
--red-700:       #A50D26   hover/pressed; red text on white = 7.5:1
--red-50:        #FDECEE   red tint bg (selected row, danger callout)
--yellow-400:    #FFC933   brand yellow (dots, stepper current marker, focus ring outer); NOT for text
--yellow-100:    #FFF6D6   next-action card / highlight bg (text #1C1A16 on it = 15.8:1)
--yellow-800:    #7A5600   amber text for "at risk" (6.6:1 on #FFF, 6.2:1 on #FFF6D6)
--green-700:     #17714F   success text (5.9:1)
--green-50:      #E8F5EE
--add-bg:        #E6F4EA   --add-strong: #C3E6CD
--del-bg:        #FDECEE   --del-strong: #F7C6CE
--focus:         0 0 0 2px #FFFFFF, 0 0 0 4px #C8102E
```
Dark theme (warm charcoal, not brown):
```
--bg:            #121110
--surface:       #1A1917
--surface-2:     #23211E
--border:        #2E2B27
--border-strong: #3D3934
--text:          #F2EFE8   (15.6:1 on #1A1917)
--text-muted:    #A8A294   (7.0:1)
--red-500:       #FF5A64   primary in dark: use as bg with text #121110 (6.4:1) or as text on surface (5.6:1)
--red-hover:     #FF7B83
--red-tint:      #3A1A1E
--yellow-400:    #FFD24D   dots/markers; yellow text on #1A1917 = 11.9:1 (allowed in dark for at-risk)
--yellow-tint:   #2E2610   next-action card bg (text #F2EFE8 = 13.5:1)
--green-400:     #4CC38A   (8.3:1)
--add-bg:        #12261B   --del-bg: #2B1416
--focus:         0 0 0 2px #121110, 0 0 0 4px #FF5A64
```
Contrast notes: all body text pairs are ≥4.5:1, and UI component boundaries (borders of inputs, pills) should be ≥3:1 against adjacent colours. Use `--border-strong` for input outlines. The ratios above are approximate. Run them through a checker (e.g., a small stdlib script in `tests/test_contrast.py` that computes WCAG relative luminance from the token file) and fail CI on regression. Status is never conveyed by colour alone: always pair it with an icon or text.

Typography (system stack, no web fonts because of CSP/no CDN; a self-hosted font in `web/` is allowed but optional):
```
--font-sans: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
--font-mono: ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace;
Scale (px / line-height / weight):
--t-xs   11/16  500  (meta, kbd, table headers uppercase +0.04em)
--t-sm   12/18  400  (list secondary, chips)
--t-base 13/20  400  (body, list titles 500)   ← dense tool default, like Linear
--t-md   14/22  500  (card titles, buttons)
--t-lg   16/24  600  (section headers)
--t-xl   20/28  600  (request title)
--t-2xl  24/32  650  (metrics KPI numbers, tabular-nums)
```
Use `font-variant-numeric: tabular-nums` for timers, ids and metrics. Use `-webkit-font-smoothing: antialiased` in dark mode. Letter-spacing is −0.01em at ≥20px.

Radius: `--r-sm:4px` (chips, kbd), `--r-md:6px` (buttons, inputs), `--r-lg:10px` (cards), `--r-xl:14px` (palette/dialog), `--r-full:999px` (pills, avatars).

Shadows (prefer borders, and keep shadows for overlays):
```
--sh-1: 0 1px 2px rgba(28,26,22,.06);                                  (cards on hover)
--sh-2: 0 4px 12px rgba(28,26,22,.08), 0 1px 3px rgba(28,26,22,.06);   (popovers, toasts)
--sh-3: 0 16px 48px rgba(28,26,22,.18), 0 2px 8px rgba(28,26,22,.08);  (palette, dialog)
dark: same geometry, rgba(0,0,0,.4/.5/.6) + 1px inset border rgba(255,255,255,.04)
```
Density: list rows 40px, table rows 36px, control height 32px, card padding 16px, section gap 24px.

### Motion
- Durations: `--d-fast:120ms` (hover, press), `--d-base:180ms` (popover, tab indicator), `--d-slow:260ms` (drawer, palette). Easing: `cubic-bezier(.2,.8,.2,1)` for enter and `cubic-bezier(.4,0,1,1)` for exit.
- Animate only `opacity` and `transform`. The palette scales 0.98→1 + fades, toasts slide 8px up and the tab underline translates.
- New timeline items fade in plus get a 1s yellow-tint flash. Running steps get a 1.2s linear shimmer.
- `@media (prefers-reduced-motion: reduce)` disables shimmer, flashes and transforms, and keeps opacity changes ≤120ms.
- Nothing animates on first paint except skeletons, and nothing loops except running indicators.

### Implementation notes (vanilla, CSP-safe)
- Split `web/app.js` into ES modules (`<script type="module" src="app.js">` is allowed under `default-src 'self'`): `api.js`, `store.js` (state + SSE), `router.js` (hash routes `#/r/12/patch`, `#/metrics`), `keys.js`, `palette.js`, `components/*.js` (functions returning DOM nodes, built with `document.createElement`/`textContent`, never `innerHTML` with data).
- Put all tokens in `web/tokens.css` and component styles in `web/style.css`. Theme switching sets `data-theme` on `<html>`, defaults to `prefers-color-scheme` and is persisted in localStorage inside try/catch.
- No inline styles or handlers, because CSP has no `'unsafe-inline'`. Use classes and `addEventListener`.
- Icons: a single inline SVG sprite file `web/icons.svg` referenced via `<use href="icons.svg#check">`, which is same-origin so CSP allows it.

---

## Constraints check (must remain true)

- **Backend is stdlib-only Python 3.9.** No new pip deps. SSE uses `http.server` + `ThreadingHTTPServer`, with a short-lived read loop and heartbeat. `similar.py` (TF-IDF), `metrics.py`, `policy.py` and the eval runner are pure stdlib, and JSON replaces YAML.
- **The LLM is optional.** Its only entry point is `desk/infra/llm.py` using `urllib.request` to `https://api.anthropic.com/v1/messages`, enabled only if `ANTHROPIC_API_KEY` is set (and `DESK_LLM` isn't `off`), with model id `claude-sonnet-5-5`. Every call has a deterministic offline fallback that produces the same event types, and tests run with the LLM disabled by default. The LLM never approves, executes or writes patches, never skips the confirmation/test gates, and never runs inside the sandbox (the key is scrubbed from the sandbox env). The README's "no network, no API key" claim becomes "no network unless you opt in".
- **Frontend is vanilla JS/CSS** with no build step, no CDN, CSP `default-src 'self'` (add `connect-src 'self'` explicitly if headers are restructured) and no inline script/style. Use `textContent` for all user and evidence data.
- **Safety invariants are unchanged**: probes are read-only, code runs only in a temp-dir sandbox, the repro test must fail before and pass after, approval is role-separated, bound to a SHA-256 fingerprint of the exact artifacts, expires after 30 min and is single-use, requester validation happens before close, contradictory requirements block until an owner decides, the event log is append-only with optimistic concurrency, and `TRANSITIONS` stays the single source of legal moves. Any new transition (e.g., duplicate → CLOSED) is added there with a test.
- New invariants added by this plan: approval is invalidated when any bound artifact changes, the event hash chain is verifiable, and policy evaluation is logged for every approval.

---

## Suggested build order
1. Tokens + three-pane layout + list/detail + stepper + next-action card (UI foundation).
2. Run/step events + activity rail + SSE.
3. Hypotheses with citations + diff viewer + attestation block.
4. Priority/SLA + similar-request detection + nudges.
5. Metrics endpoint/screen + eval harness in CI.
6. PRD v2 + decisions tab + sign-off.
7. Optional LLM adapter last, behind the flag, measured by the eval harness in both modes.

---

## Sources
- Linear: https://linear.app/docs/triage · https://linear.app/docs/triage-intelligence · https://linear.app/docs/linear-asks · https://linear.app/docs/keyboard-shortcuts · https://linear.app/now/how-we-redesigned-the-linear-ui · https://linear.app/docs/project-documents · https://linear.app/docs/reminders
- incident.io: https://incident.io/guide · https://incident.io/ai
- PagerDuty: https://support.pagerduty.com/main/docs/intelligent-alert-grouping · https://support.pagerduty.com/main/docs/event-orchestration · https://support.pagerduty.com/main/docs/past-incidents
- Zendesk Intelligent Triage: https://support.zendesk.com/hc/en-us/articles/4550640560538 · Intercom Fin: https://www.intercom.com/help/en/articles/7120684-fin-ai-agent-explained
- Jira Service Management SLAs: https://support.atlassian.com/jira-service-management-cloud/docs/create-service-level-agreements-slas/ · DACI: https://www.atlassian.com/team-playbook/plays/daci
- Anthropic: https://www.anthropic.com/engineering/building-effective-agents · https://www.anthropic.com/engineering/claude-code-sandboxing · https://docs.anthropic.com/en/docs/build-with-claude/tool-use · https://docs.anthropic.com/en/docs/build-with-claude/citations · https://docs.anthropic.com/en/docs/test-and-evaluate/develop-tests
- SWE-agent: https://arxiv.org/abs/2405.15793 · OpenHands: https://docs.all-hands.dev/ · SWE-bench Verified: https://openai.com/index/introducing-swe-bench-verified/
- GitHub Copilot coding agent: https://docs.github.com/en/copilot/concepts/agents/coding-agent/about-coding-agent · firewall: https://docs.github.com/en/copilot/customizing-copilot/customizing-or-disabling-the-firewall-for-copilot-coding-agent
- Devin: https://docs.devin.ai/ · Factory: https://docs.factory.ai/
- Meta TestGen-LLM: https://arxiv.org/abs/2402.09171 · Meta mutation-guided test generation: https://arxiv.org/abs/2501.12862
- Google AutoCommenter: https://arxiv.org/abs/2405.13565 · ML code review fixes: https://research.google/blog/resolving-code-review-comments-with-ml/
- GitHub protected branches / CODEOWNERS: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches · https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners · PR review UI: https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/reviewing-changes-in-pull-requests/reviewing-proposed-changes-in-a-pull-request
- OPA: https://www.openpolicyagent.org/docs/latest/ · decision logs: https://www.openpolicyagent.org/docs/latest/management-decision-logs/
- SLSA provenance: https://slsa.dev/spec/v1.0/provenance · in-toto attestation: https://github.com/in-toto/attestation · transparency logs: https://transparency.dev/
- AWS break-glass: https://docs.aws.amazon.com/whitepapers/latest/organizing-your-aws-environment/break-glass-access.html
- ADRs: https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions · https://adr.github.io/ · Oxide RFD: https://rfd.shared.oxide.computer/rfd/0001 · Rust RFCs: https://github.com/rust-lang/rfcs
- ChatPRD: https://www.chatprd.ai/ · Productboard insights: https://www.productboard.com/product/insights/
- OpenTelemetry GenAI semconv: https://opentelemetry.io/docs/specs/semconv/gen-ai/ · LangSmith: https://docs.smith.langchain.com/ · Langfuse: https://langfuse.com/docs/tracing
- DORA: https://dora.dev/guides/dora-metrics-four-keys/ · Support metrics: https://www.zendesk.com/blog/customer-service-metrics/
- Vercel Geist: https://vercel.com/geist/introduction · https://vercel.com/geist/colors · Raycast: https://manual.raycast.com/ · Radix Colors scale: https://www.radix-ui.com/colors/docs/palette-composition/understanding-the-scale
- SSE spec: https://html.spec.whatwg.org/multipage/server-sent-events.html · WCAG 2.2 contrast: https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
