"""PostgreSQL tests of migration c2e8a6d4f917: the closing time of a branch ends the open
sessions, and the payroll report. The day starts at 08:00 in Hebron (START)."""

from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from tests.test_attendance_api_postgres import HOUR, MINUTE, START, world  # noqa: F401
from tests.test_attendance_postgres import _alembic, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

D = Decimal
REVISION, PREVIOUS = "c2e8a6d4f917", "b9d5f7a3e821"


@pytest.fixture
def office(world):  # noqa: F811
    """[world]: the manager's branch, and [payroll] of December 2026 as the manager reads it."""
    def close_at(at, user=None):
        return world.call("PUT", "/closing-time", user or world.manager, {"closes_at": at})

    def payroll(user=None, year=2026, month=12):
        params = {"year": year, **({"month": month} if month else {})}
        response = world.http.get("/api/reports/payroll", params=params,
                                    headers=world.headers(user or world.manager))
        assert response.status_code == 200, response.text
        return response.json()

    def mine(user=None, **period):
        """The line of the employee."""
        who = (user or world.employee).user_id
        return next(e for e in payroll(**period)["employees"] if e["user_id"] == who)

    world.close_at, world.payroll, world.mine = close_at, payroll, mine
    return world


def wage(office, user=None):
    """In force at START: the one that the sessions of this day are paid with."""
    return office.scalar(
        """SELECT new_wage_ils FROM user_wage_history WHERE user_id = :u AND effective_at <= :at
           ORDER BY effective_at DESC, history_id DESC LIMIT 1""",
        u=(user or office.employee).user_id, at=START)


def test_an_open_session_ends_at_the_closing_time(office):
    assert office.close_at("16:30").json() == {"closes_at": "16:30:00"}
    assert office.call("GET", "/closing-time", office.manager).json() == {
        "closes_at": "16:30:00"}
    office.scan(office.employee)
    end = START + timedelta(hours=8, minutes=30)
    status = office.call("GET", "/status", office.employee).json()
    assert status["ends_at"].startswith(end.strftime("%Y-%m-%dT%H:%M"))
    office.now = end - MINUTE
    assert office.call("GET", "/status", office.employee).json()["open_session"]
    office.now = end + 5 * HOUR
    status = office.call("GET", "/status", office.employee).json()
    assert (status["open_session"], status["ends_at"]) == (None, None)
    (record,) = office.call("GET", "/me", office.employee).json()
    assert (record["status"], record["actual_hours"]) == ("closed", "8.50")
    assert office.events(office.employee) == 1
    # The manager still approves it, and the next morning starts a new session.
    assert office.approve_http(record["attendance_id"], office.manager, "8.50").status_code == 200
    office.now = START + 24 * HOUR
    assert office.scan(office.employee).json()["event_type"] == "check_in"


def test_a_late_scan_is_a_check_out_without_more_hours(office):
    office.close_at("16:00")
    office.scan(office.employee)
    office.now = START + 8 * HOUR + 20 * MINUTE
    # Somebody has looked before, so the session is closed already.
    office.call("GET", "", office.manager)
    late = office.scan(office.employee).json()
    assert late["event_type"] == "check_out"
    assert late["attendance"]["actual_hours"] == "8.00"
    office.now += 3 * MINUTE
    assert office.scan(office.employee).json()["event_type"] == "check_in"


def test_who_leaves_earlier_has_the_hours_until_then(office):
    office.close_at("16:00")
    office.session(office.employee, hours=5)
    office.now = START + 12 * HOUR
    assert office.mine()["pending_hours"] == "5.00"


def test_a_closing_time_after_midnight(office):
    office.close_at("01:00")
    office.now = START + 10 * HOUR
    office.scan(office.employee)
    office.now += 9 * HOUR
    assert office.mine()["pending_hours"] == "7.00"


def test_who_comes_after_the_closing_time_is_reviewed(office):
    office.close_at("16:00")
    office.now = START + 9 * HOUR
    office.scan(office.employee)
    status = office.call("GET", "/status", office.employee).json()
    assert status["open_session"] and status["ends_at"] is None
    office.now += 23 * HOUR
    line = office.mine()
    assert (line["under_review"], line["total_pay"]) == (1, "0.00")


