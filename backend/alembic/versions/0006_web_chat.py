"""guests, and the trace of the web chat

Revision ID: 0006
Revises: 0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "guest_starts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_guest_starts")),
    )
    op.create_index(op.f("ix_guest_starts_ip"), "guest_starts", ["ip"], unique=False)
    op.add_column("messages", sa.Column("tool_ok", sa.Boolean(), nullable=True))
    op.add_column(
        "messages", sa.Column("tool_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
    )
    op.add_column(
        "messages",
        sa.Column(
            "tool_input", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column(
        "messages",
        sa.Column(
            "tool_output", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
    )
    op.add_column("messages", sa.Column("tool_ms", sa.Integer(), nullable=True))
    op.add_column(
        "users",
        sa.Column("is_guest", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("users", "is_guest")
    op.drop_column("messages", "tool_ms")
    op.drop_column("messages", "tool_output")
    op.drop_column("messages", "tool_input")
    op.drop_column("messages", "tool_code")
    op.drop_column("messages", "tool_ok")
    op.drop_index(op.f("ix_guest_starts_ip"), table_name="guest_starts")
    op.drop_table("guest_starts")
