from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


def lock_users(db: Session, *user_ids: int) -> dict[int, User]:
    """The users as they are now, locked in the order of their ids until the commit.

    FOR NO KEY UPDATE: foreign keys to these users, e.g. of audit events, do not wait.
    """
    return {
        user.user_id: user
        for user in db.scalars(
            select(User)
            .where(User.user_id.in_(user_ids))
            .order_by(User.user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    }


def is_active_manager(user: User | None) -> bool:
    return (
        user is not None
        and user.role == "manager"
        and user.is_active
        and not user.must_change_password
    )


def get_user_by_username(
    db: Session,
    username: str,
    *,
    for_update: bool = False,
) -> User | None:
    statement = select(User).where(User.username == username)
    if for_update:
        statement = statement.with_for_update()

    return db.execute(statement).scalar_one_or_none()
