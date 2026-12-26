"""token ids, login failures, and the diet "eggetarian" instead of "egg"

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The default gives every existing token its own id.
    op.add_column(
        "api_tokens",
        sa.Column("id", sa.Uuid(), server_default=sa.text("gen_random_uuid()"), nullable=False),
    )
    op.create_unique_constraint(op.f("uq_api_tokens_id"), "api_tokens", ["id"])

    op.create_table(
        "login_failures",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("email", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_login_failures")),
    )
    op.create_index(op.f("ix_login_failures_ip_email"), "login_failures", ["ip", "email"])
    op.create_index(op.f("ix_login_failures_created_at"), "login_failures", ["created_at"])

    op.drop_constraint(op.f("ck_users_diet"), "users", type_="check")
    op.execute("UPDATE users SET diet = 'eggetarian' WHERE diet = 'egg'")
    op.create_check_constraint(
        op.f("ck_users_diet"), "users", "diet IN ('jain', 'veg', 'eggetarian', 'nonveg')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_diet"), "users", type_="check")
    op.execute("UPDATE users SET diet = 'egg' WHERE diet = 'eggetarian'")
    op.create_check_constraint(
        op.f("ck_users_diet"), "users", "diet IN ('veg', 'egg', 'nonveg', 'jain')"
    )
    op.drop_table("login_failures")
    op.drop_constraint(op.f("uq_api_tokens_id"), "api_tokens", type_="unique")
    op.drop_column("api_tokens", "id")
