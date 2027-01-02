"""PostgreSQL tests of the attendance API, through HTTP and real access tokens.

Uses the databases and fixtures of test_transfer_idempotency_postgres.py and
test_attendance_postgres.py. The clock of the server is the only thing replaced.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text

from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from app.services import attendance_service
from tests.test_attendance_postgres import fingerprint, staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

START = datetime(2026, 12, 20, 6, 0, tzinfo=timezone.utc)
HOUR, MINUTE = timedelta(hours=1), timedelta(minutes=1)


@pytest.fixture
def world(staff, monkeypatch):  # noqa: F811
    """[staff] with a clock, signed-in HTTP calls and a screen in the sender's branch."""
    def override_db():
        db = staff.Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    staff.now = START
    monkeypatch.setattr(attendance_service, "server_now", lambda: staff.now)
    client = TestClient(app, raise_server_exceptions=False)
    tokens = {}

    def headers(user):
        if user is None:
            return {}
        if user.user_id not in tokens:
            session = staff.owner(
                """INSERT INTO auth_sessions (user_id, expires_at)
                   VALUES (:u, now() + interval '1 day') RETURNING session_id""",
                u=user.user_id)
            # Role and branch in the token are never trusted.
            tokens[user.user_id] = create_access_token(user.user_id, "x", 0, session)
        return {"Authorization": f"Bearer {tokens[user.user_id]}"}

    def call(method, path, user, body=None, **params):
        return client.request(method, f"/api/attendance{path}", json=body, params=params,
                              headers=headers(user))

    def register(manager, name="Entrance"):
        response = call("POST", "/display-devices", manager, {"device_name": name})
        assert response.status_code == 201, response.text
        return response.json()

    def show(token):
        return client.get("/api/attendance/qr", headers={"X-Display-Token": token})

    screen = register(staff.manager)

    def code():
        return show(screen["display_token"]).json()["qr_payload"]

    def scan(user, payload=None, request=None):
        return call("POST", "/scan", user, {
            "qr_payload": payload or code(), "client_request_id": str(request or uuid4())})

    def session(user, hours=8):
        """A closed session of [hours]; the clock ends at its check-out."""
        assert scan(user).json()["event_type"] == "check_in"
        staff.now += timedelta(hours=hours)
        response = scan(user)
        assert response.json()["event_type"] == "check_out", response.text
        return response.json()["attendance"]["attendance_id"]

    def approve(record, manager, hours="8.00", **body):
        return call("PATCH", f"/{record}/approval", manager, {"approved_hours": hours, **body})

    def modify(record, manager, hours, reason="خطأ في الاعتماد الأول", seen=None):
        """Change approved hours, by default as a manager who saw the latest approval."""
        return approve(record, manager, hours, reason=reason, expected_approved_at=(
            seen or staff.row(record).approved_at).isoformat())

    def correct(record, manager, at, reason="نسي الموظف تسجيل الانصراف"):
        return call("PATCH", f"/{record}/correction", manager,
                    {"checked_out_at": at.isoformat(), "reason": reason})

    def events(user):
        return staff.scalar("SELECT count(*) FROM attendance_events WHERE user_id = :u",
                            u=user.user_id)

    def audit(record, kind):
        with staff.engine.connect() as conn:
            return conn.execute(text(
                """SELECT * FROM user_audit_events WHERE event_type = :k
                   AND (changes->>'attendance_id')::int = :a ORDER BY event_id"""),
                {"k": kind, "a": record}).all()

    staff.http, staff.headers = client, headers
    staff.engine = staff.Session.kw["bind"]
    staff.call, staff.register, staff.show, staff.code = call, register, show, code
    staff.scan, staff.session, staff.approve_http = scan, session, approve
    staff.modify = modify
    staff.correct, staff.events, staff.audit, staff.screen = correct, events, audit, screen
    yield staff
    client.close()
    app.dependency_overrides.pop(get_db, None)


def assert_refused(response, status, part=None):
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str)
    for leak in ("psycopg", "attendance_", "SELECT", "INSERT", "constraint"):
        assert leak not in detail
    if part:
        assert part in detail


