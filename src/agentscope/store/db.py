"""Engine/session helpers and schema bootstrap."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event, insert, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import Pool

from agentscope.core.enums import BASELINE_PERTURBATION_ID
from agentscope.store.orm import Base, Perturbation
from agentscope.store.views import DROP_LEADERBOARD_VIEW_SQL, LEADERBOARD_VIEW_SQL

DEFAULT_DB_URL = "sqlite:///./data/agentscope.db"


def get_db_url() -> str:
    return os.environ.get("AGENTSCOPE_DB_URL", DEFAULT_DB_URL)


def make_engine(url: str | None = None, *, poolclass: type[Pool] | None = None) -> Engine:
    """Create an engine. For file-based SQLite, the parent directory is created."""
    url = url or get_db_url()
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in (None, "", ":memory:"):
        Path(parsed.database).parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(url, poolclass=poolclass) if poolclass else create_engine(url)

    if parsed.get_backend_name() == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_sqlite_fks(dbapi_conn, _record):  # type: ignore[no-untyped-def]
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


def seed_reference_rows(session: Session) -> None:
    """Insert rows the application assumes exist (idempotent)."""
    exists = session.scalar(
        select(Perturbation.id).where(Perturbation.id == BASELINE_PERTURBATION_ID)
    )
    if exists is None:
        session.execute(
            insert(Perturbation).values(
                id=BASELINE_PERTURBATION_ID, kind="none", severity=0, params=None
            )
        )


def init_db(engine: Engine) -> None:
    """Create tables, the leaderboard view and reference rows (for tests / quick start).

    Production schema changes go through Alembic migrations instead.
    """
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(text(DROP_LEADERBOARD_VIEW_SQL))
        conn.execute(text(LEADERBOARD_VIEW_SQL))
    with Session(engine) as session, session.begin():
        seed_reference_rows(session)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


@contextmanager
def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """Transactional scope: commit on success, rollback on error."""
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
