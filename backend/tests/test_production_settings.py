"""The production settings: what stops the server, and what it hides."""

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core import startup
from app.core.config import Settings
from app.db.session import engine


BACKEND = Path(__file__).resolve().parents[1]
GOOD = {
    "FINEX_ENVIRONMENT": "production",
    "DATABASE_URL": "postgresql+psycopg://finex_app_login:hidden-pw@db:5432/finex_live",
    "SECRET_KEY": "s" * 40,
    "IDEMPOTENCY_ENCRYPTION_KEY": "i" * 40,
    "FINEX_ALLOWED_HOSTS": "api.example.com",
}


def make(**changes):
    return Settings(_env_file=None, **(GOOD | changes))


def test_good_settings_start():
    assert make().allowed_hosts == ["api.example.com"]


@pytest.mark.parametrize("changes, name", [
    ({"SECRET_KEY": "short"}, "SECRET_KEY"),
    ({"SECRET_KEY": "replace_with_a_long_random_secret_value"}, "SECRET_KEY"),
    ({"IDEMPOTENCY_ENCRYPTION_KEY": ""}, "IDEMPOTENCY_ENCRYPTION_KEY"),
    ({"IDEMPOTENCY_ENCRYPTION_KEY": "s" * 40}, "must differ"),
    ({"FINEX_ALLOWED_HOSTS": ""}, "FINEX_ALLOWED_HOSTS"),
    ({"FINEX_ALLOWED_HOSTS": "*"}, "FINEX_ALLOWED_HOSTS"),
    ({"DATABASE_URL": "postgresql+psycopg://postgres:hidden-pw@db/finex_live"}, "finex_app_login"),
])
def test_unsafe_production_settings_stop_the_server(changes, name):
    with pytest.raises(ValidationError, match=name) as refusal:
        make(**changes)
    assert "hidden-pw" not in refusal.value.errors()[0]["msg"]
    make(**changes, FINEX_ENVIRONMENT="development")


def test_the_password_of_the_owner_may_not_reach_the_api(monkeypatch):
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")
    with pytest.raises(ValidationError, match="POSTGRES_PASSWORD"):
        make()


def test_an_account_with_too_many_rights_stops_the_server():
    def database(answer):
        connection = SimpleNamespace(scalar=lambda _statement: answer)

        class Connected:
            def __enter__(self):
                return connection

            def __exit__(self, *_):
                pass
        return SimpleNamespace(connect=Connected)
    startup.refuse_excessive_rights(database(""))
    with pytest.raises(RuntimeError, match="superuser"):
        startup.refuse_excessive_rights(database("superuser, owns tables"))


def test_errors_of_the_database_do_not_carry_values():
    assert engine.hide_parameters


def test_production_hides_the_documentation_and_other_hosts():
    """In a process of its own: the settings are read on import."""
    program = """
from fastapi.testclient import TestClient
from app.main import app
api = TestClient(app, base_url="https://api.example.com")
assert api.get("/").status_code == 200
assert [api.get(path).status_code for path in ("/docs", "/redoc", "/openapi.json")] == [404] * 3
assert TestClient(app, base_url="https://evil.example").get("/").status_code == 400
"""
    import os
    done = subprocess.run([sys.executable, "-c", program], cwd=BACKEND, capture_output=True,
                          text=True, env=os.environ | GOOD, timeout=60)
    assert done.returncode == 0, done.stderr


def test_development_keeps_the_documentation():
    from app.main import app
    assert TestClient(app).get("/openapi.json").status_code == 200
