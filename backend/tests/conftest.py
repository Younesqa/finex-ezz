"""What holds for every test run: no test reaches a database that is not disposable.

- DATABASE_URL and SECRET_KEY of .env never reach a test: they are replaced by values that
  lead nowhere, before app.core.config is imported. Subprocesses inherit them.
- The variables that name a test database are checked by db_safety, on the server too. A
  database that is refused stops the run before the first test.
- Uploaded pictures go to a temporary folder, never to private_data.
- FINEX_FAIL_ON_SKIP=1 (CI) makes a run with a skipped test fail: skipped is not passed.

Markers, given by what a file uses: postgres, api, unit. For example  pytest -m "not postgres"
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import db_safety  # noqa: E402

_FOLDER = tempfile.mkdtemp(prefix="finex-test-images-")
atexit.register(shutil.rmtree, _FOLDER, ignore_errors=True)

# These need PostgreSQL too, without saying so in their names.
_POSTGRES_FILES = {"test_auth_session_concurrency", "test_customers_api", "test_exchange_rates_api"}


# The PostgreSQL tests share one database, and some depend on what is not in it yet. Migrations
# refuse to be taken back once there are expenses, vouchers or opening balances,
# and the sign-in limits count the events of the last minutes. So these files go first, in
# this order, on a newly built database (setup_test_db.py).
_FIRST = ("test_without_push_postgres",             # works on a copy and leaves nothing
          "test_attendance",                        # all of them: go back the furthest
          "test_row_security_migration_postgres",
          "test_notifications_postgres",
          "test_customer_rules_migration_postgres")


def _place(item) -> int:
    return next((place for place, name in enumerate(_FIRST)
                 if item.path.stem.startswith(name)), len(_FIRST))


def _check_databases() -> None:
    owner = os.environ.get("FINEX_TEST_DB_URL")
    for variable in ("FINEX_TEST_DB_URL", "FINEX_AUTH_TEST_DATABASE_URL"):
        if os.environ.get(variable):
            db_safety.connect_test_database(os.environ[variable], variable).close()
    if os.environ.get("FINEX_TEST_APP_DB_URL"):
        api = db_safety.check_test_target(
            os.environ["FINEX_TEST_APP_DB_URL"], "FINEX_TEST_APP_DB_URL")
        target = db_safety.check_test_target(owner)
        if (api.address, api.database) != (target.address, target.database):
            raise db_safety.UnsafeDatabase("Both test URLs must name the same database")


def pytest_configure(config):
    try:
        # First, while DATABASE_URL still names what has to be protected.
        _check_databases()
    except db_safety.UnsafeDatabase as refusal:
        raise pytest.UsageError(f"Refused: {refusal}") from None
    os.environ.update({
        "DATABASE_URL": "postgresql+psycopg://nobody:none@127.0.0.1:1/finex_no_database",
        "SECRET_KEY": "only-for-tests-0123456789abcdef0123456789abcdef",
        "FINEX_ENVIRONMENT": "development",
        "IDEMPOTENCY_ENCRYPTION_KEY": "",
        "GEMINI_API_KEY": "",
        "GROQ_API_KEY": "",
        "EMPLOYEE_ID_IMAGE_STORAGE_DIR": str(Path(_FOLDER) / "employee"),
        "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR": str(Path(_FOLDER) / "customer"),
    })


def pytest_collection_modifyitems(items):
    items.sort(key=_place)
    for item in items:
        name = item.path.stem
        if name.endswith("_postgres") or name in _POSTGRES_FILES:
            item.add_marker(pytest.mark.postgres)
        elif hasattr(item.module, "TestClient"):
            item.add_marker(pytest.mark.api)
        else:
            item.add_marker(pytest.mark.unit)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter else 0
    if os.environ.get("FINEX_FAIL_ON_SKIP") == "1" and skipped and exitstatus == 0:
        reporter.write_line(f"FINEX_FAIL_ON_SKIP: {skipped} skipped, so this run fails", red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
