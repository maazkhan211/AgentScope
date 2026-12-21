"""Guard: an agent's built-in prompt text is part of its identity.

The ReAct and graph strategies carry prompt text in code. Editing it changes behaviour, so it
must also change the agent's protocol version; otherwise results from before and after the edit
would be filed under the same agent-version label and the leaderboard would quietly lie.

If this test fails: if you changed behaviour, bump the version in
``agentscope.agents.registry.PROTOCOL_VERSIONS`` and update the hash below. If it was a pure
refactor (no prompt or logic change), just update the hash.
"""

from __future__ import annotations

import hashlib
import inspect
import re

import pytest

from agentscope.agents import PROTOCOL_VERSIONS, build_agent, direct, graph, react, versioned_config

SOURCE_HASHES = {
    "direct": ("direct/1", direct, "b3cba70732fd97e7"),
    "react": ("react/1", react, "ad97fad59e2c916b"),
    "graph": ("graph/1", graph, "f3bdbd52be02f869"),
}


def source_hash(module: object) -> str:
    text = re.sub(r"\s+", " ", inspect.getsource(module))  # type: ignore[arg-type]
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@pytest.mark.parametrize("strategy", sorted(SOURCE_HASHES))
def test_strategy_source_matches_its_recorded_protocol_version(strategy: str) -> None:
    version, module, expected = SOURCE_HASHES[strategy]
    assert PROTOCOL_VERSIONS[strategy] == version, "version bumped: update this table too"
    assert source_hash(module) == expected, (
        f"{strategy} strategy source changed (hash {source_hash(module)}). "
        "Bump PROTOCOL_VERSIONS if behaviour changed, then update the hash in this test."
    )


def test_protocol_version_is_part_of_the_stored_config_and_changes_identity() -> None:
    a = versioned_config("react", {"tools": ["calculator"]})
    assert a["protocol"] == "react/1" and a["tools"] == ["calculator"]
    assert versioned_config("react")["protocol"] != versioned_config("graph")["protocol"]
    # The protocol key never leaks into agent behaviour:
    assert build_agent("react", "sys", a) is not None
