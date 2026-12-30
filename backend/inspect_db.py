# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import os
import psycopg

conn_src = psycopg.connect(os.environ["FINEX_SOURCE_DB_URL"])
conn_dst = psycopg.connect(os.environ["FINEX_TEST_DB_URL"], autocommit=True)

with conn_src.cursor() as cur_src:
    cur_src.execute("""
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE';
    """)
    tables = [r[0] for r in cur_src.fetchall()]
print('Tables count:', len(tables))

# Let's use alembic to upgrade finex_cashbox_test
