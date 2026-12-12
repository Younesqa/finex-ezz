
"""Add auth sessions and link existing refresh tokens.

Revision ID: 6ba8878388b1
Revises: f3ef77c12f2e
"""

from datetime import timedelta

import sqlalchemy as sa
from alembic import op


revision = "6ba8878388b1"
down_revision = "f3ef77c12f2e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Create auth_sessions.
    op.create_table(
        "auth_sessions",
        sa.Column(
            "session_id",
            sa.BigInteger(),
            sa.Identity(always=True),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.user_id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "last_activity_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.Column(
            "revoked_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.CheckConstraint(
            "expires_at > created_at",
            name="chk_auth_session_expiry",
        ),
    )

    op.create_index(
        "idx_auth_sessions_user",
        "auth_sessions",
        ["user_id"],
    )

    # 2. Add nullable session_id temporarily.
    op.add_column(
        "auth_refresh_tokens",
        sa.Column("session_id", sa.BigInteger(), nullable=True),
    )

    # 3. Read existing tokens and preserve their rotation chains.
    connection = op.get_bind()

    tokens = connection.execute(
        sa.text("""
            SELECT
                token_id,
                user_id,
                created_at,
                expires_at,
                revoked_at,
                replaced_by_token_id
            FROM auth_refresh_tokens
            ORDER BY token_id
        """)
    ).mappings().all()

    if tokens:
        token_by_id = {row["token_id"]: row for row in tokens}

        # Identify the root of each token chain.
        child_ids = {
            row["replaced_by_token_id"]
            for row in tokens
            if row["replaced_by_token_id"] is not None
        }

        roots = [
            row for row in tokens
            if row["token_id"] not in child_ids
        ]

        assigned_tokens = set()

        for root in roots:
            chain = []
            current = root

            # Follow the rotation chain.
            while current is not None:
                token_id = current["token_id"]

                if token_id in assigned_tokens:
                    raise RuntimeError(
                        "Invalid refresh token rotation chain"
                    )

                assigned_tokens.add(token_id)
                chain.append(current)

                next_id = current["replaced_by_token_id"]
                current = token_by_id.get(next_id)

                if next_id is not None and current is None:
                    raise RuntimeError(
                        "Refresh token chain contains a missing token"
                    )

            # Every token in a chain must belong to the same user.
            if any(
                item["user_id"] != root["user_id"]
                for item in chain
            ):
                raise RuntimeError(
                    "Refresh token chain contains different users"
                )

            created_at = min(
                item["created_at"] for item in chain
            )

            last_activity_at = max(
                item["created_at"] for item in chain
            )

            expires_at = max(
                item["expires_at"] for item in chain
            )

            # A legacy session is revoked only if every token
            # in its rotation chain has been revoked.
            all_revoked = all(
                item["revoked_at"] is not None
                for item in chain
            )

            revoked_at = (
                max(item["revoked_at"] for item in chain)
                if all_revoked
                else None
            )

            result = connection.execute(
                sa.text("""
                    INSERT INTO auth_sessions (
                        user_id,
                        created_at,
                        last_activity_at,
                        expires_at,
                        revoked_at
                    )
                    VALUES (
                        :user_id,
                        :created_at,
                        :last_activity_at,
                        :expires_at,
                        :revoked_at
                    )
                    RETURNING session_id
                """),
                {
                    "user_id": root["user_id"],
                    "created_at": created_at,
                    "last_activity_at": last_activity_at,
                    "expires_at": expires_at,
                    "revoked_at": revoked_at,
                },
            )

            session_id = result.scalar_one()

            # Link every token in this chain to the new session.
            for item in chain:
                connection.execute(
                    sa.text("""
                        UPDATE auth_refresh_tokens
                        SET session_id = :session_id
                        WHERE token_id = :token_id
                    """),
                    {
                        "session_id": session_id,
                        "token_id": item["token_id"],
                    },
                )

        if len(assigned_tokens) != len(tokens):
            raise RuntimeError(
                "Some refresh tokens could not be assigned to sessions"
            )

    # 4. Make session_id mandatory.
    op.alter_column(
        "auth_refresh_tokens",
        "session_id",
        existing_type=sa.BigInteger(),
        nullable=False,
    )

    # 5. Add foreign key and index.
    op.create_foreign_key(
        "fk_auth_refresh_tokens_session",
        "auth_refresh_tokens",
        "auth_sessions",
        ["session_id"],
        ["session_id"],
        ondelete="CASCADE",
    )

    op.create_index(
        "idx_auth_refresh_tokens_session",
        "auth_refresh_tokens",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "idx_auth_refresh_tokens_session",
        table_name="auth_refresh_tokens",
    )

    op.drop_constraint(
        "fk_auth_refresh_tokens_session",
        "auth_refresh_tokens",
        type_="foreignkey",
    )

    op.drop_column(
        "auth_refresh_tokens",
        "session_id",
    )

    op.drop_index(
        "idx_auth_sessions_user",
        table_name="auth_sessions",
    )

    op.drop_table("auth_sessions")
