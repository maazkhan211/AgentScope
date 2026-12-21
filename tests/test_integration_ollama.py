"""End-to-end against a real local Ollama server. Auto-skipped when none is reachable."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import httpx
import pytest

from agentscope.core import RunStatus
from agentscope.core.limits import RunLimits
from agentscope.runner import RunJob, Runner
from agentscope.store import init_db, load_run, make_engine, make_session_factory
from agentscope.store.catalog import ensure_adhoc_case, ensure_agent_version, ensure_model

OLLAMA_URL = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
PREFERRED = ["qwen2.5:3b", "llama3.2:3b"]


def _available_model() -> str | None:
    try:
        tags = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2).json()
    except Exception:
        return None
    names = {m["name"] for m in tags.get("models", [])}
    return next((m for m in PREFERRED if m in names), None)


MODEL = _available_model()
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(MODEL is None, reason="no suitable Ollama model reachable"),
]


def test_real_model_produces_a_stored_trace(tmp_path: Path) -> None:
    engine = make_engine(f"sqlite:///{(tmp_path / 'live.db').as_posix()}")
    init_db(engine)
    factory = make_session_factory(engine)
    with factory() as s, s.begin():
        model = ensure_model(s, f"ollama/{MODEL}")
        version = ensure_agent_version(
            s,
            agent_id="direct",
            version="v1",
            strategy="direct",
            system_prompt="Answer with just the number.",
        )
        case = ensure_adhoc_case(s, {"prompt": "What is 6 times 7?"})
        job = RunJob(
            case_id=case.id, agent_version_id=version.id, model_id=model.id, is_public=False
        )

    record = asyncio.run(
        Runner(factory, limits=RunLimits(timeout_s=120, max_output_tokens=32)).run_one(job)
    )

    assert record is not None
    assert record.status is RunStatus.SUCCESS
    assert record.input_tokens > 0 and record.output_tokens > 0
    assert record.cost_usd == 0.0
    assert "42" in (record.final_output or "")
    with factory() as s:
        assert load_run(s, record.id) is not None
    engine.dispose()
