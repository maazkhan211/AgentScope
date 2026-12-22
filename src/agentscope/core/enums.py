"""Controlled vocabularies shared by the domain models and the database."""

from __future__ import annotations

from enum import StrEnum


class TaskType(StrEnum):
    SUMMARIZE = "summarize"
    EXTRACT = "extract"
    QA_KB = "qa_kb"
    TOOL_CALL = "tool_call"
    RESEARCH = "research"
    TRIAGE = "triage"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class Split(StrEnum):
    DEV = "dev"
    TEST = "test"


class Strategy(StrEnum):
    DIRECT = "direct"
    REACT = "react"
    PLAN_EXECUTE = "plan_execute"
    GRAPH = "graph"
    EXTERNAL = "external"  # someone else's agent, wrapped by an adapter


class RunStatus(StrEnum):
    SUCCESS = "success"
    FAILED = "failed"
    TIMEOUT = "timeout"
    ERROR = "error"
    BUDGET_EXCEEDED = "budget_exceeded"


class SpanKind(StrEnum):
    STEP = "step"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    RETRIEVAL = "retrieval"
    EVALUATION = "evaluation"


class SpanStatus(StrEnum):
    OK = "ok"
    ERROR = "error"


class EvalMethod(StrEnum):
    DETERMINISTIC = "deterministic"
    LLM_JUDGE = "llm_judge"
    HUMAN = "human"


class FailureCategory(StrEnum):
    WRONG_ANSWER = "wrong_answer"
    HALLUCINATION = "hallucination"
    INVALID_JSON = "invalid_json"
    WRONG_TOOL = "wrong_tool"
    BAD_TOOL_ARGS = "bad_tool_args"
    TOOL_ERROR = "tool_error"
    LOOP_OR_STALL = "loop_or_stall"
    TIMEOUT = "timeout"
    REFUSAL = "refusal"
    FORMAT_VIOLATION = "format_violation"
    CONTEXT_OVERFLOW = "context_overflow"
    OTHER = "other"


class ChangelogKind(StrEnum):
    RANK_CHANGE = "rank_change"
    REGRESSION = "regression"
    IMPROVEMENT = "improvement"
    NEW_MODEL = "new_model"
    NEW_TASK = "new_task"


# Id of the "no perturbation" baseline row seeded into the database.
BASELINE_PERTURBATION_ID = "none"
