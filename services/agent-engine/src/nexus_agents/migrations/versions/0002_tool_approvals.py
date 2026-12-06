"""MCP tool approvals: waiting tool invocations and the approval wait of executions.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tool_invocations", sa.Column("approval_id", sa.UUID(), nullable=True))
    op.create_index(
        "ix_tool_invocations_waiting",
        "tool_invocations",
        ["execution_id"],
        unique=False,
        postgresql_where=sa.text("status = 'waiting_approval'"),
    )
    op.add_column(
        "executions", sa.Column("approval_wait_started_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("executions", "approval_wait_started_at")
    op.drop_index(
        "ix_tool_invocations_waiting",
        table_name="tool_invocations",
        postgresql_where=sa.text("status = 'waiting_approval'"),
    )
    op.drop_column("tool_invocations", "approval_id")
