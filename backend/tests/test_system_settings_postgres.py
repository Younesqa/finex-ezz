"""PostgreSQL tests of the system settings (migration a6d1e9c4b782), over HTTP and with SQL as
the login of the API."""

import base64
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.core.db_actor import act_as
from tests.test_attendance_postgres import _alembic
from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_vault_postgres import made, refused

REVISION, PREVIOUS = "a6d1e9c4b782", "f3b6d8a1c470"
PATH = "/system-settings"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 50).decode()


@pytest.fixture
def desk(rates, api):  # noqa: F811
    env = rates
    env.employee = env.user(env.colleague_id)
    env.manager = env.user(env.sender.user_id)
    env.other = env.user(env.receiver.user_id)
    before = env.rows("SELECT setting_key, setting_value FROM system_settings")
    env.api = api
    env.patch = lambda changes, user=None: api.patch(PATH, changes, user or env.manager)
    env.issue = lambda amount, user=None: api(
        "/transfers", {**env.payload, "amount": amount, "fee": "0",
                       "receiving_branch_id": env.receiver.branch_id},
        user or env.employee, uuid4())
    yield env
    # They belong to all branches, and so to the other tests of this database.
    env.execute("DELETE FROM system_settings")
    for key, value in before:
        env.execute("INSERT INTO system_settings (setting_key, setting_value) VALUES (:k, :v)",
                    k=key, v=value)


def audit(desk):
    return desk.rows("""SELECT user_id, old_values, new_values FROM audit_logs
                        WHERE action = 'UPDATE_SYSTEM_SETTINGS' AND user_id = :u
                        ORDER BY audit_id""", u=desk.manager.user_id)


def test_a_manager_sets_them_for_every_branch(desk):
    first = made(desk.api.get(PATH, desk.manager), 200)
    assert first["company_name_ar"] is None and first["receipt_paper"] == "A4"
    assert first["transfer_approval_threshold_usd"] == "5000"
    assert (first["password_min_length"], first["updated_by_name"]) == (12, None)
    changes = {"company_name_ar": "  شركة الصرافة  ", "company_phone": "022345678",
               "company_email": "office@example.com", "company_logo": PNG,
               "receipt_show_address": False, "receipt_paper": "80mm",
               "receipt_footer": "شكراً", "transfer_max_usd": "20000.50"}
    done = made(desk.patch(changes), 200)
    assert {k: done[k] for k in changes} == {**changes, "company_name_ar": "شركة الصرافة"}
    assert done["updated_by_name"] and done["updated_at"]
    assert made(desk.api.get(PATH, desk.other), 200) == done
    receipt = made(desk.api.get(f"{PATH}/receipt", desk.employee), 200)
    assert receipt["company_logo"] == PNG and receipt["receipt_show_address"] is False
    assert not [k for k in receipt if k.endswith("_usd")]

    ((user, old, new),) = audit(desk)
    assert old["company_name_ar"] is None and new["company_name_ar"] == "شركة الصرافة"
    assert len(new["company_logo"]) == 32    # the hash
    made(desk.patch({"receipt_paper": "80mm"}), 200)    # no change, no entry
    made(desk.patch({}), 200)
    assert len(audit(desk)) == 1
    cleared = made(desk.patch({"company_logo": None, "transfer_max_usd": None,
                               "receipt_footer": ""}), 200)
    assert [cleared[k] for k in ("company_logo", "transfer_max_usd", "receipt_footer")
            ] == [None] * 3
    assert cleared["company_name_ar"] == "شركة الصرافة"


def test_who_may(desk):
    for response in (desk.api.get(PATH, desk.employee),
                     desk.patch({"company_name_ar": "x"}, desk.employee)):
        refused(response, 403)
    desk.execute("UPDATE users SET can_manage_system_settings = true WHERE user_id = :u",
                 u=desk.employee.user_id)
    made(desk.patch({"company_name_ar": "x"}, desk.user(desk.employee.user_id)), 200)


