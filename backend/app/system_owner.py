"""Command of the System Owner: recover a manager or appoint the first one of a branch.

    python -m app.system_owner recover --host H --database D --login so_name \
        --user-id 12 --username branch.manager
    python -m app.system_owner appoint ... --branch-id 3

It signs in with the System Owner's own PostgreSQL login (database/finex_system_owner.sql)
and asks for the password and the reason. It reads neither .env nor SECRET_KEY. PostgreSQL
gets only the hash of the new temporary password, which is shown once on this screen and
kept nowhere. Give it to the manager in person; it must be changed at the next sign-in.
"""

import argparse
import getpass
import secrets
import sys

import psycopg
from pwdlib import PasswordHash


def parse(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.system_owner")
    commands = parser.add_subparsers(dest="action", required=True)
    for name, text in (
        ("recover", "give a manager a new temporary password"),
        ("appoint", "make an employee the first manager of the branch"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("--host", required=True)
        command.add_argument("--port", type=int, default=5432)
        command.add_argument("--database", required=True)
        command.add_argument("--login", required=True, help="your own PostgreSQL login")
        command.add_argument("--user-id", type=int, required=True)
        command.add_argument("--username", required=True)
        if name == "appoint":
            command.add_argument("--branch-id", type=int, required=True)
    return parser.parse_args(argv)


def main(argv: list[str], ask=input, ask_secret=getpass.getpass, show=print) -> int:
    options = parse(argv)
    password = ask_secret(f"PostgreSQL password of {options.login}: ")
    reason = ask("Reason: ")
    target = f"{options.username} (number {options.user_id})"
    if ask(f"Type the username to {options.action} {target}: ") != options.username:
        show("Nothing was changed: the username is different.")
        return 1

    temporary = secrets.token_urlsafe(18)
    account = [options.user_id, options.username]
    if options.action == "recover":
        function = "finex_owner_recover_manager(%s, %s, %s, %s)"
    else:
        function = "finex_owner_appoint_first_manager(%s, %s, %s, %s, %s)"
        account.append(options.branch_id)
    try:
        with psycopg.connect(
            host=options.host, port=options.port, dbname=options.database,
            user=options.login, password=password, connect_timeout=10,
            application_name="finex-system-owner",
        ) as connection:
            connection.execute(
                f"SELECT public.{function}",
                [*account, reason, PasswordHash.recommended().hash(temporary)],
            )
    except psycopg.Error as error:
        # The message only: the details could repeat what was sent.
        show(f"Nothing was changed: {error.diag.message_primary or 'no connection'}")
        return 1
    show(f"Done. Temporary password of {target}, shown only now: {temporary}")
    return 0


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.exit("Run this in a terminal: the password must not end up in a file or log.")
    sys.exit(main(sys.argv[1:]))
