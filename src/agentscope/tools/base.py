"""Tool interface and registry.

Tools are the only way an agent touches the outside world. They are read-only by design:
no writes, no code execution, no arbitrary network access.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import jsonschema

from agentscope.tools.cassette import CassetteMiss, CassetteStore
from agentscope.tools.errors import ToolError

MAX_RESULT_CHARS = 4000  # keeps tool output from flooding a small model's context


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON Schema for the arguments object
    run: Callable[[dict[str, Any]], Awaitable[Any]]
    deterministic: bool = True  # False for network tools: these are cassette-recorded
    timeout_s: float = 15.0


@dataclass(frozen=True)
class ToolResult:
    tool_name: str
    args: dict[str, Any]
    result: Any | None
    error: str | None
    was_valid_call: bool
    started_at: datetime
    duration_ms: int

    @property
    def ok(self) -> bool:
        return self.error is None

    def as_observation(self) -> str:
        """Text the agent sees. Untrusted: callers must delimit it as data."""
        if self.error is not None:
            return f"ERROR: {self.error}"
        text = (
            self.result
            if isinstance(self.result, str)
            else json.dumps(self.result, ensure_ascii=False, default=str)
        )
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + f"... [truncated, {len(text)} chars total]"
        return text


class ToolRegistry:
    def __init__(
        self, tools: Iterable[Tool] = (), *, cassette: CassetteStore | None = None
    ) -> None:
        self._tools: dict[str, Tool] = {}
        for t in tools:
            if t.name in self._tools:
                raise ValueError(f"duplicate tool name {t.name!r}")
            self._tools[t.name] = t
        self._cassette = cassette

    @property
    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> str:
        """Prompt-ready tool catalogue."""
        if not self._tools:
            return "(no tools available)"
        return "\n".join(
            f"- {t.name}: {t.description} Arguments (JSON schema): "
            f"{json.dumps(t.parameters, separators=(',', ':'))}"
            for t in (self._tools[n] for n in self.names)
        )

    async def call(self, name: str, args: Any) -> ToolResult:
        """Validate and run a tool. Tool problems return an error result; they never raise."""
        started_at = datetime.now(UTC)
        t0 = time.perf_counter()

        def done(
            result: Any | None, error: str | None, valid: bool, shown: dict[str, Any]
        ) -> ToolResult:
            return ToolResult(
                tool_name=name,
                args=shown,
                result=result,
                error=error,
                was_valid_call=valid,
                started_at=started_at,
                duration_ms=int((time.perf_counter() - t0) * 1000),
            )

        shown: dict[str, Any] = args if isinstance(args, dict) else {"_raw": repr(args)[:200]}

        tool = self._tools.get(name)
        if tool is None:
            return done(
                None, f"unknown tool {name!r}. Available: {', '.join(self.names)}", False, shown
            )
        if not isinstance(args, dict):
            return done(None, "arguments must be a JSON object", False, shown)
        try:
            jsonschema.validate(args, tool.parameters)
        except jsonschema.ValidationError as exc:
            return done(None, f"invalid arguments: {exc.message}", False, shown)

        try:
            if self._cassette is not None and not tool.deterministic:
                result = await self._cassette.run(
                    name, args, lambda: asyncio.wait_for(tool.run(args), tool.timeout_s)
                )
            else:
                result = await asyncio.wait_for(tool.run(args), tool.timeout_s)
        except CassetteMiss as exc:
            return done(None, str(exc), True, shown)
        except ToolError as exc:
            return done(None, str(exc), True, shown)
        except TimeoutError:
            return done(None, f"tool timed out after {tool.timeout_s:g}s", True, shown)
        except Exception as exc:  # a buggy tool must not crash the run
            return done(None, f"tool crashed: {type(exc).__name__}", True, shown)
        return done(result, None, True, shown)
