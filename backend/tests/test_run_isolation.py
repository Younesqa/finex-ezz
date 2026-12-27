"""conftest.py itself: a run is refused before its first test, and a skip can fail it."""

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy.engine import make_url

from app.core.config import settings
from app.db.session import engine


BACKEND = Path(__file__).resolve().parents[1]


def _run(*arguments, **variables):
    environment = {name: value for name, value in os.environ.items()
                   if not name.startswith("FINEX_")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *arguments],
        cwd=BACKEND, env=environment | variables, capture_output=True, text=True, timeout=120)


def test_tests_never_see_the_database_or_the_key_of_the_application():
    for url in (make_url(settings.DATABASE_URL), engine.url):
        assert (url.port, url.database) == (1, "finex_no_database")
    assert settings.SECRET_KEY.startswith("only-for-tests-")
    assert not settings.GEMINI_API_KEY


def test_a_protected_database_stops_the_run():
    for variable in ("FINEX_TEST_DB_URL", "FINEX_AUTH_TEST_DATABASE_URL", "FINEX_TEST_APP_DB_URL"):
        done = _run("tests/test_db_safety.py",
                    **{variable: "postgresql+psycopg://u:hidden-pw@127.0.0.1:1/ezz_finex_db"})
        output = done.stdout + done.stderr
        assert done.returncode == 4 and "Refused: " in output
        assert "passed" not in output and "hidden-pw" not in output


def test_a_skipped_test_fails_the_run_when_asked():
    skipped = "tests/test_customers_api.py"
    assert _run(skipped).returncode == 0
    done = _run(skipped, FINEX_FAIL_ON_SKIP="1")
    assert done.returncode == 1 and "skipped, so this run fails" in done.stdout
