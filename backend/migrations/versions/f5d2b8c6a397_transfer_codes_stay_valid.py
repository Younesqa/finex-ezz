"""The QR code of a transfer stays valid as long as the transfer exists

A code ended 15 minutes after the transfer was issued, while the number of the transfer,
which finds the same transfer for the same people, never ended. The records now show the code
of every transfer, so finex_api_find_transfer() no longer looks at qr_expires_at. That also
holds for the codes that were issued before. Who may search is unchanged, and a transfer is
still paid only once, after the same checks.

The column stays, because create_outgoing_transfer() demands a date in the future. Nothing
reads it any more. No row is changed. Downgrade restores the function of a4d8e2c6b193.

Revision ID: f5d2b8c6a397
Revises: e3c9a7f5b184
Create Date: 2027-01-02
"""
import importlib.util
from pathlib import Path
from typing import Sequence, Union

from alembic import op


revision: str = "f5d2b8c6a397"
down_revision: Union[str, Sequence[str], None] = "e3c9a7f5b184"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


EXPIRY = """ELSE t.qr_token_hash = p_qr_hash
                            AND t.qr_expires_at > CURRENT_TIMESTAMP END"""


def _set_function(expires: bool) -> None:
    path = next(Path(__file__).parent.glob("a4d8e2c6b193_*.py"))
    spec = importlib.util.spec_from_file_location("finex_a4d8e2c6b193", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    function = module.FIND_TRANSFER.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    if function.count(EXPIRY) != 1:
        raise RuntimeError("a4d8e2c6b193 has another function than expected")
    if not expires:
        function = function.replace(EXPIRY, "ELSE t.qr_token_hash = p_qr_hash END")
    op.execute(function)


def upgrade() -> None:
    _set_function(expires=False)


def downgrade() -> None:
    _set_function(expires=True)
