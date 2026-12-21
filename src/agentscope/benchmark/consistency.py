"""Consistency: does the same agent give the same answer when asked the same thing again?"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from agentscope.core.enums import BASELINE_PERTURBATION_ID
from agentscope.evaluators import text as T
from agentscope.store import orm

NO_OUTPUT = "<no output>"


def output_key(final_output: str | None) -> str:
    """Normalised form used to decide whether two replies are 'the same answer'."""
    if final_output is None:
        return NO_OUTPUT
    return T.normalize(final_output) or NO_OUTPUT


def agreement(outputs: list[str | None]) -> float:
    """Share of repeats that match the most common answer (1.0 = all identical)."""
    if not outputs:
        raise ValueError("no outputs")
    top = Counter(output_key(o) for o in outputs).most_common(1)[0][1]
    return top / len(outputs)


def compute_consistency(session: Session, benchmark_id: int) -> int:
    """(Re)compute consistency rows for groups with at least two repetitions.

    Returns the number of rows written. A run that consistently fails to answer is consistent,
    which is why quality is reported alongside it and never replaced by it.
    """
    groups: dict[tuple[int, int, str], list[orm.Run]] = defaultdict(list)
    runs = session.scalars(
        select(orm.Run).where(
            orm.Run.benchmark_id == benchmark_id,
            orm.Run.perturbation_id == BASELINE_PERTURBATION_ID,
        )
    )
    for r in runs:
        groups[(r.case_id, r.agent_version_id, r.model_id)].append(r)

    primary: dict[str, float] = {
        e.run_id: e.score
        for e in session.scalars(
            select(orm.Evaluation)
            .join(orm.Run, orm.Run.id == orm.Evaluation.run_id)
            .where(orm.Run.benchmark_id == benchmark_id, orm.Evaluation.metric == "primary")
        )
    }

    session.execute(delete(orm.Consistency).where(orm.Consistency.benchmark_id == benchmark_id))
    written = 0
    for (case_id, version_id, model_id), rs in sorted(groups.items()):
        if len(rs) < 2:
            continue
        scores = [primary.get(r.id, 0.0) for r in rs]
        session.add(
            orm.Consistency(
                benchmark_id=benchmark_id,
                case_id=case_id,
                agent_version_id=version_id,
                model_id=model_id,
                k=len(rs),
                agreement=agreement([r.final_output for r in rs]),
                score_std=statistics.pstdev(scores),
            )
        )
        written += 1
    session.flush()
    return written
