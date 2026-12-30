# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import psycopg
import os

src_url = os.environ["FINEX_SOURCE_DB_URL"]
dst_url = os.environ["FINEX_TEST_DB_URL"]

# Connect and copy schema + data using psycopg
conn_src = psycopg.connect(src_url)
conn_dst = psycopg.connect(dst_url, autocommit=True)

with conn_src.cursor() as cur_src:
    cur_src.execute("""
        SELECT table_name 
        FROM information_schema.tables 
        WHERE table_schema = 'public' AND table_type = 'BASE TABLE';
    """)
    tables = [r[0] for r in cur_src.fetchall()]

# Copy data for each table
with conn_src.cursor() as cur_src, conn_dst.cursor() as cur_dst:
    # Disable triggers temporarily or copy in order
    for t in tables:
        try:
            cur_src.execute(f"SELECT * FROM {t}")
            rows = cur_src.fetchall()
            if rows:
                cols = [desc[0] for desc in cur_src.description]
                # We can use alembic/metadata or just run alembic upgrade head on finex_cashbox_test first!
        except Exception as e:
            print(f"Skipping {t}: {e}")

print('Schema sync helper ready')
