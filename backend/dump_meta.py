# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import os
import psycopg

conn_src = psycopg.connect(os.environ["FINEX_SOURCE_DB_URL"])
conn_dst = psycopg.connect(os.environ["FINEX_TEST_DB_URL"], autocommit=True)

with conn_src.cursor() as cur_src:
    cur_src.execute("""
        SELECT tablename FROM pg_tables WHERE schemaname = 'public';
    """)
    tables = [r[0] for r in cur_src.fetchall()]

print("Tables:", tables)

with conn_src.cursor() as cur_src:
    cur_src.execute("""
        SELECT routine_name FROM information_schema.routines WHERE routine_schema = 'public';
    """)
    routines = [r[0] for r in cur_src.fetchall()]

print("Routines:", routines)
