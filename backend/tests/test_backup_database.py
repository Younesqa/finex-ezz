"""The backup file, the refusals of a restore and the retention, without a database."""

import argparse
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

import backup_database as tool
import db_safety


DUMP = b"PGDMP not a real one"
LISTING = b"4000; 0 0 TABLE DATA public alembic_version postgres\n"


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "keys" / "backup.key"
    path.parent.mkdir()
    path.write_bytes(Fernet.generate_key())
    return path


@pytest.fixture
def tools(monkeypatch):
    """The PostgreSQL tools: what was called, and what they answer."""
    calls = []

    def run(_target, _container, name, *arguments, data=None, connect=True):
        calls.append((name, *arguments))
        return {"pg_dump": DUMP, "pg_dumpall": b"CREATE ROLE x;", "pg_restore": LISTING}[name]
    monkeypatch.setattr(tool, "run_tool", run)
    monkeypatch.setenv("FINEX_BACKUP_DB_URL", "postgresql://owner:pw@127.0.0.1:1/finex_live")
    return calls


def options(**values):
    return argparse.Namespace(**{"container": None, "offsite": None, "files": None,
                                 "files_to": None, **values})


def make(tmp_path, key, **more):
    with pytest.raises(tool.BackupError, match="ONLY copy"):
        tool.backup(options(key_file=key, to=tmp_path / "a", **more))
    (path,) = (tmp_path / "a").iterdir()
    return path


def test_a_backup_is_encrypted_and_reads_back(tmp_path, key, tools):
    pictures = tmp_path / "pictures"
    (pictures / "customers").mkdir(parents=True)
    (pictures / "customers" / "1.jpg").write_bytes(b"a picture")
    path = make(tmp_path, key, files=pictures)
    assert tool.FILE_NAME.fullmatch(path.name)
    assert DUMP not in path.read_bytes() and b"a picture" not in path.read_bytes()
    manifest, parts = tool.verify(options(file=path, key_file=key))
    assert manifest["database"] == "finex_live"
    assert parts == {"database.dump": DUMP, "roles.sql": b"CREATE ROLE x;",
                     "files/customers/1.jpg": b"a picture"}


