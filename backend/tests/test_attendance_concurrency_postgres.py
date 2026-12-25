"""PostgreSQL tests of attendance requests that meet: no deadlock, no lost data.

The overlap is forced, not left to luck. In [overtake] the second request starts while
the first one holds the lock of the employee, and must be seen waiting in PostgreSQL. In
[hold_both] two requests go on only when both passed the same kind of statement, normally
their first lock, or one of them is seen waiting for the other.
"""

import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event

import pytest
from sqlalchemy import event, text

from tests.test_attendance_api_postgres import (  # noqa: F401
    HOUR,
    START,
    assert_refused,
    world,
)
from tests.test_attendance_corrections_postgres import (
    END,
    assert_consistent,
    correct,
    corrections,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

EMPLOYEE_LOCK = re.compile(r"FROM users\s.*FOR (NO KEY )?UPDATE", re.DOTALL)
FIRST_LOCK = re.compile(
    r"FROM (users|branches|auth_sessions)\s.*FOR (NO KEY )?UPDATE", re.DOTALL)


@pytest.fixture(autouse=True)
def sqlstates(app_engine):  # noqa: F811
    """Every error PostgreSQL gave the API. A deadlock fails the test, even if handled."""
    seen = Counter()

    def count(context):
        seen[getattr(context.original_exception, "sqlstate", None)] += 1

    event.listen(app_engine, "handle_error", count)
    yield seen
    event.remove(app_engine, "handle_error", count)
    assert "40P01" not in seen


def wait_for_blocked(engine, met=lambda: False):  # noqa: F811
    """Whether a session of this database starts waiting for a lock, or [met] is true."""
    deadline = time.monotonic() + 5
    with engine.connect() as conn:
        while time.monotonic() < deadline:
            if met() or conn.scalar(text(
                """SELECT count(*) FROM pg_stat_activity
                   WHERE datname = current_database() AND wait_event_type = 'Lock'""")):
                return True
            conn.rollback()  # a transaction keeps seeing the activity it saw first
            time.sleep(0.01)
    return False


@pytest.fixture
def overtake(app_engine, engine):  # noqa: F811
    def run(first, second, after=EMPLOYEE_LOCK):
        locked, blocked = Event(), []

        def hold(conn, cursor, statement, *_):
            if not locked.is_set() and after.search(statement):
                locked.set()
                blocked.append(wait_for_blocked(engine))

        event.listen(app_engine, "after_cursor_execute", hold)
        try:
            with ThreadPoolExecutor(2) as pool:
                one = pool.submit(first)
                assert locked.wait(timeout=10)
                two = pool.submit(second)
                results = one.result(timeout=30), two.result(timeout=30)
        finally:
            event.remove(app_engine, "after_cursor_execute", hold)
        assert blocked == [True]
        return results

    return run


@pytest.fixture
def hold_both(app_engine, engine):  # noqa: F811
    def run(first, second, after=FIRST_LOCK):
        holding, met = set(), []

        def hold(conn, cursor, statement, *_):
            if after.search(statement) and id(conn.connection) not in holding:
                holding.add(id(conn.connection))
                met.append(wait_for_blocked(engine, lambda: len(holding) >= 2))

        event.listen(app_engine, "after_cursor_execute", hold)
        try:
            with ThreadPoolExecutor(2) as pool:
                one, two = pool.submit(first), pool.submit(second)
                results = one.result(timeout=30), two.result(timeout=30)
        finally:
            event.remove(app_engine, "after_cursor_execute", hold)
        assert met[0]
        return results

    return run


def promote(world, user):  # noqa: F811
    world.owner("UPDATE users SET role = 'manager' WHERE user_id = :u", u=user.user_id)
    world.headers(user)  # signed in before the race, not during it
    return user


def second_manager(world):  # noqa: F811
    return promote(world, world.new_employee(world.manager.branch_id))


def approvals(world, record):  # noqa: F811
    return world.audit(record, "attendance_hours_approved")


def assert_saved(world, user, scans, records):  # noqa: F811
    """No scan or session was lost or written twice."""
    assert world.events(user) == scans
    assert world.scalar("SELECT count(*) FROM attendance_records WHERE user_id = :u",
                        u=user.user_id) == records
    assert_consistent(world, user)


def two_sessions(world):  # noqa: F811
    first = world.session(world.employee)            # 0-8
    world.now += 4 * HOUR
    return first, world.session(world.employee, hours=4)  # 12-16


@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("end, start, expected", [
    (9, 11, [200, 200]),    # both fit
    (11, 9, [200, 409]),    # they would overlap: whoever comes second is refused
])
def test_two_managers_correct_two_sessions_of_one_employee(
    world, overtake, end, start, expected, swap  # noqa: F811
):
    first, second = two_sessions(world)
    other = second_manager(world)
    calls = [
        (first, lambda: correct(world, first, world.manager, end=START + end * HOUR)),
        (second, lambda: correct(world, second, other, start=START + start * HOUR)),
    ]
    if swap:
        calls.reverse()
    results = overtake(calls[0][1], calls[1][1])
    assert [r.status_code for r in results] == expected, [r.text for r in results]
    for (record, _), result in zip(calls, results, strict=True):
        assert len(corrections(world, record)) == (result.status_code == 200)
    if expected[1] == 409:
        assert_refused(results[1], 409, "يتداخل")
    assert_saved(world, world.employee, scans=4, records=2)


def test_two_managers_approve_two_sessions_of_one_employee(world, overtake):  # noqa: F811
    first, second = two_sessions(world)
    other = second_manager(world)
    results = overtake(lambda: world.approve_http(first, world.manager, "8.00"),
                       lambda: world.approve_http(second, other, "4.00"))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    for record, manager, pay in ((first, world.manager, "160.00"), (second, other, "80.00")):
        row = world.row(record)
        assert (row.approved_by_user_id, row.pay_amount) == (manager.user_id, Decimal(pay))
        (entry,) = approvals(world, record)
        assert entry.actor_user_id == manager.user_id
    assert_saved(world, world.employee, scans=4, records=2)


@pytest.mark.parametrize("scan_first", [False, True])
@pytest.mark.parametrize("kind, end, expected", [
    ("check_in", 8.5, 200),
    ("check_out", 8.5, 200),
    ("check_out", 9.5, 409),    # into the session that is being closed
])
def test_correction_meets_a_scan(
    world, overtake, kind, end, expected, scan_first  # noqa: F811
):
    record = world.session(world.employee)           # 0-8
    world.now += HOUR
    if kind == "check_out":
        world.scan(world.employee)                   # 9-
        world.now += HOUR
    code = world.code()
    calls = [lambda: correct(world, record, world.manager, end=START + end * HOUR),
             lambda: world.scan(world.employee, code)]
    if scan_first:
        scanned, corrected = overtake(calls[1], calls[0])
    else:
        corrected, scanned = overtake(*calls)
    assert scanned.status_code == 200, scanned.text
    assert (scanned.json()["event_type"], scanned.json()["replayed"]) == (kind, False)
    assert corrected.status_code == expected, corrected.text
    if expected == 409:
        assert_refused(corrected, 409, "يتداخل")
    assert len(corrections(world, record)) == (expected == 200)
    assert world.row(record).checked_out_at == (
        START + end * HOUR if expected == 200 else END)
    assert_saved(world, world.employee, scans=3 if kind == "check_in" else 4, records=2)


@pytest.mark.parametrize("approval_first", [False, True])
def test_correction_meets_an_approval(world, overtake, approval_first):  # noqa: F811
    record = world.session(world.employee)
    other = second_manager(world)
    calls = [lambda: correct(world, record, world.manager, end=END - 4 * HOUR),
             lambda: world.approve_http(record, other, "8.00")]
    accepted, refused = overtake(*(calls[::-1] if approval_first else calls))
    assert accepted.status_code == 200, accepted.text
    assert_refused(refused, 409, "اعتماد" if approval_first else "تتجاوز")
    row = world.row(record)
    if approval_first:
        assert (row.actual_hours, row.pay_amount) == (Decimal("8.00"), Decimal("160.00"))
    else:
        assert (row.actual_hours, row.approved_hours) == (Decimal("4.00"), None)
    assert len(corrections(world, record)) == (not approval_first)
    assert len(approvals(world, record)) == approval_first
    assert_saved(world, world.employee, scans=2, records=1)


@pytest.mark.parametrize("operations", [
    ("correct", "correct"), ("approve", "approve"), ("correct", "approve"),
    ("correct", "edit"), ("approve", "edit"),
])
def test_managers_who_review_each_other_do_not_deadlock(
    world, hold_both, operations  # noqa: F811
):
    """Each request locks the other manager as its employee and then refers to its own
    manager in the audit event. With FOR UPDATE this was a certain deadlock."""
    people = [world.employee, world.colleague]
    records = []
    for person in people:
        world.now = START
        records.append(world.session(person))
    for person in people:
        promote(world, person)

    def request(operation, actor, target, record):
        if operation == "correct":
            return correct(world, record, actor, end=END - HOUR)
        if operation == "approve":
            return world.approve_http(record, actor, "8.00")
        return world.http.patch(f"/api/users/{target.user_id}", json={"address": "Hebron"},
                                headers=world.headers(actor))

    results = hold_both(
        lambda: request(operations[0], people[0], people[1], records[1]),
        lambda: request(operations[1], people[1], people[0], records[0]))
    assert [r.status_code for r in results] == [200, 200], [r.text for r in results]
    for operation, actor, target, record in zip(
        operations, people, people[::-1], records[::-1], strict=True
    ):
        done = {"correct": len(corrections(world, record)),
                "approve": len(approvals(world, record))}
        assert done == {name: int(name == operation) for name in done}
        assert world.row(record).approved_by_user_id == (
            actor.user_id if operation == "approve" else None)
        assert_saved(world, target, scans=2, records=1)


def test_deadlock_with_a_foreign_transaction_is_a_conflict(
    world, engine, sqlstates  # noqa: F811
):
    """Direct SQL that locks the record before the employee. The API is made the victim."""
    record = world.session(world.employee)
    before = world.row(record)
    with ThreadPoolExecutor(1) as pool, engine.connect() as conn, conn.begin():
        conn.execute(text("SET LOCAL deadlock_timeout = '20s'"))
        conn.execute(text("SELECT 1 FROM attendance_records WHERE attendance_id = :a"
                          " FOR UPDATE"), {"a": record})
        request = pool.submit(correct, world, record, world.manager, end=END - HOUR)
        assert wait_for_blocked(engine)
        conn.execute(text("SELECT 1 FROM users WHERE user_id = :u FOR UPDATE"),
                     {"u": world.employee.user_id})
        assert_refused(request.result(timeout=10), 409, "حاول مجدداً")
    assert sqlstates.pop("40P01") == 1
    assert world.row(record) == before and corrections(world, record) == []
