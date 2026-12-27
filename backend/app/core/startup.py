"""What the server checks once, before it answers the first request."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import Engine, text

from app.core.config import settings
from app.db.session import engine


# Rights that would let the API pass by row-level security or the finex_api_* functions.
EXCESSIVE_RIGHTS = """
    SELECT concat_ws(', ',
        CASE WHEN r.rolsuper THEN 'superuser' END,
        CASE WHEN r.rolbypassrls THEN 'bypasses row-level security' END,
        CASE WHEN r.rolcreaterole THEN 'creates roles' END,
        CASE WHEN r.rolcreatedb THEN 'creates databases' END,
        CASE WHEN EXISTS (
            SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname IN ('public', 'finex_private') AND c.relkind IN ('r', 'v', 'S')
              AND pg_has_role(r.oid, c.relowner, 'MEMBER')) THEN 'owns tables' END,
        CASE WHEN has_table_privilege(r.oid, 'public.journal_entries', 'INSERT, UPDATE, DELETE')
               OR has_table_privilege(r.oid, 'public.cashboxes', 'INSERT, UPDATE, DELETE')
             THEN 'writes financial tables' END)
    FROM pg_roles r WHERE r.rolname = current_user
"""


def refuse_excessive_rights(database: Engine) -> None:
    with database.connect() as connection:
        excessive = connection.scalar(text(EXCESSIVE_RIGHTS))
    if excessive:
        raise RuntimeError(f"The database account of the API has too many rights: {excessive}")


@asynccontextmanager
async def check_database_account(_app: FastAPI):
    if settings.is_production:
        refuse_excessive_rights(engine)
    yield
