# Known limitations

## Scope and realism
- **The target app is a seeded local fixture** (`target_app/`: a small dashboard module, a SQLite ledger created by `desk/infra/fixtures.py`, a log file, a policy and a dialer config). Nothing touches a real system; `/api/health` reports `production_access: false`.
- **Patches are never merged or deployed.** "Closed" means verified in the sandbox and accepted by the requester. The diff is the deliverable.
- **Remediation is template-based.** Only the missing-status-filter fix (`desk/app/remediation.py:missing_status_filter`) exists. Other root causes escalate to a human, by design. The LLM never writes patches.
- **Classification is weighted keyword rules** (`desk/domain/playbooks.py:classify`), optionally refined by an LLM when `ANTHROPIC_API_KEY` is set. Investigation can reclassify on evidence (policy → bug). Evals run with the LLM off, so they measure the rules.
- **The research brief (`docs/RESEARCH.md`) was written from model knowledge.** Links and product claims in it have not been re-verified.

## Security
- **Identity is a header** (`X-Actor: name:role`). The server enforces roles on that claim, but there is no authentication: anyone who can reach the port can claim any role. It binds to `127.0.0.1` by default.
- **The sandbox is a temp-directory copy plus a subprocess** with a minimal environment and a timeout. That isn't OS-level isolation (no container, seccomp, or network block), so use a container or VM before running untrusted code.
- **The hash chain is tamper-evident, not tamper-proof.** Someone with write access to the SQLite file can rewrite the whole chain consistently; anchoring the head hash externally would close that.

## Behaviour
- **Live updates show completed commands, not mid-run progress.** All events of one command commit together, so the SSE stream (`/api/requests/{id}/stream`) delivers a whole investigation once it finishes rather than step by step.
- **No background worker.** Stale approvals expire when they're used (30-minute TTL), SLA breaches are computed on read, and nobody is nudged.
- **Reads fold every stream.** `list` and `metrics` replay all events, fine for hundreds of requests, not for many thousands (add a snapshot/read-model table).
- **Single process, single SQLite file.** Optimistic concurrency is correct across threads and processes sharing the file, but there's no horizontal scaling story.

## Developer experience
- **The unit suite takes ~25 s** because reproductions run 3× before a patch and the suite 3× after it (the flakiness guard), each in a fresh sandbox copy.
- **E2E tests need Playwright + Chromium**, which are not stdlib; they're skipped when Playwright isn't importable (`make e2e-setup`, then `make e2e E2E_PY=.venv-e2e/bin/python`).
