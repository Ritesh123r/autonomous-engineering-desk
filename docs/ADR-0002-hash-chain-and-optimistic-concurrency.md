# ADR-0002: Hash-chained event log and optimistic concurrency

## Status
Accepted (0.3).

## Context
The event log is the audit record for approvals and code changes, so it must be append-only and any after-the-fact edit must be detectable. Commands are also checked against a projection ("is there a live approval?"), and two concurrent commands that both pass the check must not both commit (e.g. two approvals, or approve racing execute).

## Decision
- **Append-only + hash chain.** `desk/infra/events.py` installs triggers that reject `UPDATE`/`DELETE` on `events`. Each row stores `prev_hash` and `hash = chain_hash(prev_hash, type, actor, data, ts)` (SHA-256), chained across the whole log in `seq` order. `EventStore.verify()` (exposed as `GET /api/verify`) recomputes the chain and reports the first broken `seq`. Older databases are migrated on open: columns added and the chain backfilled.
- **Optimistic concurrency.** Every command folds the stream, records the `version` it read, and calls `EventStore.append(request_id, actor, events, expected_version)`. The append opens `BEGIN IMMEDIATE` (taking the write lock before the check), compares the current stream version, and raises `ConcurrencyConflict` (HTTP 409) if it moved. All events of one command commit in one transaction.

## Consequences
- Five simultaneous approvals yield exactly one (`tests/test_concurrency.py::test_simultaneous_approvals_grant_exactly_one`); tampering and deleted rows are detected (`tests/test_governance.py::HashChainTests`).
- Clients must reload and retry on 409; the UI refreshes the view and shows a toast.
- Tamper-evident, not tamper-proof: a writer with file access could rebuild the whole chain. Anchoring the head hash elsewhere is the next step.
- Whole-command transactions mean SSE shows finished runs, not live steps.
