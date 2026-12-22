"""Canary agents: scorer sanity checks that need no model.

* ``oracle``  always answers perfectly         -> must score 1.0 on every case
* ``garbage`` always answers nonsense          -> must score ~0 on every case
* ``abstain`` always says "not available"      -> must score only on unanswerable questions

If a canary misbehaves, the scorers (not the agents) are wrong, and no leaderboard built on
them can be trusted. ``agentscope selfcheck`` and the test suite both run these.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from agentscope.core.enums import RunStatus, TaskType
from agentscope.core.models import RunRecord, SpanRecord, ToolCallRecord
from agentscope.evaluators.evaluate import evaluate
from agentscope.tasks.generators import generate_cases
from agentscope.tasks.spec import TaskSpec

ORACLE, GARBAGE, ABSTAIN = "oracle", "garbage", "abstain"
GARBAGE_TEXT = "Lorem ipsum 0.01 banana."
ABSTAIN_TEXT = "That information is not available."


def canary_output(
    kind: str, task_type: str, expected: dict[str, Any]
) -> tuple[str, list[ToolCallRecord]]:
    """The reply (and tool calls) a canary of ``kind`` gives for one case."""
    if kind == GARBAGE:
        return GARBAGE_TEXT, []
    if kind == ABSTAIN:
        return ABSTAIN_TEXT, []
    if kind != ORACLE:
        raise ValueError(f"unknown canary {kind!r}")

    if task_type == TaskType.EXTRACT.value:
        return json.dumps(expected), []
    if task_type == TaskType.QA_KB.value:
        if not expected["answerable"]:
            return "The knowledge base does not contain that information.", []
        return f"The answer is {expected['answers'][0]}.", []
    if task_type == TaskType.TOOL_CALL.value:
        call = ToolCallRecord(
            tool_name="calculator", args={"expression": "..."}, result=expected["value"],
            was_valid_call=True,
        )  # fmt: skip
        return f"The total is ${expected['value']:.2f}.", [call]
    if task_type == TaskType.SUMMARIZE.value:
        return "Founded in " + ", ".join(expected["key_facts"]) + ".", []
    if task_type == TaskType.RESEARCH.value:
        answer = " and ".join(expected["key_facts"])
        return json.dumps({"answer": answer, "sources": expected["supporting"]}), []
    if task_type == TaskType.TRIAGE.value:
        return json.dumps(expected), []
    raise ValueError(f"no oracle for task type {task_type!r}")


def _synthetic_run(output: str, calls: list[ToolCallRecord]) -> RunRecord:
    now = datetime.now(UTC)
    spans = [
        SpanRecord(
            id=f"t{i}", seq=i, kind="tool_call", name=c.tool_name, started_at=now, tool_call=c
        )
        for i, c in enumerate(calls)
    ]
    return RunRecord(
        id="canary", case_id=0, agent_version_id=0, model_id="canary/none",
        status=RunStatus.SUCCESS, final_output=output, started_at=now, spans=spans,
    )  # fmt: skip


@dataclass(frozen=True)
class CanaryResult:
    task_id: str
    kind: str
    n_cases: int
    mean_primary: float
    ok: bool
    expectation: str


def run_canaries(spec: TaskSpec) -> list[CanaryResult]:
    """Score every canary over every generated case (dev and test) of ``spec``."""
    from agentscope.core.enums import Split

    cases = [c for split in (Split.DEV, Split.TEST) for c in generate_cases(spec, split)]
    cfg = spec.eval_config()
    results = []
    for kind in (ORACLE, GARBAGE, ABSTAIN):
        scores = []
        for case in cases:
            output, calls = canary_output(kind, spec.type.value, case.expected)
            rows, _ = evaluate(spec.type.value, cfg, case.expected, _synthetic_run(output, calls))
            scores.append(next(r.score for r in rows if r.metric == "primary"))
        mean = sum(scores) / len(scores)

        if kind == ORACLE:
            ok, expectation = min(scores) == 1.0 or mean >= 0.999, "all cases score 1.0"
        elif kind == GARBAGE:
            ok, expectation = max(scores) <= 0.05, "every case scores about 0"
        else:  # abstain: scores 1 exactly on unanswerable QA questions, 0 elsewhere
            if spec.type is TaskType.QA_KB:
                share = sum(1 for c in cases if not c.expected["answerable"]) / len(cases)
                ok = abs(mean - share) < 1e-9
                expectation = f"scores equal the unanswerable share ({share:.2f})"
            else:
                ok, expectation = max(scores) <= 0.05, "scores about 0 (nothing to abstain from)"
        results.append(CanaryResult(spec.id, kind, len(cases), mean, ok, expectation))
    return results
