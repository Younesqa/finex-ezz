"""Enforce refresh token and auth session ownership consistency.

Revision ID: a94e381cb622
Revises: 6ba8878388b1
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a94e381cb622"
down_revision: Union[str, Sequence[str], None] = "6ba8878388b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    connection = op.get_bind()
    mismatch = connection.execute(
        sa.text(
            """
            SELECT rt.token_id
            FROM auth_refresh_tokens AS rt
            LEFT JOIN auth_sessions AS s ON s.session_id = rt.session_id
            WHERE s.session_id IS NULL OR s.user_id <> rt.user_id
            LIMIT 1
            """
        )
    ).first()

    if mismatch is not None:
        raise RuntimeError(
            "Cannot enforce refresh-token ownership: a token has no matching session owner"
        )

    op.create_unique_constraint(
        "uq_auth_sessions_session_user",
        "auth_sessions",
        ["session_id", "user_id"],
    )
    op.drop_constraint(
        "fk_auth_refresh_tokens_session",
        "auth_refresh_tokens",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_auth_refresh_tokens_session_user",
        "auth_refresh_tokens",
        "auth_sessions",
        ["session_id", "user_id"],
        ["session_id", "user_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_auth_refresh_tokens_session_user",
        "auth_refresh_tokens",
        type_="foreignkey",
    )
    op.create_foreign_key(
        "fk_auth_refresh_tokens_session",
        "auth_refresh_tokens",
        "auth_sessions",
        ["session_id"],
        ["session_id"],
        ondelete="CASCADE",
    )
    op.drop_constraint(
        "uq_auth_sessions_session_user",
        "auth_sessions",
        type_="unique",
    )
