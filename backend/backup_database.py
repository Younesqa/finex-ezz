"""Backs up, checks and restores a FinEx database. docs/backup-and-restore.md has the procedure.

    python backup_database.py new-key  KEYFILE
    python backup_database.py backup   --key-file KEYFILE --to DIR --offsite DIR [--files DIR]
    python backup_database.py verify   FILE --key-file KEYFILE
    python backup_database.py restore  FILE --key-file KEYFILE --confirm DATABASE [--files-to DIR]
    python backup_database.py prune    DIR [--apply]

A backup is one encrypted file: the dump, the roles without passwords, the pictures if asked
for, and a checksum of each. It is never on disk unencrypted. Without the key file it is
worthless, so keep the key somewhere else than the backups.

FINEX_BACKUP_DB_URL   the database to read, for backup. Its owner: row-level security would
                      hide rows from others, and pg_dump then stops.
FINEX_RESTORE_DB_URL  an EMPTY database under a new name, for restore. A database that holds
                      anything, or has the name of the application's, is refused.
--container NAME      runs the PostgreSQL tools in that running container, for a computer that
                      has none. It must be the server that the URL names; this is checked.
"""

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

import db_safety
from db_safety import Target, UnsafeDatabase


SQL = Path(__file__).resolve().parents[1] / "database"
FILE_NAME = re.compile(r"finex-[A-Za-z0-9_]+-(\d{8}T\d{6}Z)\.backup")
KEEP_DAYS, KEEP_WEEKS, KEEP_MONTHS = 14, 8, 24


class BackupError(RuntimeError):
    pass


def run_tool(target: Target, container: str | None, tool: str, *arguments: str,
             data: bytes | None = None, connect: bool = True) -> bytes:
    """One PostgreSQL tool. The password goes through the environment, never the command."""
    environment = dict(os.environ)
    for name in db_safety.REDIRECTING_VARIABLES:
        environment.pop(name, None)
    if container:
        # The socket of the official image needs no password.
        command = ["docker", "exec", "-i", container, tool]
        address = ["-U", target.user]
    else:
        command = [tool]
        address = ["-h", target.host, "-p", str(target.port), "-U", target.user, "-w"]
        if target.password:
            environment["PGPASSWORD"] = target.password
    try:
        done = subprocess.run([*command, *(address if connect else []), *arguments],
                              input=data if data is not None else b"",
                              capture_output=True, env=environment)
    except FileNotFoundError:
        raise BackupError(f"{command[0]} was not found; see --container") from None
    if done.returncode:
        raise BackupError(f"{tool} failed: {done.stderr.decode(errors='replace').strip()[:2000]}")
    return done.stdout


def check_same_server(target: Target, container: str | None) -> None:
    """The checks use the URL, the tools the container: both must be one server."""
    if not container:
        return
    query = "SELECT system_identifier FROM pg_control_system()"
    with target.connect() as connection:
        by_url = str(connection.execute(query).fetchone()[0])
    inside = run_tool(target, container, "psql", "-d", target.database, "-AtXc", query)
    if inside.decode().strip() != by_url:
        raise UnsafeDatabase(f"{container} is not the server that the URL names")


def read_key(path: Path) -> Fernet:
    try:
        return Fernet(path.read_bytes().strip())
    except (OSError, ValueError) as error:
        raise BackupError(f"No usable key in {path}: {type(error).__name__}") from None


def pack(parts: dict[str, bytes], about: dict, files: Path | None, key: Fernet) -> bytes:
    if files:
        for path in sorted(files.rglob("*")):
            if path.is_file() and not path.is_symlink():
                parts[f"files/{path.relative_to(files).as_posix()}"] = path.read_bytes()
    manifest = about | {"sha256": {name: hashlib.sha256(data).hexdigest()
                                   for name, data in parts.items()}}
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, data in {"manifest.json": json.dumps(manifest).encode(), **parts}.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return key.encrypt(buffer.getvalue())