def test_without_a_closing_time_nothing_ends_by_itself(office):
    office.close_at("16:00")
    assert office.close_at(None).json() == {"closes_at": None}
    office.scan(office.employee)
    office.now = START + 10 * HOUR
    status = office.call("GET", "/status", office.employee).json()
    assert status["open_session"] and status["ends_at"] is None


def test_only_managers_and_only_their_branch(office, engine, app_engine):  # noqa: F811
    assert office.close_at("16:00", office.employee).status_code == 403
    assert office.call("GET", "/closing-time", office.employee).status_code == 403
    for bad in ("25:00", "16:00:30", "x"):
        assert office.close_at(bad).status_code == 422
    office.close_at("15:00", office.other_manager)
    assert office.call("GET", "/closing-time", office.manager).json() == {"closes_at": None}
    response = office.http.get("/api/reports/payroll", params={"year": 2026},
                                 headers=office.headers(office.employee))
    assert response.status_code == 403
    for statement in ("DELETE FROM attendance_closing_times",
                      "SELECT finex_api_set_closing_time('12:00')"):
        with pytest.raises(DBAPIError) as refused, app_engine.begin() as conn:
            conn.execute(text(statement))
        assert refused.value.orig.sqlstate == "42501"
    with engine.connect() as conn:
        (log,) = conn.execute(text(
            "SELECT new_values FROM audit_logs WHERE action = 'SET_ATTENDANCE_CLOSING_TIME'"
            " AND user_id = :u"), {"u": office.other_manager.user_id}).scalars().all()
    assert log == {"closes_at": "15:00:00"}


def test_the_payroll(office):
    rate = wage(office)
    first = office.session(office.employee)          # 8 hours, approved as 7.50
    office.approve_http(first, office.manager, "7.50")
    office.now = START + 24 * HOUR
    office.session(office.employee, hours=6)         # not approved yet
    office.now = START + 48 * HOUR
    office.scan(office.employee)
    office.now += 90 * MINUTE                        # still working
    line = office.mine()
    assert (line["sessions"], line["is_working"]) == (3, True)
    assert (line["approved_hours"], line["pending_hours"]) == ("7.50", "7.50")
    assert D(line["approved_pay"]) == D(line["pending_pay"]) == rate * D("7.5")
    assert D(line["total_pay"]) == rate * 15
    shown = office.payroll()
    assert D(shown["total_pay"]) == sum(D(e["total_pay"]) for e in shown["employees"])
    # The year has it too; another month or another branch does not.
    assert office.mine(month=None)["total_pay"] == line["total_pay"]
    assert office.mine(month=11)["sessions"] == 0
    others = office.payroll(office.other_manager)["employees"]
    assert office.employee.user_id not in [e["user_id"] for e in others]


def test_a_new_wage_holds_from_its_day(office):
    old = wage(office)
    office.session(office.employee, hours=2)
    office.owner("""INSERT INTO user_wage_history (user_id, old_wage_ils, new_wage_ils,
                        changed_by_user_id, effective_at) VALUES (:u, :o, :n, :m, :at)""",
                 u=office.employee.user_id, o=old, n=old + 10, m=office.manager.user_id,
                 at=START + 12 * HOUR)
    office.now = START + 24 * HOUR
    office.session(office.employee, hours=2)
    assert D(office.mine()["total_pay"]) == old * 2 + (old + 10) * 2


def test_what_is_not_in_the_sums_is_counted(office):
    office.scan(office.employee)
    office.now = START + 20 * HOUR
    line = office.mine()
    assert (line["under_review"], line["pending_hours"], line["total_pay"]) == (
        1, "0.00", "0.00")


def test_the_migration_down_and_up(office, engine, app_engine):  # noqa: F811
    office.close_at("16:00")
    engine.dispose()
    app_engine.dispose()
    name = f"finex_closing_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def exists():
        with copy.connect() as conn:
            return conn.execute(text(
                "SELECT to_regclass('attendance_closing_times') IS NOT NULL,"
                " to_regprocedure('finex_api_set_closing_time(time)') IS NOT NULL")).one()

    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", PREVIOUS)
        assert tuple(exists()) == (False, False)
        _alembic(url, "upgrade", REVISION)
        assert tuple(exists()) == (True, True)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
