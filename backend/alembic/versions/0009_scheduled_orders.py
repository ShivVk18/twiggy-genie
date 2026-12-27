"""scheduled orders

Revision ID: 0009
Revises: 0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

HAS_TIMES = (
    "status <> 'SCHEDULED' OR (deliver_at IS NOT NULL AND release_at IS NOT NULL "
    "AND eta_minutes IS NOT NULL)"
)


def moment(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=True)


def upgrade() -> None:
    op.add_column(
        "dishes",
        sa.Column("is_available", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.add_column("conversations", moment("deliver_at"))

    for name in ("deliver_at", "release_at", "released_at"):
        op.add_column("orders", moment(name))
    op.add_column("orders", sa.Column("eta_minutes", sa.Integer(), nullable=True))
    op.add_column(
        "orders", sa.Column("status_reason", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
    )
    op.create_check_constraint(op.f("ck_orders_scheduled_has_times"), "orders", HAS_TIMES)
    op.create_index(
        op.f("ix_orders_release_at"),
        "orders",
        ["release_at"],
        postgresql_where=sa.text("status = 'SCHEDULED'"),
    )

    op.add_column("confirmations", moment("deliver_at"))
    op.add_column("confirmations", sa.Column("replaces_order_id", sa.Uuid(), nullable=True))
    op.create_index(
        op.f("ix_confirmations_replaces_order_id"), "confirmations", ["replaces_order_id"]
    )
    op.create_foreign_key(
        op.f("fk_confirmations_replaces_order_id"),
        "confirmations",
        "orders",
        ["replaces_order_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_confirmations_replaces_order_id"), "confirmations", type_="foreignkey"
    )
    op.drop_index(op.f("ix_confirmations_replaces_order_id"), table_name="confirmations")
    op.drop_column("confirmations", "replaces_order_id")
    op.drop_column("confirmations", "deliver_at")

    # The old code does not know these two statuses, and would stop at them.
    op.execute(
        "UPDATE orders SET status = 'CANCELLED' WHERE status IN ('SCHEDULED', 'SCHEDULE_FAILED')"
    )
    op.execute("DELETE FROM order_events WHERE status IN ('SCHEDULED', 'SCHEDULE_FAILED')")
    op.drop_index(op.f("ix_orders_release_at"), table_name="orders")
    op.drop_constraint(op.f("ck_orders_scheduled_has_times"), "orders", type_="check")
    for name in ("status_reason", "eta_minutes", "released_at", "release_at", "deliver_at"):
        op.drop_column("orders", name)

    op.drop_column("conversations", "deliver_at")
    op.drop_column("dishes", "is_available")