def run_together(calls):
    barrier = Barrier(len(calls))

    def run(call):
        barrier.wait(timeout=10)
        return call()

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def test_scan_checks_in_then_out_and_approval_pays(world, engine):  # noqa: F811
    with engine.connect() as conn:
        financial = fingerprint(conn)
    started = world.scan(world.employee)
    assert started.status_code == 200, started.text
    body = started.json()
    assert (body["event_type"], body["replayed"]) == ("check_in", False)
    assert body["attendance"]["branch_id"] == world.manager.branch_id
    assert body["attendance"]["status"] == "open"
    status = world.call("GET", "/status", world.employee).json()
    assert status["open_session"]["attendance_id"] == body["attendance"]["attendance_id"]

    world.now += timedelta(hours=8, minutes=15)
    ended = world.scan(world.employee).json()
    assert ended["event_type"] == "check_out"
    assert ended["attendance"]["actual_hours"] == "8.25"
    assert ended["attendance"]["earned_ils"] is None
    assert world.call("GET", "/status", world.employee).json()["open_session"] is None

    record = ended["attendance"]["attendance_id"]
    approved = world.approve_http(record, world.manager, "8.25")
    assert approved.status_code == 200, approved.text
    assert approved.json()["approval_status"] == "approved"
    assert (approved.json()["hourly_wage_ils"], approved.json()["earned_ils"]) == (
        "20.00", "165.00")
    (entry,) = world.audit(record, "attendance_hours_approved")
    assert (entry.actor_user_id, entry.target_user_id, entry.branch_id) == (
        world.manager.user_id, world.employee.user_id, world.manager.branch_id)
    assert entry.changes["approved_hours"] == {"old": None, "new": "8.25"}
    with engine.connect() as conn:
        assert fingerprint(conn) == financial


def test_code_changes_every_5_seconds_and_is_accepted_for_5_more(world):
    shown = world.show(world.screen["display_token"])
    assert shown.headers["cache-control"] == "no-store"
    assert datetime.fromisoformat(shown.json()["expires_at"]) == START + timedelta(seconds=5)
    old = shown.json()["qr_payload"]
    world.now = START + timedelta(seconds=4.9)
    assert world.code() == old
    world.now = START + timedelta(seconds=5)
    assert world.code() != old
    world.now = START + timedelta(seconds=10)
    assert_refused(world.scan(world.employee, old), 409, "انتهت صلاحية")
    # A clock that is behind does not accept a code of the future either.
    ahead = world.code()
    world.now = START
    assert_refused(world.scan(world.employee, ahead), 409, "انتهت صلاحية")
    world.now = START + timedelta(seconds=9.9)
    assert world.scan(world.employee, old).status_code == 200


def test_forged_codes_are_refused(world):
    code = world.code()
    prefix, version, window, signature = code.split(":")
    for forged in (
        "x", f"{prefix}:{'a' * 43}", f"{prefix}:{version}:{window}:{'A' * 43}",
        f"{prefix}:{version}:{int(window) + 1}:{signature}", code + "\n",
        code.replace(window, window.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))),
    ):
        assert_refused(world.scan(world.employee, forged), 409, "غير صالح")
    assert world.events(world.employee) == 0


def test_every_screen_shows_one_code_that_names_no_branch(world):
    other = world.register(world.other_manager)
    first = world.show(world.screen["display_token"]).json()
    assert first == world.show(other["display_token"]).json()
    assert set(first) == {"qr_payload", "expires_at", "server_time"}


def test_only_registered_screens_get_the_code(world):
    for token in ("", "wrong", world.screen["display_token"] + "x"):
        assert_refused(world.show(token), 401)
    assert_refused(world.call("GET", "/qr", world.manager), 401)
    assert_refused(world.call("POST", "/display-devices", world.employee,
                              {"device_name": "x"}), 403)

    path = f"/display-devices/{world.screen['device_id']}/revoke"
    assert_refused(world.call("POST", path, world.other_manager), 404)
    ours = world.call("GET", "/display-devices", world.manager).json()
    assert [d["device_id"] for d in ours] == [world.screen["device_id"]]
    assert "token" not in str(ours)
    assert world.call("GET", "/display-devices", world.other_manager).json() == []

    assert world.call("POST", path, world.manager).json()["revoked_at"]
    assert_refused(world.show(world.screen["display_token"]), 401)
    stored = world.scalar("SELECT token_hash FROM attendance_display_devices"
                          " WHERE device_id = :d", d=world.screen["device_id"])
    assert stored != world.screen["display_token"]
    assert world.scalar(
        """SELECT count(*) FROM user_audit_events
           WHERE event_type LIKE 'attendance_display_%' AND actor_user_id = :u""",
        u=world.manager.user_id) == 2


