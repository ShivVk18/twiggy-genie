"""text confirmation ids, and the time of an order's next step

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("confirmations", "id", type_=sa.String(), postgresql_using="id::varchar")
    op.add_column("orders", sa.Column("next_step_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        op.f("ix_orders_next_step_at"),
        "orders",
        ["next_step_at"],
        postgresql_where=sa.text("next_step_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_orders_next_step_at"), "orders")
    op.drop_column("orders", "next_step_at")
    # "cnf_..." is not a UUID. Confirmations live for 10 minutes, so dropping them is harmless.
    op.execute("DELETE FROM confirmations")
    op.alter_column("confirmations", "id", type_=sa.Uuid(), postgresql_using="id::uuid")
