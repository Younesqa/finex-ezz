# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import psycopg

src_url = os.environ["FINEX_SOURCE_DB_URL"]
dst_url = os.environ["FINEX_TEST_DB_URL"]

conn_src = psycopg.connect(src_url)
conn_dst = psycopg.connect(dst_url, autocommit=True)

with conn_src.cursor() as cur_src:
    cur_src.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public';")
    tables = [r[0] for r in cur_src.fetchall()]

# Drop all tables in dst
with conn_dst.cursor() as cur_dst:
    cur_dst.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")

print("Schema reset on finex_cashbox_test.")

# Use alembic to upgrade finex_cashbox_test to head
import subprocess
import os

env = os.environ.copy()
env['FINEX_TEST_DB_URL'] = dst_url
env['DATABASE_URL'] = dst_url

res = subprocess.run(['python', '-m', 'alembic', '-c', '../alembic.ini', 'upgrade', 'head'], env=env, capture_output=True, text=True)
print("Alembic upgrade stdout:", res.stdout)
print("Alembic upgrade stderr:", res.stderr)