def test_repeated_request_returns_the_first_answer(world):
    code, request = world.code(), uuid4()
    first = world.scan(world.employee, code, request).json()
    world.now += timedelta(minutes=10)  # the code expired and a check-out would be due
    again = world.scan(world.employee, code, request)
    assert again.status_code == 200, again.text
    assert again.json() == {**first, "replayed": True}
    assert world.events(world.employee) == 1

    # The key belongs to one employee and one code.
    assert_refused(world.scan(world.colleague, code, request), 409)
    assert_refused(world.scan(world.employee, world.code(), request), 409)
    assert world.events(world.colleague) == 0


def test_an_accepted_code_cannot_be_replayed(world):
    code = world.code()
    assert world.scan(world.employee, code).status_code == 200
    assert_refused(world.scan(world.employee, code), 409, "دقيقتين")
    world.now += timedelta(minutes=3)
    assert_refused(world.scan(world.employee, code), 409, "انتهت صلاحية")
    assert world.events(world.employee) == 1


def test_employees_share_one_code(world):
    code = world.code()
    results = run_together([lambda: world.scan(world.employee, code),
                            lambda: world.scan(world.colleague, code)])
    assert [r.json()["event_type"] for r in results] == ["check_in"] * 2


def test_two_minutes_between_scans(world):
    world.scan(world.employee)
    world.now = START + 2 * MINUTE - timedelta(seconds=1)
    assert_refused(world.scan(world.employee), 409, "دقيقتين")
    world.now = START + 2 * MINUTE
    assert world.scan(world.employee).json()["event_type"] == "check_out"
    world.now += MINUTE
    assert_refused(world.scan(world.employee), 409, "دقيقتين")


def test_concurrent_scans_record_one_event(world):
    for expected, count in (("check_in", 1), ("check_out", 2)):
        code = world.code()
        results = run_together([lambda: world.scan(world.employee, code)] * 4)
        assert sorted(r.status_code for r in results) == [200, 409, 409, 409]
        (accepted,) = [r.json() for r in results if r.status_code == 200]
        assert accepted["event_type"] == expected
        assert world.events(world.employee) == count
        world.now += HOUR


def test_concurrent_copies_of_one_request_get_one_answer(world):
    code, request = world.code(), uuid4()
    results = run_together([lambda: world.scan(world.employee, code, request)] * 4)
    assert [r.status_code for r in results] == [200] * 4
    assert sorted(r.json()["replayed"] for r in results) == [False, True, True, True]
    assert world.events(world.employee) == 1


def test_client_cannot_choose_employee_branch_or_time(world):
    for extra in ({"branch_id": world.other_manager.branch_id},
                  {"user_id": world.colleague.user_id}, {"occurred_at": START.isoformat()}):
        response = world.call("POST", "/scan", world.employee, {
            "qr_payload": world.code(), "client_request_id": str(uuid4()), **extra})
        assert response.status_code == 422
    assert_refused(world.scan(world.manager), 403)
    assert world.call("POST", "/scan", None, {}).status_code in (401, 403)


def test_employee_reads_only_own_attendance(world):
    own, other = world.session(world.employee), world.session(world.colleague)
    listed = world.call("GET", "/me", world.employee, user_id=world.colleague.user_id).json()
    assert [r["attendance_id"] for r in listed] == [own]
    assert_refused(world.call("GET", "", world.employee), 403)
    assert_refused(world.approve_http(other, world.employee), 403)
    assert_refused(world.correct(other, world.employee, world.now), 403)


def test_inactive_employee_branch_and_manager(world):
    record = world.session(world.employee)
    world.now += HOUR
    world.owner("UPDATE branches SET is_active = false WHERE branch_id = :b",
                b=world.manager.branch_id)
    # The branch's own screen goes dark too.
    assert_refused(world.show(world.screen["display_token"]), 401)
    screen = world.register(world.other_manager)
    code = world.show(screen["display_token"]).json()["qr_payload"]
    assert_refused(world.scan(world.employee, code), 409, "غير نشط")

    world.owner("UPDATE branches SET is_active = true WHERE branch_id = :b",
                b=world.manager.branch_id)
    world.owner("UPDATE users SET is_active = false WHERE user_id IN (:e, :m)",
                e=world.employee.user_id, m=world.manager.user_id)
    assert_refused(world.scan(world.employee, code), 401)
    assert_refused(world.approve_http(record, world.manager), 401)
    assert world.row(record).approved_hours is None


