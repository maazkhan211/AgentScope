"""Per-task-type deterministic scorers.

Each scorer returns metrics in [0, 1] plus one ``primary`` score, the number the leaderboard
ranks on. Scores are pure functions of (expected, output, tool calls): no model, no network.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import jsonschema

from agentscope.agents.parsing import extract_json_object
from agentscope.core.enums import TaskType
from agentscope.core.models import ToolCallRecord
from agentscope.evaluators import text as T

RESEARCH_FACT_WEIGHT = 0.7  # research_score = 0.7 * fact_recall + 0.3 * citation_f1
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class Scored:
    primary: float
    metrics: dict[str, float] = field(default_factory=dict)
    notes: dict[str, str] = field(default_factory=dict)


# -- extract ---------------------------------------------------------------------------------


def _values_match(gold: Any, pred: Any) -> bool:
    if isinstance(gold, bool) or isinstance(pred, bool):
        return gold is pred
    if isinstance(gold, (int, float)):
        try:
            return abs(float(pred) - float(gold)) <= 0.005
        except (TypeError, ValueError):
            return False
    if not isinstance(pred, str):
        return False
    if isinstance(gold, str) and _ISO_DATE.match(gold):
        return pred.strip() == gold
    return T.normalize(str(gold)) == T.normalize(pred)


def field_f1(gold: dict[str, Any], pred: dict[str, Any]) -> float:
    """F1 over fields: extra keys cost precision, missing or wrong keys cost recall."""
    if not gold:
        return float(not pred)
    if not pred:
        return 0.0
    hits = sum(1 for k, v in gold.items() if k in pred and _values_match(v, pred[k]))
    if hits == 0:
        return 0.0
    precision, recall = hits / len(pred), hits / len(gold)
    return 2 * precision * recall / (precision + recall)


def score_extract(cfg: dict[str, Any], expected: dict[str, Any], output: str) -> Scored:
    obj = extract_json_object(output)
    json_valid = float(obj is not None)
    schema = cfg.get("output_schema")
    schema_valid = json_valid
    if obj is not None and schema:
        try:
            jsonschema.validate(obj, schema)
        except jsonschema.ValidationError:
            schema_valid = 0.0
    f1 = field_f1(expected, obj) if obj is not None else 0.0
    notes = {}
    if obj is not None and f1 < 1:
        wrong = [k for k, v in expected.items() if k not in obj or not _values_match(v, obj[k])]
        notes["field_f1"] = "wrong or missing: " + ", ".join(wrong)
    return Scored(
        primary=f1,
        metrics={"json_valid": json_valid, "schema_valid": schema_valid, "field_f1": f1},
        notes=notes,
    )


# -- qa_kb -----------------------------------------------------------------------------------


def score_qa(expected: dict[str, Any], output: str) -> Scored:
    if expected.get("answerable", True):
        answers: list[str] = expected.get("answers", [])
        correct = float(any(T.contains(output, a) for a in answers))
        em = float(any(T.exact_match(output, a) for a in answers))
        f1 = max((T.token_f1(output, a) for a in answers), default=0.0)
        return Scored(
            primary=correct,
            metrics={"qa_correct": correct, "exact_match": em, "token_f1": f1},
        )
    abstained = float(T.abstains(output))
    return Scored(
        primary=abstained,
        metrics={
            "qa_correct": abstained,
            "abstention_correct": abstained,
            "hallucinated": 1 - abstained,
        },
    )


# -- tool_call -------------------------------------------------------------------------------


def score_tool(expected: dict[str, Any], output: str, calls: list[ToolCallRecord]) -> Scored:
    correct = float(T.numeric_match(output, float(expected["value"])))
    wanted: list[str] = expected.get("expected_tools", [])
    succeeded = {c.tool_name for c in calls if c.error is None}
    name_acc = (sum(t in succeeded for t in wanted) / len(wanted)) if wanted else 1.0
    arg_validity = (sum(bool(c.was_valid_call) for c in calls) / len(calls)) if calls else 0.0
    return Scored(
        primary=correct,
        metrics={
            "numeric_correct": correct,
            "tool_name_accuracy": name_acc,
            "arg_validity": arg_validity if wanted else 1.0,
        },
    )


# -- summarize -------------------------------------------------------------------------------


def score_summary(expected: dict[str, Any], output: str) -> Scored:
    recall = T.fact_recall(output, expected["key_facts"])
    within = float(
        T.sentence_count(output) <= int(expected["max_sentences"]) and bool(output.strip())
    )
    primary = recall * within
    notes = {}
    missing = [f for f in expected["key_facts"] if not T.contains(output, f)]
    if missing:
        notes["fact_recall"] = "missing: " + ", ".join(missing)
    return Scored(
        primary=primary,
        metrics={
            "fact_recall": recall,
            "length_ok": within,
            "fact_recall_within_limit": primary,
        },
        notes=notes,
    )


# -- research --------------------------------------------------------------------------------


def _citation_f1(cited: list[str], supporting: list[str]) -> float:
    c, s = set(cited), set(supporting)
    hits = len(c & s)
    if not c or not s or hits == 0:
        return 0.0
    precision, recall = hits / len(c), hits / len(s)
    return 2 * precision * recall / (precision + recall)


def score_research(expected: dict[str, Any], output: str) -> Scored:
    obj = extract_json_object(output)
    json_valid = float(obj is not None and "answer" in obj)
    answer_text = str(obj["answer"]) if json_valid and obj is not None else output
    raw_sources = obj.get("sources") if obj else None
    cited = [str(s) for s in raw_sources] if isinstance(raw_sources, list) else []
    recall = T.fact_recall(answer_text, expected["key_facts"])
    citation = _citation_f1(cited, expected["supporting"])
    valid = set(expected.get("valid_sources", []))
    valid_ratio = (sum(c in valid for c in cited) / len(cited)) if cited and valid else 0.0
    primary = RESEARCH_FACT_WEIGHT * recall + (1 - RESEARCH_FACT_WEIGHT) * citation
    return Scored(
        primary=primary,
        metrics={
            "json_valid": json_valid,
            "fact_recall": recall,
            "citation_f1": citation,
            "citation_validity": valid_ratio,
            "research_score": primary,
        },
    )


# -- triage: classify an incident log ------------------------------------------------------------

SEVERITY_LEVELS = ("low", "medium", "high", "critical")
SEVERITY_WEIGHT = 0.7  # triage_score = 0.7 * severity_score + 0.3 * layer_match


def score_triage(expected: dict[str, Any], output: str) -> Scored:
    """Severity is ordinal, so one level off earns partial credit; the layer is exact."""
    obj = extract_json_object(output)
    json_valid = float(obj is not None)
    pred = obj or {}
    sev = str(pred.get("severity", "")).strip().lower()
    layer = str(pred.get("layer", "")).strip().lower()
    gold_sev = SEVERITY_LEVELS.index(expected["severity"])
    sev_score = (
        1 - abs(SEVERITY_LEVELS.index(sev) - gold_sev) / (len(SEVERITY_LEVELS) - 1)
        if sev in SEVERITY_LEVELS
        else 0.0
    )
    layer_ok = float(layer == expected["layer"])
    primary = SEVERITY_WEIGHT * sev_score + (1 - SEVERITY_WEIGHT) * layer_ok
    notes = {}
    if primary < 1:
        notes["triage"] = (
            f"severity {sev or '?'} (expected {expected['severity']}), "
            f"layer {layer or '?'} (expected {expected['layer']})"
        )
    return Scored(
        primary=primary,
        metrics={
            "json_valid": json_valid,
            "severity_score": sev_score,
            "severity_exact": float(sev == expected["severity"]),
            "layer_match": layer_ok,
        },
        notes=notes,
    )


def score(
    task_type: str,
    cfg: dict[str, Any],
    expected: dict[str, Any],
    output: str,
    calls: list[ToolCallRecord],
) -> Scored:
    if task_type == TaskType.EXTRACT.value:
        return score_extract(cfg, expected, output)
    if task_type == TaskType.QA_KB.value:
        return score_qa(expected, output)
    if task_type == TaskType.TOOL_CALL.value:
        return score_tool(expected, output, calls)
    if task_type == TaskType.SUMMARIZE.value:
        return score_summary(expected, output)
    if task_type == TaskType.RESEARCH.value:
        return score_research(expected, output)
    if task_type == TaskType.TRIAGE.value:
        return score_triage(expected, output)
    raise ValueError(f"no scorer for task type {task_type!r}")
