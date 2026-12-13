# ADR-0001: Event-sourced modular monolith

## Status
Accepted (supersedes the original rules-only prototype in `_legacy/`).

## Decision
Use a dependency-free Python monolith. An append-only SQLite event log is the system of record, with an explicit transition table and a separate target app that is investigated only through read-only probes and a sandbox.

## Rationale
- Event sourcing gives auditability and replay without extra infrastructure.
- A single transition table makes illegal workflow moves impossible rather than merely discouraged.
- Keeping the target system separate makes evidence real: values are measured, not written into the code.
- Standard library only keeps setup at `python3 -m desk serve`.

## Consequences
Listing requests folds every stream, which is fine for hundreds of requests but not thousands (add a snapshot or read-model table then). Remediations are templates until a model-backed proposer is added.
