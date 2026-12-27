# Building a new database

A new database is built from Git alone:

| File | Holds |
|---|---|
| `database/baseline/roles.sql` | the roles without a login |
| `database/baseline/schema.sql` | the schema of revision `f3ef77c12f2e`, which is empty in Alembic |
| `database/baseline/seed.sql` | currencies, chart of accounts, settings, the USD rate |
| `backend/migrations/versions` | everything since; unchanged |
| `database/finex_app_privileges.sql` | the rights of the API, applied **after `e5b9c1f04a37`** |
| `database/finex_system_owner.sql` | the rights of the System Owner, applied at the end |

`backend/build_database.py` runs them in that order. It needs an existing, empty database and a
superuser, and it refuses a database that holds anything. It creates and drops no database.

```powershell
cd backend
$env:FINEX_BUILD_DB_URL = 'postgresql://postgres:<password>@127.0.0.1:<port>/<database>'
$env:FINEX_APP_LOGIN_PASSWORD = '<at least 16 characters>'
python build_database.py --confirm <database>
```

Then, with `DATABASE_URL` naming the owner and `SECRET_KEY` the one of the API:

1. `python -m app.install_actor_key`
2. In psql: `INSERT INTO branches (branch_name, location, phone) VALUES (...) RETURNING branch_id;`
3. `python -m app.cli.create_manager`, with that number.

**An existing database** is never built again. It is upgraded with
`python -m alembic -c ../alembic.ini upgrade head`, after a backup, with `DATABASE_URL` naming
the owner for that one command. That a migration file exists does not mean it was applied:
`alembic current` says what was.

## Test databases

The database must be on this computer, on another server than the application's, and its name
needs the word `test` (`finex_cashbox_test`). `--disposable-test` classifies it while it is
still empty; tests and helper scripts refuse a database without that mark. The rules are in
`backend/db_safety.py`.

```powershell
$env:FINEX_TEST_DB_URL     = 'postgresql://postgres:<password>@127.0.0.1:<port>/finex_cashbox_test'
$env:FINEX_TEST_APP_DB_URL = 'postgresql://finex_app_login:<password>@127.0.0.1:<port>/finex_cashbox_test'
python -m pytest -m postgres          # and without PostgreSQL: -m "not postgres"

# Empties it and builds it again. Both statements must name the database.
$env:FINEX_ALLOW_TEST_DB_RESET = 'finex_cashbox_test'
python setup_test_db.py --confirm-reset finex_cashbox_test
```

Build the database again before each complete run: some tests need one without the rows that
others leave behind. A run takes about 15 minutes.

A skipped test is not a passed one. With `FINEX_FAIL_ON_SKIP=1`, as in CI, it fails the run.
