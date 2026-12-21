from __future__ import annotations

from typing import Any

from agentscope.agents.base import Agent
from agentscope.agents.direct import DirectAgent
from agentscope.core.enums import Strategy


def build_agent(strategy: str, system_prompt: str, config: dict[str, Any] | None = None) -> Agent:
    """Construct an agent for a strategy. ReAct / plan-execute / graph arrive in milestone M2."""
    if strategy == Strategy.DIRECT.value:
        return DirectAgent(system_prompt, config)
    raise NotImplementedError(f"strategy {strategy!r} is not implemented yet (planned: M2)")