@pytest.fixture(params=["new branch", 8])
def two_branches(world, request):
    """The same rules in any branch; 8 is the id of a real one."""
    home = SimpleNamespace(manager=world.manager, employee=world.employee)
    if request.param == 8:
        world.owner(
            """INSERT INTO branches (branch_id, branch_name, location, phone)
               OVERRIDING SYSTEM VALUE VALUES (8, 'Branch 8', 'x', '0')
               ON CONFLICT DO NOTHING""")
        name = f"mgr-{uuid4().hex[:10]}"
        manager = world.owner(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role)
               VALUES (8, :n, :n, 'x', 'manager') RETURNING user_id""", n=name)
        home = SimpleNamespace(
            manager=SimpleNamespace(user_id=manager, branch_id=8),
            employee=world.new_employee(8))
    away = SimpleNamespace(
        manager=world.other_manager,
        employee=world.new_employee(world.other_manager.branch_id))
    return home, away


def test_managers_review_only_their_own_branch(world, two_branches):
    records = [world.session(side.employee) for side in two_branches]
    for (own, foreign), (mine, theirs) in (
        (two_branches, records),
        (two_branches[::-1], records[::-1]),
    ):
        listed = world.call("GET", "", own.manager).json()
        assert mine in [r["attendance_id"] for r in listed]
        assert {r["branch_id"] for r in listed} == {own.manager.branch_id}
        assert world.call("GET", "", own.manager, user_id=foreign.employee.user_id).json() == []
        assert_refused(world.call("GET", "", own.manager,
                                  branch_id=foreign.manager.branch_id), 403)
        for response in (world.approve_http(theirs, own.manager),
                         world.correct(theirs, own.manager, world.now),
                         world.approve_http(2**31 - 1, own.manager)):
            assert_refused(response, 404)
        assert world.row(theirs).approved_by_user_id != own.manager.user_id
        assert world.approve_http(mine, own.manager).status_code == 200


def test_manager_cannot_review_own_attendance(world):
    promoted = world.employee
    closed = world.session(promoted)
    world.now += HOUR
    world.scan(promoted)
    world.now += 17 * HOUR
    world.owner("UPDATE users SET role = 'manager' WHERE user_id = :u", u=promoted.user_id)
    assert_refused(world.approve_http(closed, promoted), 403, "سجل حضورك")
    under_review = world.call("GET", "", promoted, status="needs_review").json()
    (record,) = [r["attendance_id"] for r in under_review]
    assert_refused(world.correct(record, promoted, world.now - HOUR), 403, "سجل حضورك")
    assert world.approve_http(closed, world.manager).status_code == 200


def test_transferred_employee_leaves_the_session_to_its_branch(world):
    world.scan(world.employee)
    world.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=world.other_manager.branch_id, u=world.employee.user_id)
    world.now += 8 * HOUR
    ended = world.scan(world.employee).json()
    assert (ended["event_type"], ended["attendance"]["branch_id"]) == (
        "check_out", world.manager.branch_id)
    record = ended["attendance"]["attendance_id"]
    assert_refused(world.approve_http(record, world.other_manager), 404)
    assert world.approve_http(record, world.manager).status_code == 200
    world.now += HOUR
    assert world.scan(world.employee).json()["attendance"]["branch_id"] == (
        world.other_manager.branch_id)


def test_session_of_exactly_16_hours_can_still_be_closed(world):
    world.scan(world.employee)
    world.now += 16 * HOUR
    assert world.call("GET", "/status", world.employee).json()["open_session"]
    ended = world.scan(world.employee).json()
    assert (ended["event_type"], ended["attendance"]["actual_hours"]) == ("check_out", "16.00")


@pytest.mark.parametrize("seen_first", [False, True])
def test_forgotten_session_needs_review_and_does_not_block(world, seen_first):
    old = world.scan(world.employee).json()["attendance"]["attendance_id"]
    world.now += 16 * HOUR + timedelta(seconds=1)
    if seen_first:
        status = world.call("GET", "/status", world.employee).json()
        assert status == {
            "open_session": None, "ends_at": None, "has_session_under_review": True}
    new = world.scan(world.employee).json()
    assert (new["event_type"], new["has_session_under_review"]) == ("check_in", True)
    record = world.row(old)
    assert (record.status, record.checked_out_at) == ("needs_review", None)
    assert_refused(world.approve_http(old, world.manager), 409)
    listed = world.call("GET", "", world.manager, status="needs_review").json()
    assert [r["attendance_id"] for r in listed] == [old]


@pytest.mark.parametrize("path, reader", [
    ("/status", "employee"), ("/me", "employee"), ("", "manager")])
def test_reads_commit_only_when_a_session_became_overdue(world, path, reader):
    record = world.scan(world.employee).json()["attendance"]["attendance_id"]
    commits = []

    def count(session):
        commits.append(session)

    def read():
        commits.clear()
        assert world.call("GET", path, getattr(world, reader)).status_code == 200
        return len(commits)

    read()  # the first request of a user may also touch the sign-in session
    event.listen(world.Session, "after_commit", count)
    try:
        assert read() == 0
        world.now += 17 * HOUR
        assert read() == 1
        assert world.row(record).status == "needs_review"
        assert read() == 0
    finally:
        event.remove(world.Session, "after_commit", count)


def test_correction_is_audited_and_bounded(world):
    old = world.scan(world.employee).json()["attendance"]["attendance_id"]
    assert_refused(world.correct(old, world.manager, START + HOUR), 409, "مفتوحاً")
    world.now += 24 * HOUR
    world.scan(world.employee)
    world.now += HOUR
    for at in (START, START - HOUR, world.now + MINUTE):
        assert_refused(world.correct(old, world.manager, at), 409)
    assert_refused(world.correct(old, world.manager, START + 24 * HOUR + MINUTE), 409, "يتداخل")
    assert world.correct(old, world.manager, START + HOUR, reason="   ").status_code == 422
    assert world.audit(old, "attendance_time_corrected") == []

    # 16:30 in Hebron is 14:30 UTC.
    at = datetime(2026, 12, 20, 16, 30, tzinfo=attendance_service.ATTENDANCE_TIMEZONE)
    fixed = world.correct(old, world.manager, at)
    assert fixed.status_code == 200, fixed.text
    assert (fixed.json()["status"], fixed.json()["actual_hours"]) == ("closed", "8.50")
    (entry,) = world.audit(old, "attendance_time_corrected")
    assert (entry.actor_user_id, entry.target_user_id) == (
        world.manager.user_id, world.employee.user_id)
    assert entry.created_at is not None
    assert entry.changes == {
        "attendance_id": old,
        "checked_in_at": {"old": START.isoformat(), "new": START.isoformat()},
        "checked_out_at": {"old": None, "new": "2026-12-20T14:30:00+00:00"},
        "actual_hours": {"old": None, "new": "8.50"},
        "status": {"old": "needs_review", "new": "closed"},
        "reason": "نسي الموظف تسجيل الانصراف",
    }
    assert_refused(world.correct(old, world.manager, at), 409, "مطابقة")
    assert world.approve_http(old, world.manager, "8.50").json()["earned_ils"] == "170.00"


def test_approved_hours_cannot_exceed_recorded_hours(world):
    record = world.session(world.employee, hours=8)
    assert_refused(world.approve_http(record, world.manager, "8.01"), 409, "تتجاوز")
    assert world.approve_http(record, world.manager, "8.00").status_code == 200
    changed = world.modify(record, world.manager, "7.50")
    assert changed.json()["earned_ils"] == "150.00"
    assert_refused(world.modify(record, world.manager, "9.00"), 409, "تتجاوز")
    for kind, change in (("approved", {"old": None, "new": "8.00"}),
                         ("modified", {"old": "8.00", "new": "7.50"})):
        (entry,) = world.audit(record, f"attendance_hours_{kind}")
        assert entry.changes["approved_hours"] == change


def test_approval_without_a_wage_is_a_business_error(world):
    world.owner("DELETE FROM user_wage_history WHERE user_id = :u", u=world.employee.user_id)
    record = world.session(world.employee)
    assert_refused(world.approve_http(record, world.manager), 409, "أجر")


def test_dates_are_days_in_hebron(world):
    # 23:30 UTC on the 20th is 01:30 on the 21st in Hebron.
    world.now = datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc)
    record = world.session(world.employee)

    def on(day):
        found = world.call("GET", "/me", world.employee, **{"from": day, "to": day}).json()
        return [r["attendance_id"] for r in found]

    assert on("2026-12-21") == [record]
    assert on("2026-12-20") == []
    assert world.call("GET", "/me", world.employee, **{
        "from": "2026-12-22", "to": "2026-12-21"}).status_code == 422
