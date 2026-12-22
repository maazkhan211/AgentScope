"""The Alembic migration must produce exactly the schema the ORM describes."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import NullPool

from agentscope.store.orm import Base

ROOT = Path(__file__).resolve().parents[1]


def _config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={url}"]})()  # type: ignore[assignment]
    return cfg


def test_upgrade_creates_schema_matching_orm(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    command.upgrade(_config(url), "head")

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
            assert diff == [], f"ORM and migration have diverged: {diff}"

            tables = set(inspect(conn).get_table_names())
            assert {"task", "run", "span", "evaluation", "perturbation"} <= tables
            assert conn.execute(text("SELECT id FROM perturbation")).scalars().all() == ["none"]
            assert conn.execute(text("SELECT COUNT(*) FROM leaderboard")).scalar_one() == 0
    finally:
        engine.dispose()


def test_downgrade_removes_everything(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'd.db').as_posix()}"
    cfg = _config(url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")

    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            remaining = set(inspect(conn).get_table_names()) - {"alembic_version"}
            assert remaining == set()
    finally:
        engine.dispose()


def test_upgrade_accepts_the_external_strategy(tmp_path: Path) -> None:
    url = f"sqlite:///{(tmp_path / 'e.db').as_posix()}"
    command.upgrade(_config(url), "head")
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO agent (id, name, strategy) VALUES ('x', 'x', 'external')")
            )
            try:
                conn.execute(
                    text("INSERT INTO agent (id, name, strategy) VALUES ('y', 'y', 'bogus')")
                )
            except Exception as exc:
                assert "CHECK" in str(exc).upper()
            else:  # pragma: no cover
                raise AssertionError("the strategy constraint must still reject unknown values")
    finally:
        engine.dispose()
