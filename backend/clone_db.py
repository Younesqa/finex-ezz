# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import os
import psycopg

src_url = os.environ["FINEX_SOURCE_DB_URL"]
dst_url = os.environ["FINEX_TEST_DB_URL"]

conn_src = psycopg.connect(src_url)
conn_dst = psycopg.connect(dst_url, autocommit=True)

with conn_dst.cursor() as cur:
    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")

# Get create table statements from source
with conn_src.cursor() as cur_src:
    cur_src.execute("""
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE';
    """)
    tables = [r[0] for r in cur_src.fetchall()]

print("Found tables:", len(tables))

# Instead of manual dump, we can use SQLAlchemy Base metadata if models cover everything,
# OR we can copy table definitions from ezz_finex_db using pg_dump via python if pg_dump was installed, 
# but since pg_dump is not in PATH, let's check where pg_dump might be or use python reflection.