def unpack(encrypted: bytes, key: Fernet) -> tuple[dict, dict[str, bytes]]:
    """The manifest and the parts, after checking that nothing is missing or changed."""
    try:
        plain = key.decrypt(encrypted)
    except InvalidToken:
        raise BackupError("The file is damaged, or belongs to another key") from None
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as archive:
        parts = {entry.name: archive.extractfile(entry).read() for entry in archive}
    manifest = json.loads(parts.pop("manifest.json"))
    if manifest["sha256"] != {name: hashlib.sha256(data).hexdigest()
                              for name, data in parts.items()}:
        raise BackupError("The contents do not match their checksums")
    return manifest, parts


def check_dump(target: Target, container: str | None, dump: bytes) -> int:
    """pg_restore reads the whole table of contents. Returns the number of tables with rows."""
    listing = run_tool(target, container, "pg_restore", "--list", data=dump, connect=False)
    tables = re.findall(r" TABLE DATA (\S+) (\S+) ", listing.decode())
    if ("public", "alembic_version") not in tables:
        raise BackupError("The dump holds no FinEx database")
    return len(tables)


def write(folder: Path, name: str, data: bytes) -> Path:
    """Under its final name only when it is complete and reads back the same."""
    folder.mkdir(parents=True, exist_ok=True)
    path, partial = folder / name, folder / f"{name}.part"
    partial.write_bytes(data)
    if partial.read_bytes() != data:
        raise BackupError(f"{partial} reads back differently")
    partial.replace(path)
    return path


def backup(options: argparse.Namespace) -> None:
    key = read_key(options.key_file)
    folders = [options.to] + ([options.offsite] if options.offsite else [])
    for folder in folders:
        folder.mkdir(parents=True, exist_ok=True)
        if options.key_file.resolve().is_relative_to(folder.resolve()):
            raise BackupError("The key must not be stored with the backups")
    if options.offsite and os.stat(options.to).st_dev == os.stat(options.offsite).st_dev:
        raise BackupError("--offsite is on the same drive as --to, so both would be lost together")

    target = db_safety.parse(os.environ.get("FINEX_BACKUP_DB_URL"), "FINEX_BACKUP_DB_URL")
    check_same_server(target, options.container)
    dump = run_tool(target, options.container, "pg_dump", "--format=custom", "-d", target.database)
    roles = run_tool(target, options.container, "pg_dumpall", "--roles-only",
                     "--no-role-passwords", "-l", target.database)
    tables = check_dump(target, options.container, dump)
    now = datetime.now(timezone.utc)
    data = pack({"database.dump": dump, "roles.sql": roles},
                {"database": target.database, "created": now.isoformat(timespec="seconds"),
                 "with_files": bool(options.files)}, options.files, key)
    unpack(data, key)
    name = f"finex-{target.database}-{now:%Y%m%dT%H%M%SZ}.backup"
    for folder in folders:
        print("Written and checked:", write(folder, name, data))
    print(f"{tables} tables, {len(data):,} bytes")
    if not options.offsite:
        raise BackupError("This is the ONLY copy. Give --offsite a folder on another device")


def verify(options: argparse.Namespace) -> tuple[dict, dict[str, bytes]]:
    manifest, parts = unpack(options.file.read_bytes(), read_key(options.key_file))
    tables = check_dump(Target("", 0, "", "", None), options.container, parts["database.dump"])
    pictures = sum(name.startswith("files/") for name in parts)
    print(f"{manifest['database']} of {manifest['created']}: readable, "
          f"{tables} tables, {pictures} files")
    return manifest, parts


