# Connection strings and keys come from the environment, never from this file:
# FINEX_SOURCE_DB_URL, FINEX_TEST_DB_URL, SECRET_KEY, IDEMPOTENCY_ENCRYPTION_KEY.
import os
import psycopg

src_url = os.environ["FINEX_SOURCE_DB_URL"]
dst_url = os.environ["FINEX_TEST_DB_URL"]

conn_src = psycopg.connect(src_url)
conn_dst = psycopg.connect(dst_url, autocommit=True)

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
            
            try:
                cur_dst.execute(f"ALTER TABLE {t} DISABLE TRIGGER ALL;")
            except Exception:
                pass

            for r in rows:
                row_dict = dict(zip(col_names, r))
                try:
                    cur_dst.execute(f"INSERT INTO {t} ({cols_str}) VALUES ({placeholders}) ON CONFLICT DO NOTHING", row_dict)
                except Exception as ex:
                    print(f"Insert error in {t}: {ex}")

            try:
                cur_dst.execute(f"ALTER TABLE {t} ENABLE TRIGGER ALL;")
            except Exception:
                pass
            print(f"Populated {t} with {len(rows)} rows")

# Also copy DB functions/routines if needed, or check if they exist in source and dst
print("Data population completed successfully!")
