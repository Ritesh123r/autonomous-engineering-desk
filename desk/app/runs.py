"""Agent run trace: a plan, then every probe/sandbox call as a timed step.

A :class:`Run` collects events in memory (``plan_proposed``, ``step_started``/``step_finished``,
``evidence_added``, ``hypothesis_recorded`` ...) and hands back the evidence/hypothesis ids those
events will get once folded, so hypotheses can cite evidence by id. If a step raises, it is recorded
as failed (with the error) and the exception propagates; the caller keeps ``run.events`` so the
failed step is still logged when it escalates.
"""

import time
from typing import Any, Callable, Optional

from ..infra import clock

Event = tuple[str, dict]


def _summary(result: Any) -> str:
    if isinstance(result, list):
        return f"{len(result)} result(s)"
    if isinstance(result, dict) and "passed" in result:
        return "passed" if result["passed"] else "failed"
    text = repr(result)
    return text if len(text) <= 120 else text[:117] + "..."


class Run:
    def __init__(self, r, plan: Optional[list[str]] = None):
        self.events: list[Event] = []
        self._ev = len(r.evidence)
        self._hyp = len(r.hypotheses)
        self._step = len(r.steps)
        self.plan_ids = {}
        if plan:
            items = [{"id": f"P{i + 1}", "title": title} for i, title in enumerate(plan)]
            self.plan_ids = {it["title"]: it["id"] for it in items}
            self.events.append(("plan_proposed", {"steps": items}))

    def step(self, name: str, tool: str, fn: Callable, *args, summary: Optional[Callable] = None, **kwargs):
        self._step += 1
        sid = f"S{self._step}"
        plan_id = self.plan_ids.get(name)
        self.events.append(
            ("step_started", {"id": sid, "name": name, "tool": tool, "plan_id": plan_id, "started_at": clock.iso()})
        )
        t0 = time.monotonic()
        try:
            result = fn(*args, **kwargs)
        except Exception as e:
            self._finish(sid, "failed", t0, "", f"{type(e).__name__}: {str(e)[:300]}")
            raise
        self._finish(sid, "done", t0, (summary or _summary)(result), None)
        return result

    def _finish(self, sid, status, t0, summary, error):
        self.events.append(
            (
                "step_finished",
                {
                    "id": sid,
                    "status": status,
                    "duration_ms": int((time.monotonic() - t0) * 1000),
                    "finished_at": clock.iso(),
                    "summary": summary,
                    "error": error,
                },
            )
        )

    def evidence(self, probe: str, source: str, observation: str, kind: str, data: Optional[dict] = None) -> str:
        self._ev += 1
        self.events.append(
            (
                "evidence_added",
                {"probe": probe, "source": source, "observation": observation, "kind": kind, "data": data or {}},
            )
        )
        return f"E{self._ev}"

    def hypothesis(
        self, statement: str, status: str, confidence: float, supports: list[str], contradicts: list[str], basis: str
    ) -> str:
        self._hyp += 1
        hid = f"H{self._hyp}"
        self.events.append(
            (
                "hypothesis_recorded",
                {
                    "id": hid,
                    "statement": statement,
                    "status": status,
                    "confidence": round(confidence, 2),
                    "supports": supports,
                    "contradicts": contradicts,
                    "basis": basis,
                },
            )
        )
        return hid

    def add(self, typ: str, data: dict):
        self.events.append((typ, data))