@pytest.mark.parametrize("changes", [
    {"base_currency": "ILS"}, {"company_name_ar": None}, {"company_name_ar": "  "},
    {"company_phone": "123"}, {"company_email": "x"}, {"receipt_paper": "A5"},
    {"company_logo": "%%"}, {"company_logo": base64.b64encode(b"<svg>").decode()},
    {"company_logo": base64.b64encode(b"\xff\xd8\xff" + b"x" * 300 * 1024).decode()},
    {"receipt_footer": "x" * 301}, {"receipt_show_logo": None},
    {"transfer_approval_threshold_usd": None}, {"transfer_approval_threshold_usd": "0"},
    {"transfer_max_usd": "-1"}, {"transfer_max_usd": "1.001"}, {"transfer_max_usd": "NaN"},
    {"exchange_approval_threshold_usd": "Infinity"},
])
def test_wrong_values(desk, changes):
    assert desk.patch(changes).status_code == 422


def test_the_limits_are_enforced(desk):
    made(desk.patch({"transfer_max_usd": "300", "transfer_approval_threshold_usd": "200"}), 200)
    assert made(desk.issue("199.99"))["transfer"]["approval_status"] is None
    assert made(desk.issue("200.00"))["transfer"]["approval_status"] == "pending"
    assert made(desk.issue("300.00"))["transfer"]["approval_status"] == "pending"
    count = "SELECT count(*) FROM transactions WHERE branch_id = :b"
    before = desk.scalar(count, b=desk.manager.branch_id)
    for user in (desk.employee, desk.manager):
        refused(desk.issue("300.01", user), 409, "الحد الأعلى")
    assert desk.scalar(count, b=desk.manager.branch_id) == before
    made(desk.patch({"transfer_max_usd": None, "exchange_approval_threshold_usd": "70"}), 200)
    made(desk.issue("300.01"))
    options = made(desk.api.get("/exchanges/options", desk.employee), 200)
    assert float(options["approval_threshold_usd"]) == 70
    desk.execute("""UPDATE approvals SET approval_status = 'rejected', reviewed_by = :u,
                        reviewed_at = now(), review_notes = 'test' WHERE approval_status =
                        'pending'""", u=desk.manager.user_id)


def test_sql_alone_gets_no_further(desk):
    call = "SELECT finex_api_set_system_settings(CAST(:c AS jsonb))"
    for user, changes in (
        (None, '{"company_name_ar": "x"}'), (desk.employee, '{"company_name_ar": "x"}'),
        (desk.manager, '{"base_currency": "ILS"}'), (desk.manager, '{"company_name_ar": null}'),
        (desk.manager, "[]"), (desk.manager, None), (desk.manager, '{"receipt_paper": null}'),
        (desk.manager, '{"transfer_max_usd": "1e5"}'),
        (desk.manager, '{"transfer_approval_threshold_usd": "NaN"}'),
        (desk.manager, '{"company_email": "x"}'), (desk.manager, '{"company_logo": "<"}'),
    ):
        with desk.Session() as db, pytest.raises(DBAPIError) as error:
            if user:
                act_as(db, user.user_id)
            db.execute(text(call), {"c": changes})
        assert error.value.orig.sqlstate in ("42501", "FX400"), changes
    with desk.Session() as db:
        if db.get_bind().url.username != "postgres":
            with pytest.raises(DBAPIError, match="permission denied"):
                db.execute(text("UPDATE system_settings SET setting_value = '1'"))
    assert audit(desk) == []


def test_the_migration_down_and_up(desk, engine, app_engine):  # noqa: F811
    made(desk.patch({"company_name_ar": "x", "exchange_approval_threshold_usd": "70"}), 200)
    engine.dispose()
    app_engine.dispose()
    name = f"finex_settings_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def read(sql):
        with copy.connect() as conn:
            return [tuple(r) for r in conn.execute(text(sql))]

    functions = """SELECT p.oid::regprocedure::text, pg_get_functiondef(p.oid), proacl::text
                   FROM pg_proc p WHERE prokind = 'f' AND pronamespace IN (
                       'public'::regnamespace, 'finex_private'::regnamespace) ORDER BY 1"""
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", REVISION)
        now = read(functions)
        _alembic(url, "downgrade", PREVIOUS)
        assert dict(read("SELECT setting_key, setting_value FROM system_settings")) == {
            "base_currency": "USD", "customer_identification_threshold_usd": "5000",
            "exchange_approval_threshold_usd": "70", "transfer_approval_threshold_usd": "5000"}
        assert not [f for f in read(functions) if "transfer_max_usd" in f[1]]
        _alembic(url, "upgrade", REVISION)
        assert read(functions) == now
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
