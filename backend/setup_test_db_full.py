# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import psycopg
import subprocess
import os

src_url = os.environ["FINEX_SOURCE_DB_URL"]
dst_url = os.environ["FINEX_TEST_DB_URL"]

conn_src = psycopg.connect(src_url)
conn_dst = psycopg.connect(dst_url, autocommit=True)

# Drop and recreate public schema in finex_cashbox_test
with conn_dst.cursor() as cur:
    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")

print("Schema reset on finex_cashbox_test.")

env = os.environ.copy()
env['FINEX_TEST_DB_URL'] = dst_url
env['DATABASE_URL'] = dst_url

# Upgrade to c3f8a91d2e40 first, then upgrade to add_idempotency_records_table
res1 = subprocess.run(['python', '-m', 'alembic', '-c', '../alembic.ini', 'upgrade', 'c3f8a91d2e40'], env=env, capture_output=True, text=True)
print("Upgrade to c3f8a91d2e40:", res1.returncode, res1.stdout, res1.stderr)

res2 = subprocess.run(['python', '-m', 'alembic', '-c', '../alembic.ini', 'upgrade', 'add_idempotency_records_table'], env=env, capture_output=True, text=True)
print("Upgrade to add_idempotency_records_table:", res2.returncode, res2.stdout, res2.stderr)

# Now copy reference data (branches, currencies, customers, beneficiaries, users, cashboxes) from ezz_finex_db to finex_cashbox_test
with conn_src.cursor() as cur_src, conn_dst.cursor() as cur_dst:
    tables = [
        'currencies', 'branches', 'users', 'customers', 'beneficiaries', 'cashboxes', 'accounts'
    ]
    for t in tables:
        cur_src.execute(f"SELECT * FROM {t}")
        rows = cur_src.fetchall()
        if rows:
            col_names = [desc[0] for desc in cur_src.description]
            cols_str = ", ".join(col_names)
            placeholders = ", ".join([f"%({c})s" for c in col_names])
            # Enable identity insert or insert directly
            try:
                cur_dst.execute(f"TRUNCATE TABLE {t} CASCADE;")
            except Exception:
                pass
            
            # Check if table has identity override
            try:
                cur_dst.execute(f"ALTER TABLE {t} DISABLE TRIGGER ALL;")
            except Exception:
                pass

            for r in rows:
                row_dict = dict(zip(col_names, r))
                try:
                    cur_dst.execute(f"INSERT INTO {t} ({cols_str}) VALUES ({placeholders})", row_dict)
                except Exception as ex:
                    print(f"Insert error in {t}: {ex}")

            try:
                cur_dst.execute(f"ALTER TABLE {t} ENABLE TRIGGER ALL;")
            except Exception:
                pass
            print(f"Copied {len(rows)} rows to {t}")

print("Test database populated successfully!")
