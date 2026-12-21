"""SQLAlchemy ORM models. Mirrors section 5 of SPEC.md.

Works on SQLite (default) and Postgres: JSON columns use the generic JSON type.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from agentscope.core.enums import (
    BASELINE_PERTURBATION_ID,
    ChangelogKind,
    Difficulty,
    EvalMethod,
    FailureCategory,
    RunStatus,
    SpanKind,
    SpanStatus,
    Split,
    Strategy,
    TaskType,
)


def _in(column: str, enum_cls: type[Any]) -> str:
    values = ", ".join(f"'{m.value}'" for m in enum_cls)
    return f"{column} IN ({values})"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend.

    SQLite discards tzinfo, which would silently return naive datetimes. This stores
    UTC and always returns aware UTC values. Naive inputs are rejected, not guessed.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime not allowed; use timezone-aware values")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    # Named constraints keep Alembic migrations portable (SQLite batch mode).
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


# Catalog ---------------------------------------------------------------------


class Task(Base):
    __tablename__ = "task"
    __table_args__ = (
        CheckConstraint(_in("type", TaskType), name="type_valid"),
        CheckConstraint(
            "difficulty IS NULL OR " + _in("difficulty", Difficulty), name="difficulty_valid"
        ),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False)
    type: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    difficulty: Mapped[str | None] = mapped_column(String)
    dataset_name: Mapped[str | None] = mapped_column(String)
    dataset_license: Mapped[str | None] = mapped_column(String)
    metrics: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, server_default=func.now()
    )

    cases: Mapped[list[TaskCase]] = relationship(back_populates="task")


class TaskCase(Base):
    __tablename__ = "task_case"
    __table_args__ = (CheckConstraint(_in("split", Split), name="split_valid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[str] = mapped_column(ForeignKey("task.id"), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    expected: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    split: Mapped[str] = mapped_column(String, nullable=False, default=Split.TEST.value)
    content_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)

    task: Mapped[Task] = relationship(back_populates="cases")


class Model(Base):
    __tablename__ = "model"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # e.g. 'ollama/qwen2.5:7b'
    provider: Mapped[str] = mapped_column(String, nullable=False)
    display_name: Mapped[str] = mapped_column(String, nullable=False)
    is_local: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    price_in_per_mtok: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    price_out_per_mtok: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    context_window: Mapped[int | None] = mapped_column(Integer)


class Agent(Base):
    __tablename__ = "agent"
    __table_args__ = (CheckConstraint(_in("strategy", Strategy), name="strategy_valid"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    strategy: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    versions: Mapped[list[AgentVersion]] = relationship(back_populates="agent")


class AgentVersion(Base):
    __tablename__ = "agent_version"
    __table_args__ = (UniqueConstraint("agent_id", "version", name="uq_agent_version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    agent_id: Mapped[str] = mapped_column(ForeignKey("agent.id"), nullable=False)
    version: Mapped[str] = mapped_column(String, nullable=False)
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    prompt_hash: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, server_default=func.now()
    )

    agent: Mapped[Agent] = relationship(back_populates="versions")


class Perturbation(Base):
    __tablename__ = "perturbation"
    __table_args__ = (CheckConstraint("severity BETWEEN 0 AND 3", name="severity_range"),)

    # The baseline row (id 'none', severity 0) means "clean input".
    id: Mapped[str] = mapped_column(String, primary_key=True)  # e.g. 'typo_noise@2'
    kind: Mapped[str] = mapped_column(String, nullable=False)
    severity: Mapped[int] = mapped_column(Integer, nullable=False)
    params: Mapped[dict[str, Any] | None] = mapped_column(JSON)


# Execution -------------------------------------------------------------------


class Benchmark(Base):
    __tablename__ = "benchmark"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    git_sha: Mapped[str | None] = mapped_column(String)
    seed: Mapped[int | None] = mapped_column(Integer)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    notes: Mapped[str | None] = mapped_column(Text)


class Run(Base):
    __tablename__ = "run"
    __table_args__ = (
        CheckConstraint(_in("status", RunStatus), name="status_valid"),
        UniqueConstraint(
            "benchmark_id",
            "case_id",
            "agent_version_id",
            "model_id",
            "perturbation_id",
            "repetition",
            name="uq_run_identity",
        ),
        Index("idx_run_agent_model", "agent_version_id", "model_id"),
        Index("idx_run_case", "case_id"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)  # uuid
    benchmark_id: Mapped[int | None] = mapped_column(ForeignKey("benchmark.id"))
    case_id: Mapped[int] = mapped_column(ForeignKey("task_case.id"), nullable=False)
    agent_version_id: Mapped[int] = mapped_column(ForeignKey("agent_version.id"), nullable=False)
    model_id: Mapped[str] = mapped_column(ForeignKey("model.id"), nullable=False)
    perturbation_id: Mapped[str] = mapped_column(
        ForeignKey("perturbation.id"),
        nullable=False,
        default=BASELINE_PERTURBATION_ID,
        server_default=BASELINE_PERTURBATION_ID,
    )
    repetition: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String, nullable=False)
    final_output: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    step_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    spans: Mapped[list[Span]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Span.seq",
    )
    evaluations: Mapped[list[Evaluation]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )
    failures: Mapped[list[Failure]] = relationship(
        back_populates="run", cascade="all, delete-orphan", passive_deletes=True
    )


class Span(Base):
    __tablename__ = "span"
    __table_args__ = (
        CheckConstraint(_in("kind", SpanKind), name="kind_valid"),
        CheckConstraint(_in("status", SpanStatus), name="status_valid"),
        Index("idx_span_run", "run_id", "seq"),
    )

    id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), nullable=False)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("span.id"))
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    input: Mapped[Any | None] = mapped_column(JSON)
    output: Mapped[Any | None] = mapped_column(JSON)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String, nullable=False, default=SpanStatus.OK.value)
    error: Mapped[str | None] = mapped_column(Text)

    run: Mapped[Run] = relationship(back_populates="spans")
    tool_call: Mapped[ToolCall | None] = relationship(
        back_populates="span", cascade="all, delete-orphan", passive_deletes=True, uselist=False
    )


class ToolCall(Base):
    __tablename__ = "tool_call"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    span_id: Mapped[str] = mapped_column(ForeignKey("span.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), nullable=False)
    tool_name: Mapped[str] = mapped_column(String, nullable=False)
    args: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    result: Mapped[Any | None] = mapped_column(JSON)
    was_valid_call: Mapped[bool | None] = mapped_column(Boolean)
    was_expected: Mapped[bool | None] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text)

    span: Mapped[Span] = relationship(back_populates="tool_call")


# Evaluation ------------------------------------------------------------------


class Evaluation(Base):
    __tablename__ = "evaluation"
    __table_args__ = (
        CheckConstraint(_in("method", EvalMethod), name="method_valid"),
        CheckConstraint("score BETWEEN 0 AND 1", name="score_range"),
        UniqueConstraint("run_id", "metric", "method", name="uq_evaluation_metric"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), nullable=False)
    metric: Mapped[str] = mapped_column(String, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    passed: Mapped[bool | None] = mapped_column(Boolean)
    method: Mapped[str] = mapped_column(String, nullable=False)
    judge_model: Mapped[str | None] = mapped_column(String)
    explanation: Mapped[str | None] = mapped_column(Text)

    run: Mapped[Run] = relationship(back_populates="evaluations")


class Failure(Base):
    __tablename__ = "failure"
    __table_args__ = (CheckConstraint(_in("category", FailureCategory), name="category_valid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    step_seq: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[str | None] = mapped_column(Text)

    run: Mapped[Run] = relationship(back_populates="failures")


class Consistency(Base):
    __tablename__ = "consistency"

    benchmark_id: Mapped[int] = mapped_column(ForeignKey("benchmark.id"), primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("task_case.id"), primary_key=True)
    agent_version_id: Mapped[int] = mapped_column(ForeignKey("agent_version.id"), primary_key=True)
    model_id: Mapped[str] = mapped_column(ForeignKey("model.id"), primary_key=True)
    k: Mapped[int] = mapped_column(Integer, nullable=False)
    agreement: Mapped[float] = mapped_column(Float, nullable=False)
    score_std: Mapped[float] = mapped_column(Float, nullable=False)


class ChangelogEntry(Base):
    __tablename__ = "changelog_entry"
    __table_args__ = (CheckConstraint(_in("kind", ChangelogKind), name="kind_valid"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    benchmark_id: Mapped[int] = mapped_column(ForeignKey("benchmark.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    subject: Mapped[str] = mapped_column(String, nullable=False)
    delta: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, server_default=func.now()
    )


class Comparison(Base):
    __tablename__ = "comparison"

    id: Mapped[str] = mapped_column(String, primary_key=True)  # short slug
    case_id: Mapped[int] = mapped_column(ForeignKey("task_case.id"), nullable=False)
    run_a_id: Mapped[str] = mapped_column(ForeignKey("run.id"), nullable=False)
    run_b_id: Mapped[str] = mapped_column(ForeignKey("run.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), nullable=False, default=_utcnow, server_default=func.now()
    )
