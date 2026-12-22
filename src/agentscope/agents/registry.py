from __future__ import annotations

from typing import Any

from agentscope.agents.base import Agent
from agentscope.agents.direct import DirectAgent
from agentscope.agents.graph import GraphAgent
from agentscope.agents.react import ReActAgent
from agentscope.core.enums import Strategy

IMPLEMENTED = (Strategy.DIRECT, Strategy.REACT, Strategy.GRAPH, Strategy.EXTERNAL)

# Each strategy's built-in prompt text (the ReAct/plan protocol) lives in code, not in the stored
# system prompt. Bump the version whenever that text changes, so old and new behaviour never
# share an agent-version label. tests/test_protocol_guard.py enforces this.
PROTOCOL_VERSIONS = {
    Strategy.DIRECT.value: "direct/1",
    Strategy.REACT.value: "react/1",
    Strategy.GRAPH.value: "graph/1",
    Strategy.EXTERNAL.value: "external/1",
}


def versioned_config(strategy: str, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """The config to store with an agent version: user settings plus the protocol version."""
    return {**(config or {}), "protocol": PROTOCOL_VERSIONS.get(strategy, f"{strategy}/0")}


def build_agent(strategy: str, system_prompt: str, config: dict[str, Any] | None = None) -> Agent:
    """Construct an agent for a strategy. ``plan_execute`` is reserved for a later milestone."""
    if strategy == Strategy.DIRECT.value:
        return DirectAgent(system_prompt, config)
    if strategy == Strategy.REACT.value:
        return ReActAgent(system_prompt, config)
    if strategy == Strategy.GRAPH.value:
        return GraphAgent(system_prompt, config)
    if strategy == Strategy.EXTERNAL.value:
        from agentscope.adapters.external import ExternalAgent  # avoids an import cycle

        return ExternalAgent(system_prompt, config)
    raise NotImplementedError(f"strategy {strategy!r} is not implemented yet")
