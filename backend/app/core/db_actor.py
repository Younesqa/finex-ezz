"""Proves to PostgreSQL which signed-in user a transaction acts for.

The database refuses reviews of attendance, changes of accounts and wages, sessions and
refresh tokens, money operations, and audit events that name a user, unless the transaction
carries this proof (migrations f2b8d4c6e913 to a4d8e2c6b193). It shows customers and
beneficiaries only with it. So nobody signs in without the key.

The proof is an HMAC of the transaction and the user. Its key comes from SECRET_KEY, and
the database account of the API cannot read the database's copy, so SQL alone cannot act
for anyone.
"""

import hmac

from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from app.core.config import settings


# Not a user: the API itself, while it records events of people who are not signed in.
API_ITSELF = 0


class ActorProofRefused(Exception):
    """The database has no key, or one that belongs to another SECRET_KEY."""


def _key() -> bytes:
    # A key of its own: a proof can never pass as another use of SECRET_KEY.
    return hmac.digest(
        settings.SECRET_KEY.encode("utf-8"), b"finex-db-actor:v1", "sha256"
    )


def act_as(db: Session, user_id: int) -> None:
    """Name the authenticated user of the current transaction.

    [user_id] must come from the verified access token, never from the request, or be
    [API_ITSELF]. The proof
    ends with the transaction, so call this again after a commit.
    """
    if db.get_bind().dialect.name != "postgresql":
        return
    transaction = db.scalar(text("SELECT pg_current_xact_id()::text"))
    message = f"finex-actor:v1:{transaction}:{user_id}"
    proof = hmac.digest(_key(), message.encode("ascii"), "sha256").hex()
    verified = db.scalar(
        text(
            """SELECT CASE WHEN set_config('finex.actor', :proof, true) IS NOT NULL
                           THEN public.finex_verified_actor() END"""
        ),
        {"proof": f"{user_id}:{proof}"},
    )
    if verified != user_id:
        raise ActorProofRefused


def install_actor_key(connection: Connection) -> None:
    """Store the key as the owner of the database. HMAC needs it only in these two forms."""
    key = _key().ljust(64, b"\0")
    connection.execute(
        text(
            """INSERT INTO finex_private.actor_key (inner_pad, outer_pad)
               VALUES (:inner, :outer)
               ON CONFLICT (only_row) DO UPDATE
               SET inner_pad = excluded.inner_pad, outer_pad = excluded.outer_pad,
                   installed_at = now()"""
        ),
        {
            "inner": bytes(byte ^ 0x36 for byte in key),
            "outer": bytes(byte ^ 0x5C for byte in key),
        },
    )
