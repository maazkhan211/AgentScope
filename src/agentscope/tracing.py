"""Builds the span tree for one run and accumulates token and cost totals."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from agentscope.core.cost import compute_cost_usd
from agentscope.core.enums import SpanKind, SpanStatus
from agentscope.core.models import SpanRecord, ToolCallRecord
from agentscope.tools.base import ToolResult


class TraceBuilder:
    def __init__(self, *, price_in_per_mtok: float = 0.0, price_out_per_mtok: float = 0.0) -> None:
        self.price_in_per_mtok = price_in_per_mtok
        self.price_out_per_mtok = price_out_per_mtok
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = 0.0
        self._spans: list[SpanRecord] = []
        self._stack: list[str] = []
        self._seq = 0

    @property
    def is_paid(self) -> bool:
        return self.price_in_per_mtok > 0 or self.price_out_per_mtok > 0

    @property
    def spans(self) -> list[SpanRecord]:
        return sorted(self._spans, key=lambda s: s.seq)

    def _take_seq(self) -> int:
        seq = self._seq
        self._seq += 1
        return seq

    @property
    def _parent(self) -> str | None:
        return self._stack[-1] if self._stack else None

    @contextmanager
    def step(self, name: str, *, input: Any | None = None) -> Iterator[str]:  # noqa: A002
        """A logical step. Spans recorded inside become its children. Errors are recorded."""
        span_id = uuid.uuid4().hex
        seq = self._take_seq()
        parent = self._parent
        started_at = datetime.now(UTC)
        t0 = time.perf_counter()
        status, error = SpanStatus.OK, None
        self._stack.append(span_id)
        try:
            yield span_id
        except BaseException as exc:
            status, error = SpanStatus.ERROR, f"{type(exc).__name__}: {exc}"[:500]
            raise
        finally:
            self._stack.pop()
            self._spans.append(
                SpanRecord(
                    id=span_id,
                    parent_id=parent,
                    seq=seq,
                    kind=SpanKind.STEP,
                    name=name,
                    input=input,
                    started_at=started_at,
                    duration_ms=int((time.perf_counter() - t0) * 1000),
                    status=status,
                    error=error,
                )
            )

    def record_llm_call(
        self,
        *,
        name: str,
        input: Any,  # noqa: A002
        output: Any | None,
        input_tokens: int,
        output_tokens: int,
        started_at: datetime,
        duration_ms: int,
        error: str | None = None,
    ) -> float:
        """Record one model call and return its cost in USD."""
        cost = compute_cost_usd(
            input_tokens, output_tokens, self.price_in_per_mtok, self.price_out_per_mtok
        )
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.cost_usd += cost
        self._spans.append(
            SpanRecord(
                id=uuid.uuid4().hex,
                parent_id=self._parent,
                seq=self._take_seq(),
                kind=SpanKind.LLM_CALL,
                name=name,
                input=input,
                output=output,
                started_at=started_at,
                duration_ms=duration_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                status=SpanStatus.ERROR if error else SpanStatus.OK,
                error=error,
            )
        )
        return cost

    def record_external(
        self,
        *,
        kind: SpanKind,
        name: str,
        input: Any,  # noqa: A002
        output: Any | None,
        started_at: datetime,
        duration_ms: int,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        error: str | None = None,
    ) -> None:
        """Record a step reported by an external agent (we did not observe it directly)."""
        self.input_tokens += input_tokens or 0
        self.output_tokens += output_tokens or 0
        cost = compute_cost_usd(
            input_tokens or 0, output_tokens or 0, self.price_in_per_mtok, self.price_out_per_mtok
        )
        self.cost_usd += cost
        self._spans.append(
            SpanRecord(
                id=uuid.uuid4().hex,
                parent_id=self._parent,
                seq=self._take_seq(),
                kind=kind,
                name=name,
                input=input,
                output=output,
                started_at=started_at,
                duration_ms=duration_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_usd=cost,
                status=SpanStatus.ERROR if error else SpanStatus.OK,
                error=error,
            )
        )

    def record_tool_call(self, result: ToolResult) -> None:
        """Record one tool invocation as a span carrying a structured ToolCallRecord."""
        self._spans.append(
            SpanRecord(
                id=uuid.uuid4().hex,
                parent_id=self._parent,
                seq=self._take_seq(),
                kind=SpanKind.TOOL_CALL,
                name=result.tool_name,
                input=result.args,
                output=result.result,
                started_at=result.started_at,
                duration_ms=result.duration_ms,
                status=SpanStatus.ERROR if result.error else SpanStatus.OK,
                error=result.error,
                tool_call=ToolCallRecord(
                    tool_name=result.tool_name,
                    args=result.args,
                    result=result.result,
                    was_valid_call=result.was_valid_call,
                    error=result.error,
                ),
            )
        )
