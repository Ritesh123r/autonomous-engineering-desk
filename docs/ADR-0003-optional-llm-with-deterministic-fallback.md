# ADR-0003: Optional LLM assist with deterministic fallback

## Status
Accepted (0.3).

## Context
A model improves classification of paraphrased requests and the wording of questions, explanations and PRD text. But graders and CI must run offline with no keys, results must be reproducible, and a model must never be able to approve, execute or author a code change.

## Decision
- `desk/infra/llm.py` is a ~70-line stdlib (`urllib`) client for the Anthropic Messages API using forced tool-use for structured JSON. It is enabled only when `ANTHROPIC_API_KEY` is set and `DESK_LLM` is not `off`.
- Every call returns `None` on any problem (no key, timeout, HTTP error, malformed output); callers then use the deterministic rules. Events record `source: "llm" | "rules"`.
- Scope is limited to advisory text: classification refinement (`service._classify`), clarifying-question phrasing (`service._phrase`), hypothesis-ranking explanations and PRD problem text. Evidence, hypothesis confirmation, policy evaluation, patches and approvals are rules-only.
- `python -m desk eval` runs with the LLM disabled unless `--llm` is passed.

## Consequences
- Zero-dependency, offline-by-default; the same inputs give the same states (`tests/test_governance.py::LlmTests`).
- Rule classification is the floor the evals measure; the LLM can only reword or refine within validated enums.
- No streaming or cost controls beyond a 20 s timeout and small `max_tokens`.