def test_a_damaged_file_or_a_wrong_key_is_noticed(tmp_path, key, tools):
    path = make(tmp_path, key)
    other = tmp_path / "other.key"
    other.write_bytes(Fernet.generate_key())
    with pytest.raises(tool.BackupError, match="damaged"):
        tool.verify(options(file=path, key_file=other))
    data = bytearray(path.read_bytes())
    data[len(data) // 2] ^= 1
    path.write_bytes(data)
    with pytest.raises(tool.BackupError, match="damaged"):
        tool.verify(options(file=path, key_file=key))


def test_a_dump_of_something_else_is_not_a_backup(tmp_path, key, tools, monkeypatch):
    monkeypatch.setattr(tool, "run_tool", lambda *_, **__: b"")
    with pytest.raises(tool.BackupError, match="no FinEx database"):
        tool.backup(options(key_file=key, to=tmp_path / "a"))
    assert list((tmp_path / "a").iterdir()) == []


def test_the_second_copy_must_be_elsewhere_and_the_key_too(tmp_path, key, tools):
    with pytest.raises(tool.BackupError, match="same drive"):
        tool.backup(options(key_file=key, to=tmp_path / "a", offsite=tmp_path / "b"))
    with pytest.raises(tool.BackupError, match="key must not be stored"):
        tool.backup(options(key_file=key, to=key.parent))
    assert tools == []


def test_two_copies_are_a_success(tmp_path, key, tools, monkeypatch):
    here, there = tmp_path / "a", tmp_path / "b"
    real = os.stat

    def stat(path, **more):
        found = real(path, **more)
        if path != there:
            return found
        fields = list(found)
        fields[2] = found.st_dev + 1  # st_dev: another disk; the rest stays real
        return os.stat_result(fields)

    monkeypatch.setattr(tool.os, "stat", stat)
    tool.backup(options(key_file=key, to=here, offsite=there))
    (one,), (two,) = here.iterdir(), there.iterdir()
    assert one.name == two.name and one.read_bytes() == two.read_bytes()


class FakeServer:
    def __init__(self, empty):
        self.empty, self.changes = empty, []

    def execute(self, statement, _parameters=None):
        if "NOT EXISTS (SELECT 1 FROM pg_class" in statement:
            return argparse.Namespace(fetchone=lambda: (self.empty,))
        if "alembic_version" in statement:
            return argparse.Namespace(fetchall=lambda: [("d6a2f8b4c917",)])
        self.changes.append(statement)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


@pytest.mark.parametrize("database, confirm, empty, reason", [
    ("ezz_finex_db", "ezz_finex_db", True, "protected"),
    ("postgres", "postgres", True, "protected"),
    ("finex_restored", "ezz_finex_db", True, "--confirm"),
    ("finex_restored", "finex_restored", False, "not empty"),
])
def test_a_restore_is_refused(tmp_path, key, tools, monkeypatch, database, confirm, empty, reason):
    path = make(tmp_path, key)
    server = FakeServer(empty)
    monkeypatch.setattr(db_safety.Target, "connect", lambda *_, **__: server)
    monkeypatch.setenv("FINEX_RESTORE_DB_URL", f"postgresql://owner:pw@127.0.0.1:1/{database}")
    with pytest.raises(db_safety.UnsafeDatabase, match=reason):
        tool.restore(options(file=path, key_file=key, confirm=confirm))
    assert server.changes == []
    assert not [call for call in tools if "--single-transaction" in call]


def test_a_restore_fills_an_empty_database(tmp_path, key, tools, monkeypatch):
    pictures = tmp_path / "pictures"
    pictures.mkdir()
    (pictures / "1.jpg").write_bytes(b"a picture")
    path = make(tmp_path, key, files=pictures)
    monkeypatch.setattr(db_safety.Target, "connect", lambda *_, **__: FakeServer(True))
    monkeypatch.setenv("FINEX_RESTORE_DB_URL", "postgresql://owner:pw@127.0.0.1:1/finex_restored")
    tool.restore(options(file=path, key_file=key, confirm="finex_restored",
                         files_to=tmp_path / "back"))
    assert ("pg_restore", "--exit-on-error", "--single-transaction", "-d",
            "finex_restored") in tools
    assert (tmp_path / "back" / "1.jpg").read_bytes() == b"a picture"


def test_retention_and_what_prune_may_touch(tmp_path):
    start = datetime(2026, 12, 27, 3)
    names = [f"finex-live-{start - timedelta(days=day):%Y%m%dT%H%M%SZ}.backup"
             for day in range(400)]
    kept = tool.to_keep(names)
    assert set(names[:14]) <= kept and names[20] not in kept
    assert 14 + 6 <= len(kept) <= 14 + 8 + 24
    assert len({name[11:17] for name in kept}) == 14        # one of every month at least
    for name in (*names, "ezz_finex_db_20261221_pre_phase1.dump", "notes.txt"):
        (tmp_path / name).write_bytes(b"")
    tool.prune(options(folder=tmp_path, apply=False))
    assert len(list(tmp_path.iterdir())) == 402
    tool.prune(options(folder=tmp_path, apply=True))
    assert {path.name for path in tmp_path.iterdir()} == kept | {
        "ezz_finex_db_20261221_pre_phase1.dump", "notes.txt"}


def test_a_key_is_never_overwritten(tmp_path):
    path = tmp_path / "k"
    tool.new_key(options(file=path))
    assert tool.read_key(path)
    with pytest.raises(FileExistsError):
        tool.new_key(options(file=path))


def test_passwords_stay_out_of_the_command(monkeypatch):
    seen = {}

    def run(command, **more):
        seen.update(command=command, environment=more["env"])
        return argparse.Namespace(returncode=0, stdout=b"", stderr=b"")
    monkeypatch.setattr(tool.subprocess, "run", run)
    tool.run_tool(db_safety.parse("postgresql://o:hidden-pw@127.0.0.1/finex_x", "X"), None,
                  "pg_dump")
    assert "hidden-pw" not in " ".join(seen["command"])
    assert seen["environment"]["PGPASSWORD"] == "hidden-pw"


def test_the_procedure_is_documented():
    guide = Path(tool.__file__).parents[1] / "docs" / "backup-and-restore.md"
    text = guide.read_text(encoding="utf-8")
    for command in ("new-key", "backup", "verify", "restore", "prune"):
        assert f"backup_database.py {command}" in text
