"""Idempotent helpers that make sure catalog rows exist."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentscope.providers.registry import is_local, split_model_id
from agentscope.store import orm

ADHOC_TASK_ID = "adhoc-playground"


def content_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ensure_model(
    session: Session,
    model_id: str,
    *,
    price_in_per_mtok: float = 0.0,
    price_out_per_mtok: float = 0.0,
) -> orm.Model:
    """Return the model row, creating it (price 0 unless given) if missing."""
    row = session.get(orm.Model, model_id)
    if row is not None:
        return row
    provider, name = split_model_id(model_id)
    row = orm.Model(
        id=model_id,
        provider=provider,
        display_name=name,
        is_local=is_local(model_id),
        price_in_per_mtok=price_in_per_mtok,
        price_out_per_mtok=price_out_per_mtok,
    )
    session.add(row)
    session.flush()
    return row


def ensure_agent_version(
    session: Session,
    *,
    agent_id: str,
    version: str,
    strategy: str,
    system_prompt: str,
    config: dict[str, Any] | None = None,
) -> orm.AgentVersion:
    """Return the agent version, creating agent and version if missing.

    A version is immutable: asking for an existing (agent, version) with a different prompt
    is an error, so results can never be attributed to a prompt that did not produce them.
    """
    config = config or {}
    prompt_hash = content_hash({"prompt": system_prompt, "config": config})

    if session.get(orm.Agent, agent_id) is None:
        session.add(orm.Agent(id=agent_id, name=agent_id, strategy=strategy))
        session.flush()

    existing = session.scalar(
        select(orm.AgentVersion).where(
            orm.AgentVersion.agent_id == agent_id, orm.AgentVersion.version == version
        )
    )
    if existing is not None:
        if existing.prompt_hash != prompt_hash:
            raise ValueError(
                f"agent {agent_id}@{version} already exists with a different prompt/config; "
                "create a new version instead of editing one"
            )
        return existing

    row = orm.AgentVersion(
        agent_id=agent_id,
        version=version,
        system_prompt=system_prompt,
        config=config,
        prompt_hash=prompt_hash,
    )
    session.add(row)
    session.flush()
    return row


def ensure_adhoc_case(session: Session, case_input: dict[str, Any]) -> orm.TaskCase:
    """Register a playground prompt as a case. Playground runs are kept out of the leaderboard
    by saving them with ``is_public=False``."""
    if session.get(orm.Task, ADHOC_TASK_ID) is None:
        session.add(
            orm.Task(
                id=ADHOC_TASK_ID,
                title="Ad-hoc playground prompt",
                type="qa_kb",
                description="Free-form prompts run from the CLI or playground. Not benchmarked.",
                metrics={},
            )
        )
        session.flush()

    digest = content_hash({"task": ADHOC_TASK_ID, "input": case_input})
    existing = session.scalar(select(orm.TaskCase).where(orm.TaskCase.content_hash == digest))
    if existing is not None:
        return existing
    row = orm.TaskCase(task_id=ADHOC_TASK_ID, input=case_input, content_hash=digest, split="dev")
    session.add(row)
    session.flush()
    return row
