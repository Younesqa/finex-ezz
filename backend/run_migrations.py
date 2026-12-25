# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
from alembic.config import Config
from alembic import command
import os

dst_url = os.environ["FINEX_TEST_DB_URL"]
os.environ['FINEX_TEST_DB_URL'] = dst_url
os.environ['DATABASE_URL'] = dst_url

alembic_cfg = Config("../alembic.ini")
alembic_cfg.set_main_option("sqlalchemy.url", dst_url)

try:
    command.upgrade(alembic_cfg, "f3ef77c12f2e")
    command.upgrade(alembic_cfg, "c3f8a91d2e40")
    command.upgrade(alembic_cfg, "add_idempotency_records_table")
    print("Alembic upgrade successful!")
except Exception as e:
    print("Alembic error:", e)
