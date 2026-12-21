from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from agentscope.store import init_db, make_engine, make_session_factory, orm

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "test.db"


@pytest.fixture
def session(db_path: Path) -> Iterator[Session]:
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    factory = make_session_factory(engine)
    with factory() as s:
        yield s
    engine.dispose()


@pytest.fixture
def catalog(session: Session) -> dict[str, int | str]:
    """Minimal catalog rows that runs reference: task, case, model, agent, agent_version."""
    session.add(
        orm.Task(
            id="extract-invoice",
            title="Extract invoice fields",
            type="extract",
            metrics={"primary": "field_f1"},
        )
    )
    session.add(
        orm.Model(id="ollama/test:1b", provider="ollama", display_name="Test 1B", is_local=True)
    )
    session.add(orm.Agent(id="react-basic", name="ReAct basic", strategy="react"))
    session.flush()
    case = orm.TaskCase(
        task_id="extract-invoice",
        input={"text": "Invoice #1 total 5"},
        expected={"total": 5},
        content_hash="hash-1",
    )
    version = orm.AgentVersion(
        agent_id="react-basic",
        version="v1",
        system_prompt="You are helpful.",
        config={"temperature": 0.0},
        prompt_hash="ph-1",
    )
    session.add_all([case, version])
    session.commit()
    return {"case_id": case.id, "agent_version_id": version.id, "model_id": "ollama/test:1b"}