def restore(options: argparse.Namespace) -> None:
    target = db_safety.parse(os.environ.get("FINEX_RESTORE_DB_URL"), "FINEX_RESTORE_DB_URL")
    if db_safety.is_protected_name(target.database):
        raise UnsafeDatabase(f"{target.database} is protected; restore under a new name")
    if options.confirm != target.database:
        raise UnsafeDatabase(f"--confirm must be the name of the database, {target.database}")
    if options.files_to and options.files_to.exists() and any(options.files_to.iterdir()):
        raise UnsafeDatabase(f"{options.files_to} is not empty")
    _, parts = verify(options)
    check_same_server(target, options.container)
    with target.connect(autocommit=True) as connection:
        if not db_safety.is_empty(connection):
            raise UnsafeDatabase(f"{target.database} is not empty; nothing was changed")
        # The privileges in the dump name these roles.
        connection.execute((SQL / "baseline" / "roles.sql").read_text(encoding="utf-8"))
    run_tool(target, options.container, "pg_restore", "--exit-on-error", "--single-transaction",
             "-d", target.database, data=parts["database.dump"])
    with target.connect() as connection:
        revision = connection.execute("SELECT version_num FROM public.alembic_version").fetchall()
    if options.files_to:
        root = options.files_to.resolve()
        for name, data in parts.items():
            if name.startswith("files/"):
                path = (root / name.removeprefix("files/")).resolve()
                if not path.is_relative_to(root):
                    raise BackupError(f"Refused a path outside the folder: {name}")
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
    print(f"Restored into {target} at revision {revision[0][0]}")
    print("Still to do: the logins and their passwords (docs/backup-and-restore.md)")


def to_keep(names: list[str]) -> set[str]:
    """The newest of each of the last days, weeks and months that have a backup."""
    dated = sorted(((datetime.strptime(FILE_NAME.fullmatch(name)[1], "%Y%m%dT%H%M%SZ"), name)
                    for name in names), reverse=True)
    keep = {name for _, name in dated[:3]}
    for period, count in (("%Y-%m-%d", KEEP_DAYS), ("%G-%V", KEEP_WEEKS), ("%Y-%m", KEEP_MONTHS)):
        newest = {}
        for moment, name in dated:
            newest.setdefault(moment.strftime(period), name)
        keep.update(list(newest.values())[:count])
    return keep


def prune(options: argparse.Namespace) -> None:
    """Only files that this script named. Without --apply it only says what it would do."""
    by_database: dict[str, list[str]] = {}
    for path in options.folder.iterdir():
        if path.is_file() and FILE_NAME.fullmatch(path.name):
            by_database.setdefault(path.name.rsplit("-", 1)[0], []).append(path.name)
    for names in by_database.values():
        for name in sorted(set(names) - to_keep(names)):
            print("Deleted" if options.apply else "Would delete", options.folder / name)
            if options.apply:
                (options.folder / name).unlink()


def new_key(options: argparse.Namespace) -> None:
    with open(options.file, "xb") as file:     # never over an existing key
        file.write(Fernet.generate_key())
    if os.name == "posix":
        os.chmod(options.file, 0o600)
    print(f"Written: {options.file}. Keep a second copy of it, away from the backups.")


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, action, *with_file, uses_key=True):
        sub = commands.add_parser(name)
        sub.set_defaults(action=action)
        for argument in with_file:
            sub.add_argument(argument, type=Path)
        if uses_key:
            sub.add_argument("--key-file", type=Path, required=True)
            sub.add_argument("--container")
        return sub

    command("new-key", new_key, "file", uses_key=False)
    sub = command("backup", backup)
    sub.add_argument("--to", type=Path, required=True)
    sub.add_argument("--offsite", type=Path)
    sub.add_argument("--files", type=Path, help="the folder with the pictures of the documents")
    command("verify", verify, "file")
    sub = command("restore", restore, "file")
    sub.add_argument("--confirm", required=True, metavar="DATABASE")
    sub.add_argument("--files-to", type=Path)
    command("prune", prune, "folder", uses_key=False).add_argument("--apply", action="store_true")

    options = parser.parse_args()
    if getattr(options, "container", None) and not shutil.which("docker"):
        raise SystemExit("docker was not found")
    try:
        options.action(options)
    except (UnsafeDatabase, BackupError, FileExistsError) as error:
        raise SystemExit(f"FAILED: {error}")


if __name__ == "__main__":
    main()
