"""The API stores the currency predictions of a day

ai_predictions was there from the beginning, but the API could only read it. It may now add
predictions, and neither change nor delete them. The unique index keeps one prediction for
each pair, period and day, also when two servers ask the model at the same time.

Revision ID: d1b7e4a9f362
Revises: c8e5a2f7d941
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d1b7e4a9f362"
down_revision: Union[str, Sequence[str], None] = "c8e5a2f7d941"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("""
        CREATE UNIQUE INDEX uq_ai_predictions_pair_days_target ON public.ai_predictions
            (base_currency_id, quote_currency_id, prediction_days, target_date)
    """)
    op.execute("GRANT INSERT ON public.ai_predictions TO finex_app")


def downgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '15s'")
    op.execute("REVOKE INSERT ON public.ai_predictions FROM finex_app")
    op.execute("DROP INDEX public.uq_ai_predictions_pair_days_target")
