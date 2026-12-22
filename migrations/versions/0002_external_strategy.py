"""Allow the 'external' agent strategy (portfolio agents run through adapters).

Revision ID: 0002
Revises: 0001
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

OLD = "strategy IN ('direct', 'react', 'plan_execute', 'graph')"
NEW = "strategy IN ('direct', 'react', 'plan_execute', 'graph', 'external')"


def upgrade() -> None:
    with op.batch_alter_table("agent") as batch:
        batch.drop_constraint(op.f("ck_agent_strategy_valid"), type_="check")
        batch.create_check_constraint("strategy_valid", NEW)


def downgrade() -> None:
    with op.batch_alter_table("agent") as batch:
        batch.drop_constraint(op.f("ck_agent_strategy_valid"), type_="check")
        batch.create_check_constraint("strategy_valid", OLD)
