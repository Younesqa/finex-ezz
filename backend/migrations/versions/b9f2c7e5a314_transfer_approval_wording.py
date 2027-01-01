"""The notification of a large transfer names the screen as the app does now

The screen is called "موافقات إصدار الحوالات". Notifications that were sent keep their text.

Revision ID: b9f2c7e5a314
Revises: a6d1e9c4b782
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "b9f2c7e5a314"
down_revision: Union[str, Sequence[str], None] = "a6d1e9c4b782"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

OLD = "افتح طلبات الحوالات للموافقة أو الرفض."
NEW = "افتح موافقات إصدار الحوالات للموافقة أو الرفض."


def _replace(old: str, new: str) -> None:
    """CREATE OR REPLACE keeps the owner and the grants."""
    definition = op.get_bind().exec_driver_sql(
        "SELECT pg_get_functiondef("
        "'finex_private.notification_text(text)'::regprocedure)").scalar_one()
    if definition.count(old) != 1:
        raise RuntimeError("notification_text differs from the reviewed version")
    # No driver parameters here, so that % stays as it is.
    op.get_bind().exec_driver_sql(definition.replace(old, new).replace("%", "%%"))


def upgrade() -> None:
    _replace(OLD, NEW)


def downgrade() -> None:
    _replace(NEW, OLD)
