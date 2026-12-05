"""Add a per-model default reasoning effort.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("models", sa.Column("default_reasoning_effort", sa.String(length=8), nullable=True))
    op.create_check_constraint(
        op.f("ck_models_reasoning_effort"),
        "models",
        "default_reasoning_effort IN ('none', 'low', 'medium', 'high')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_models_reasoning_effort"), "models", type_="check")
    op.drop_column("models", "default_reasoning_effort")
