"""Agent interface and the context an agent runs in."""

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from agentscope.core.enums import FailureCategory
from agentscope.core.limits import BudgetExceeded, RunLimits
from agentscope.providers.base import (
    ChatMessage,
    LLMProvider,
    LLMResponse,
    ProviderError,
    chat_with_retries,
)
from agentscope.tools.base import ToolRegistry, ToolResult
from agentscope.tracing import TraceBuilder


class AgentFailure(Exception):
    """The agent could not finish in a classifiable way (bad format, looping, ...).

    The runner records this as a ``failed`` run with the given category.
    """

    def __init__(self, category: FailureCategory, detail: str) -> None:
        super().__init__(detail)
        self.category = category
        self.detail = detail


@dataclass
class AgentContext:
    """Everything an agent may touch. Agents never talk to providers or the DB directly."""

    provider: LLMProvider
    model_name: str  # provider-local name, e.g. 'qwen2.5:3b'
    trace: TraceBuilder
    case_input: dict[str, Any]
    limits: RunLimits
    tools: ToolRegistry = field(default_factory=ToolRegistry)

    def question(self, *, inline_documents: bool = False) -> str:
        """The task text the agent should answer.

        With ``inline_documents`` the case's documents are pasted into the prompt (the
        long-context baseline). Without it, documents are reachable only through tools.
        """
        prompt = self.case_input.get("prompt")
        if not isinstance(prompt, str):
            prompt = json.dumps(self.case_input, sort_keys=True, ensure_ascii=False)
        docs = self.case_input.get("documents")
        if inline_documents and isinstance(docs, list) and docs:
            rendered = "\n".join(
                f"[{d.get('id', i + 1)}] {d.get('text', '')}"
                if isinstance(d, dict)
                else f"[{i + 1}] {d}"
                for i, d in enumerate(docs)
            )
            return f"Documents:\n{rendered}\n\n{prompt}"
        return prompt

    async def call_tool(self, name: str, args: object) -> ToolResult:
        """Run one tool and record it in the trace. Tool problems come back as error results."""
        # Models sometimes emit an empty or non-string tool name; that is the agent's mistake
        # (reported as an unknown-tool error), never a reason for the harness to crash.
        name = name.strip() if isinstance(name, str) else ""
        result = await self.tools.call(name or "(empty)", args)
        self.trace.record_tool_call(result)
        return result

    async def llm(
        self,
        messages: Sequence[ChatMessage],
        *,
        name: str = "llm_call",
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """One traced, budget-checked model call."""
        max_cost = self.limits.max_cost_usd
        # Free-only default: refuse a paid model before spending anything.
        if max_cost is not None and self.trace.is_paid and self.trace.cost_usd >= max_cost:
            raise BudgetExceeded(f"cost budget ${max_cost:.4f} reached; refusing a paid call")

        if max_tokens is None:
            max_tokens = self.limits.max_output_tokens
        prompt = [{"role": m.role, "content": m.content} for m in messages]
        started_at = datetime.now(UTC)
        t0 = time.perf_counter()
        try:
            resp = await chat_with_retries(
                self.provider,
                self.model_name,
                messages,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout_s=self.limits.timeout_s,
            )
        except ProviderError as exc:
            self.trace.record_llm_call(
                name=name,
                input=prompt,
                output=None,
                input_tokens=0,
                output_tokens=0,
                started_at=started_at,
                duration_ms=int((time.perf_counter() - t0) * 1000),
                error=str(exc),
            )
            raise

        self.trace.record_llm_call(
            name=name,
            input=prompt,
            output={"text": resp.text},
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            started_at=started_at,
            duration_ms=int((time.perf_counter() - t0) * 1000),
        )
        if max_cost is not None and self.trace.cost_usd > max_cost:
            raise BudgetExceeded(f"cost ${self.trace.cost_usd:.4f} exceeded budget ${max_cost:.4f}")
        return resp


class Agent(Protocol):
    async def run(self, ctx: AgentContext) -> str:
        """Solve the task described by ``ctx.case_input`` and return the final answer text."""
        ...
