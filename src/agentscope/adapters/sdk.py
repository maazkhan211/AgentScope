"""Write your agent as a worker AgentScope can test (stdlib only, so you can also copy this file).

Your program starts, does its slow set-up, and then answers one request per line::

    from agentscope.adapters.sdk import serve

    def handle(request, steps):
        # request = {"task": "extract-invoice", "case_input": {"prompt": "..."}, "model": "..."}
        answer = my_agent(request["case_input"]["prompt"])
        return {"answer": answer}

    if __name__ == "__main__":
        serve(handle)

``steps`` is optional: wrap model calls and retrievals in ``steps.timed(kind, name, fn)`` to have
them shown in the run's trace. Anything your code prints goes to stderr, so it cannot corrupt the
protocol. If ``handle`` raises, the run counts as a failure of your agent, not of the harness.

Keep this file identical to ``adapters/_protocol.py`` apart from this docstring (a test checks).
"""

from __future__ import annotations

import json
import sys
import time
import traceback
from collections.abc import Callable
from typing import Any

RESULT_MARKER = "@@AGENTSCOPE_RESULT@@"
READY_MARKER = "@@AGENTSCOPE_READY@@"


class Steps:
    """Collects the steps an adapter observed (it reports them; AgentScope cannot see inside)."""

    def __init__(self) -> None:
        self.items: list[dict[str, Any]] = []

    def timed(self, kind: str, name: str, fn: Callable[[], Any], **info: Any) -> Any:
        t0 = time.perf_counter()
        error = None
        try:
            return fn()
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            self.items.append(
                {
                    "kind": kind,
                    "name": name,
                    "duration_ms": int((time.perf_counter() - t0) * 1000),
                    "error": error,
                    **info,
                }  # fmt: skip
            )


def serve(
    handler: Callable[[dict[str, Any], Steps], dict[str, Any]],
    *,
    preload: Callable[[], None] | None = None,
) -> None:
    out = sys.stdout
    sys.stdout = sys.stderr  # stray prints from the wrapped app must not reach the protocol
    if preload:
        preload()
    out.write(READY_MARKER + "\n")
    out.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        steps = Steps()
        try:
            result = handler(json.loads(line), steps)
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            result = {"answer": "", "failed": f"{type(exc).__name__}: {exc}"[:300]}
        result["steps"] = steps.items
        out.write(RESULT_MARKER + json.dumps(result, ensure_ascii=False) + "\n")
        out.flush()
