"""Register task specs and their generated cases in the database (idempotent)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from agentscope.core.enums import Split
from agentscope.store import orm
from agentscope.store.catalog import content_hash
from agentscope.tasks.generators import generate_cases
from agentscope.tasks.spec import TaskSpec


@dataclass(frozen=True)
class LoadResult:
    task_id: str
    created: int
    existing: int


def register_task(session: Session, spec: TaskSpec) -> LoadResult:
    """Create or update the task row and insert any cases not already present.

    Cases are keyed by a hash of (task, input, expected), so re-running changes nothing, and
    changing a generator is visible as new cases rather than silently rewriting old ones.
    """
    row = session.get(orm.Task, spec.id)
    fields = {
        "title": spec.title,
        "type": spec.type.value,
        "description": spec.description,
        "difficulty": spec.difficulty.value if spec.difficulty else None,
        "dataset_name": spec.dataset.name,
        "dataset_license": spec.dataset.license,
        "metrics": spec.eval_config(),
    }
    if row is None:
        session.add(orm.Task(id=spec.id, **fields))
    else:
        for key, value in fields.items():
            setattr(row, key, value)
    session.flush()

    created = existing = 0
    for split in (Split.DEV, Split.TEST):
        for case in generate_cases(spec, split):
            digest = content_hash({"task": spec.id, "input": case.input, "expected": case.expected})
            found = session.scalar(
                select(orm.TaskCase.id).where(orm.TaskCase.content_hash == digest)
            )
            if found is not None:
                existing += 1
                continue
            session.add(
                orm.TaskCase(
                    task_id=spec.id,
                    input=case.input,
                    expected=case.expected,
                    split=split.value,
                    content_hash=digest,
                )
            )
            created += 1
    session.flush()
    return LoadResult(spec.id, created, existing)
