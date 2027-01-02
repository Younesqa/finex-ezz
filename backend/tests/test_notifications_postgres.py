"""PostgreSQL tests of the notifications (migration b7e2d9f4c581): who gets one for which
event, who sees it, its read state, and what the login of the API can do with SQL alone.
"""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.services import password_reset_service
from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    second_manager,
    sqlstates,
)
from tests.test_attendance_postgres import START, _alembic, staff  # noqa: F401
from tests.test_attendance_security_postgres import attacker  # noqa: F401
from tests.test_payout_authorizations_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import decide, request_move

PATH = "/api/notifications"


@pytest.fixture(autouse=True)
def many_requests(monkeypatch):
    """All tests ask for password resets from one address."""
    monkeypatch.setattr(password_reset_service, "is_rate_limited", lambda *_, **__: False)


def call(world, actor, method="GET", path="", body=None, **params):  # noqa: F811
    return world.http.request(method, PATH + path, json=body, params=params,
                              headers=world.headers(actor))


def inbox(world, actor, **params):  # noqa: F811
    response = call(world, actor, **params)
    assert response.status_code == 200, response.text
    return response.json()


def kinds(world, actor):  # noqa: F811
    return [item["notification_type"] for item in inbox(world, actor)["items"]]


def unread(world, actor):  # noqa: F811
    response = call(world, actor, path="/unread-count")
    assert response.status_code == 200, response.text
    return response.json()["unread_count"]


def stored(world, kind, action):  # noqa: F811
    """The recipients, whatever the API shows."""
    return world.scalar(
        """SELECT coalesce(array_agg(user_id ORDER BY user_id), '{}') FROM notifications
           WHERE notification_type = :k AND action_id = :a""", k=kind, a=action)


def ask_reset(world, user):  # noqa: F811
    name = world.scalar("SELECT username FROM users WHERE user_id = :u", u=user.user_id)
    response = world.http.post("/auth/password-reset-requests", json={"username": name})
    assert response.status_code == 202, response.text
    return world.scalar("SELECT max(request_id) FROM password_reset_requests"
                        " WHERE user_id = :u", u=user.user_id)


# Who is told what


def test_a_payout_request_and_its_decision(desk):  # noqa: F811
    world = desk.world  # noqa: F811
    others = (desk.a.manager, desk.a.clerk, desk.b.clerk, desk.c.clerk, desk.c.manager,
              desk.d.manager)
    authorization = desk.requested()
    (item,) = inbox(world, desk.b.manager)["items"]
    assert (item["notification_type"], item["action_type"], item["action_id"],
            item["is_read"], item["read_at"]) == (
        "payout_request", "payout_authorization", authorization, False, None)
    assert item["created_at"]
    assert stored(world, "payout_request", authorization) == [desk.b.manager.user_id]
    assert all(kinds(world, other) == [] for other in others)

    # Another employee of C may follow the request, but did not ask.
    assert desk.reject(desk.b.manager, authorization, "الوثيقة ناقصة").status_code == 200
    (item,) = inbox(world, desk.c.clerk)["items"]
    assert item["notification_type"] == "payout_decision"
    assert "رُفض" in item["title"] and "الوثيقة ناقصة" not in item["message"]
    approved = desk.approved()
    assert inbox(world, desk.c.clerk)["items"][0]["title"].startswith("تمت الموافقة")
    assert stored(world, "payout_decision", approved) == [desk.c.clerk.user_id]
    assert kinds(world, desk.c.manager) == []

    # Neither the payout nor the end of an approval writes one.
    count = world.scalar("SELECT count(*) FROM notifications")
    assert desk.pay(desk.c.clerk).status_code == 200
    assert desk.row(approved).status == "used"
    assert world.scalar("SELECT count(*) FROM notifications") == count


def test_a_refused_request_tells_nobody(desk):  # noqa: F811
    desk.requested()
    count = desk.world.scalar("SELECT count(*) FROM notifications")
    assert desk.ask(desk.c.clerk).status_code == 409
    assert desk.world.scalar("SELECT count(*) FROM notifications") == count


@pytest.mark.parametrize("decision", ("approve", "reject", "cancel"))
def test_the_result_of_an_employee_transfer(world, decision):  # noqa: F811
    a, b, employee = world.manager, world.other_manager, world.employee
    for who in (a, b, employee):
        world.headers(who)
    asked = request_move(world, a, employee)
    assert asked.status_code == 201, asked.text
    request = asked.json()["request_id"]
    assert stored(world, "employee_transfer_result", request) == []
    assert stored(world, "employee_transfer_request", request) == [b.user_id]
    assert decide(world, a if decision == "cancel" else b, request, decision
                  ).status_code == 200
    told = b if decision == "cancel" else a
    assert stored(world, "employee_transfer_result", request) == sorted(
        [employee.user_id, told.user_id])
    # The employee reads it in the branch where they are now.
    for who in (told, employee):
        item = inbox(world, who)["items"][0]    # the newest
        assert (item["notification_type"], item["action_type"], item["action_id"]) == (
            "employee_transfer_result", "employee_transfer", request)


def test_a_new_employee_transfer_request_tells_the_receiving_managers(world):  # noqa: F811
    asked = request_move(world, world.manager, world.employee)
    request = asked.json()["request_id"]
    (item,) = inbox(world, world.other_manager)["items"]
    assert (item["notification_type"], item["title"], item["action_type"], item["action_id"],
            item["is_read"]) == ("employee_transfer_request", "طلب نقل موظف إلى فرعك",
                                 "employee_transfer", request, False)
    assert kinds(world, world.manager) == kinds(world, world.employee) == []
    # A refused second request tells nobody.
    assert request_move(world, world.manager, world.employee).status_code == 409
    assert unread(world, world.other_manager) == 1


def test_attendance_is_reviewed_and_decided(world):  # noqa: F811
    colleague = second_manager(world)
    record = world.scan(world.employee).json()["attendance"]["attendance_id"]
    assert unread(world, world.manager) == 0
    world.now += timedelta(hours=17)
    # Asking for the count is enough; nobody has to open the attendance.
    assert unread(world, world.manager) == 1
    assert unread(world, world.manager) == 1
    assert kinds(world, colleague) == ["attendance_review"]
    assert kinds(world, world.other_manager) == kinds(world, world.employee) == []
    assert stored(world, "attendance_review", record) == sorted(
        [world.manager.user_id, colleague.user_id])

    assert world.correct(record, world.manager, START + timedelta(hours=8)
                         ).status_code == 200
    assert world.approve_http(record, world.manager, "8.00").status_code == 200
    assert world.modify(record, world.manager, "7.50").status_code == 200
    items = inbox(world, world.employee)["items"]
    assert [i["notification_type"] for i in items] == ["attendance_decision"] * 3
    assert ["عُدّلت", "اعتُمدت", "صُحّحت"] == [i["title"].split()[0] for i in items]
    assert all((i["action_type"], i["action_id"]) == ("attendance", record) for i in items)
    assert unread(world, world.manager) == 1


def test_an_ordinary_day_tells_nobody(world):  # noqa: F811
    record = world.session(world.employee)
    assert world.scalar("""SELECT count(*) FROM notifications
                           WHERE action_type = 'attendance' AND action_id = :a""",
                        a=record) == 0


def test_a_password_reset_request(world):  # noqa: F811
    request = ask_reset(world, world.employee)
    assert ask_reset(world, world.employee) == request    # still the same request
    assert stored(world, "password_reset_request", request) == [world.manager.user_id]
    (item,) = inbox(world, world.manager)["items"]
    assert (item["action_type"], item["action_id"]) == ("password_reset_request", request)
    assert kinds(world, world.other_manager) == kinds(world, world.employee) == []
    # An unknown name gets the same answer and tells nobody.
    count = world.scalar("SELECT count(*) FROM notifications")
    assert world.http.post("/auth/password-reset-requests",
                           json={"username": uuid4().hex}).status_code == 202
    assert world.scalar("SELECT count(*) FROM notifications") == count


LEAKS = ("أحمد محمود الخطيب", "0599123456", "٠٥٩٩١٢٣٤٥٦", "987654321", "AB12345", "5000 USD")


def texts(world):  # noqa: F811
    """Every title and message that is stored, for whomever."""
    return world.scalar("SELECT string_agg(title || ' ' || message, E'\n') FROM notifications")


def test_a_reason_is_never_stored_in_a_notification(desk):  # noqa: F811
    world = desk.world  # noqa: F811
    for leak in LEAKS:
        written = f"المستفيد {leak} في مدينتنا"
        asked = desk.ask(desk.c.clerk, reason=written)
        assert asked.status_code == 201, asked.text
        authorization = asked.json()["authorization_id"]
        assert desk.reject(desk.b.manager, authorization, written).status_code == 200
        for who in (desk.b.manager, desk.c.clerk):
            assert inbox(world, who)["items"][0]["action_id"] == authorization
        assert leak not in texts(world) and "المستفيد" not in texts(world)
        # The request and its audit events keep it, for who may read them.
        row = desk.row(authorization)
        assert row.reason == row.decision_reason == written
        assert {e.reason for e in desk.events(authorization)} == {written}
        seen = desk.call(desk.b.manager, "GET",
                         f"/api/payout-authorizations/{authorization}").json()
        assert seen["reason"] == seen["decision_reason"] == written


def test_the_texts_name_nobody_and_no_number(desk):  # noqa: F811
    """All kinds of events, against the names and numbers of their records."""
    world = desk.world  # noqa: F811
    desk.approved()
    ask_reset(world, world.employee)
    for decision in ("cancel", "approve"):
        request = request_move(world, world.manager, world.employee).json()["request_id"]
        actor = world.manager if decision == "cancel" else world.other_manager
        assert decide(world, actor, request, decision).status_code == 200
    worker = world.new_employee(world.manager.branch_id)
    record = world.scan(worker).json()["attendance"]["attendance_id"]
    world.now += timedelta(hours=17)
    assert unread(world, world.manager) > 0
    world.correct(record, world.manager, START + timedelta(hours=8))
    world.approve_http(record, world.manager, "8.00")
    world.modify(record, world.manager, "7.50")
    # The cashboxes of [desk] were filled, and a deposit names its amount (a8c4e6d2f719).
    others = "FROM notifications WHERE notification_type <> 'cashbox_deposit'"
    assert world.scalar(f"SELECT count(DISTINCT notification_type) {others}") == 7
    fixed = world.scalar(f"SELECT string_agg(title || ' ' || message, E'\n') {others}")
    assert not any(c.isdigit() for c in fixed)
    every = texts(world)
    names = world.scalar("""SELECT array_agg(n) FROM (
        SELECT full_name FROM users UNION SELECT username FROM users
        UNION SELECT branch_name FROM branches UNION SELECT full_name_ar FROM customers
        UNION SELECT full_name_ar FROM beneficiaries
        UNION SELECT transfer_reference FROM transactions) x (n) WHERE n IS NOT NULL""")
    assert not [name for name in names if name in every]


def test_no_trigger_can_store_a_text_of_its_own(world, engine):  # noqa: F811
    with engine.connect() as conn:
        with pytest.raises(DBAPIError, match="No notification text named"):
            conn.execute(text("""SELECT finex_private.add_notifications(ARRAY[:u], false,
                'payout_request', 'x', 'أحمد محمود', 'x', 1)"""), {"u": world.manager.user_id})


def test_the_migration_replaces_old_texts(desk, engine, app_engine):  # noqa: F811
    """On a copy: notifications of the previous version, up, down and up again."""
    world, secret = desk.world, "المستفيد أحمد محمود 0599123456"
    # Without connections, so that the database can be copied.
    engine.dispose()
    app_engine.dispose()
    name = f"finex_texts_test_{uuid4().hex[:8]}"
    url = engine.url.set(database=name)
    admin = create_engine(engine.url.set(database="postgres"), poolclass=NullPool,
                          isolation_level="AUTOCOMMIT")
    copy = create_engine(url, poolclass=NullPool)

    def owner(sql, **params):
        with copy.begin() as conn:
            conn.execute(text("SET LOCAL session_replication_role = replica"))
            result = conn.execute(text(sql), params)
            return result.all() if result.returns_rows else None

    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE {name} TEMPLATE "{engine.url.database}"'))
    try:
        _alembic(url, "downgrade", "b7e2d9f4c581")
        owner("DELETE FROM notifications")
        kinds_and_keys = [
            ("payout_request", "payout_request:1"), ("payout_decision", "payout_decision:1:approved"),
            ("payout_decision", "payout_decision:2:rejected"),
            ("employee_transfer_result", "employee_transfer:1:cancelled"),
            ("employee_transfer_result", "employee_transfer:2:invalid"),
            ("attendance_review", "attendance_review:1"),
            ("attendance_decision", "attendance_times:1:9"),
            ("attendance_decision", "attendance_hours:1:9"),
            ("password_reset_request", "password_reset_request:1")]
        for kind, key in kinds_and_keys:
            owner("""INSERT INTO notifications (user_id, branch_id, notification_type, event_key,
                         title, message, action_type, action_id, is_read, read_at)
                     VALUES (:u, :b, :k, :e, 'قديم', :m, 'x', 1, true, now())""",
                  u=world.manager.user_id, b=world.manager.branch_id, k=kind, e=key, m=secret)
        owner("""INSERT INTO notifications (user_id, branch_id, event_key, title, message)
                 VALUES (:u, :b, 'earlier:1', 'عام', 'نص عام')""",
              u=world.manager.user_id, b=world.manager.branch_id)
        kept = """SELECT notification_id, user_id, branch_id, event_key, action_type, action_id,
                         is_read, read_at, created_at FROM notifications ORDER BY 1"""
        records = [f"SELECT md5(string_agg(t::text, '|' ORDER BY t::text)) FROM {table} t"
                   for table in ("payout_authorizations", "payout_authorization_events",
                                 "user_audit_events", "auth_audit_events", "transactions",
                                 "cashboxes", "journal_entry_lines")]
        before, history = owner(kept), [owner(sql) for sql in records]
        for step in (("upgrade", "c3d9e5a7f148"), ("downgrade", "b7e2d9f4c581"),
                     ("upgrade", "c3d9e5a7f148")):
            _alembic(url, *step)
            rows = owner("SELECT event_key, title, message FROM notifications")
            assert not [r for r in rows if "أحمد" in r.message or "0599" in r.message]
            assert ("earlier:1", "عام", "نص عام") in [tuple(r) for r in rows]
            assert owner(kept) == before and [owner(sql) for sql in records] == history
        shown = {r.event_key: r.title for r in rows}
        assert shown["payout_decision:2:rejected"] == "رُفض طلب صرف الحوالة"
        assert shown["employee_transfer:1:cancelled"] == "أُلغي طلب النقل"
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))


# Whose they are


def test_nobody_reaches_the_notification_of_another(world):  # noqa: F811
    ask_reset(world, world.employee)
    colleague = second_manager(world)
    (item,) = inbox(world, world.manager)["items"]
    path = f"/{item['notification_id']}"
    for other in (world.employee, world.other_manager, colleague):
        assert inbox(world, other) == {"items": [], "has_more": False, "unread_count": 0}
        assert call(world, other, "PATCH", path, {"is_read": True}).status_code == 404
        assert call(world, other, "POST", "/read-all",
                    {"up_to_id": item["notification_id"]}).status_code == 200
    assert unread(world, world.manager) == 1
    for method, suffix, body in (("GET", "", None), ("GET", "/unread-count", None),
                                 ("PATCH", path, {"is_read": True}),
                                 ("POST", "/read-all", {"up_to_id": 1})):
        assert world.http.request(method, PATH + suffix, json=body).status_code in (401, 403)


@pytest.mark.parametrize("change", (
    "branch_id = (SELECT branch_id FROM users WHERE user_id = :o)", "role = 'employee'"))
def test_a_manager_who_leaves_loses_sight(world, change):  # noqa: F811
    ask_reset(world, world.employee)
    colleague = second_manager(world)
    ask_reset(world, world.new_employee(world.manager.branch_id))
    (item,) = inbox(world, colleague)["items"]
    world.owner(f"UPDATE users SET {change} WHERE user_id = :u AND user_id <> :o",
                u=colleague.user_id, o=world.other_manager.user_id)
    # A demotion also ends the sessions; this one stands for the next sign-in.
    world.owner("UPDATE auth_sessions SET revoked_at = NULL WHERE user_id = :u",
                u=colleague.user_id)
    assert inbox(world, colleague)["items"] == [] and unread(world, colleague) == 0
    assert call(world, colleague, "PATCH", f"/{item['notification_id']}",
                {"is_read": True}).status_code == 404


def test_sql_alone_gets_nothing(world, attacker):  # noqa: F811
    ask_reset(world, world.employee)
    count = "SELECT count(*) FROM notifications"
    assert attacker((count, {})) == 0
    assert attacker((count, {}), actor=world.employee) == 0
    assert attacker((count, {}), actor=world.other_manager) == 0
    assert attacker((count, {}), actor=world.manager) == 1
    for sql in (
        "INSERT INTO notifications (user_id, title, message, branch_id, event_key)"
        " VALUES (1, 'x', 'x', 1, 'x')",
        "DELETE FROM notifications",
        "UPDATE notifications SET message = 'x'",
        "UPDATE notifications SET user_id = 1",
        "UPDATE notifications SET branch_id = 1",
        "SELECT finex_private.add_notifications(ARRAY[1], false, 'system', 'x',"
        " 'payout_requested', NULL, NULL)",
    ):
        attacker.refused("42501", (sql, {}), actor=world.manager)
    attacker(("UPDATE notifications SET is_read = true, read_at = now()", {}),
             actor=world.employee)
    assert unread(world, world.manager) == 1


# Reading


def test_read_state_and_pages(world):  # noqa: F811
    for _ in range(5):
        ask_reset(world, world.new_employee(world.manager.branch_id))
    first = inbox(world, world.manager, limit=2)
    assert len(first["items"]) == 2 and first["has_more"] and first["unread_count"] == 5
    last = first["items"][-1]["notification_id"]
    rest = inbox(world, world.manager, limit=3, before_id=last)
    assert len(rest["items"]) == 3 and not rest["has_more"]
    ids = [i["notification_id"] for i in first["items"] + rest["items"]]
    assert ids == sorted(set(ids), reverse=True)

    def mark(number, is_read):
        response = call(world, world.manager, "PATCH", f"/{number}", {"is_read": is_read})
        assert response.status_code == 200, response.text
        return response.json()

    read = mark(ids[0], True)
    assert read["is_read"] and read["read_at"]
    assert mark(ids[0], True)["read_at"] == read["read_at"]
    assert unread(world, world.manager) == 4
    assert ids[0] not in [i["notification_id"] for i in inbox(
        world, world.manager, unread_only=True)["items"]]
    assert mark(ids[0], False)["read_at"] is None
    assert unread(world, world.manager) == 5

    # What arrived after the list was read stays unread.
    done = call(world, world.manager, "POST", "/read-all", {"up_to_id": ids[1]})
    assert done.json() == {"unread_count": 1}
    assert [i["notification_id"] for i in inbox(
        world, world.manager, unread_only=True)["items"]] == [ids[0]]


# Once, and with its event


def test_simultaneous_events_are_told_once(world, sqlstates):  # noqa: F811
    colleague = second_manager(world)
    record = world.scan(world.employee).json()["attendance"]["attendance_id"]
    world.now += timedelta(hours=17)
    managers = [world.manager, colleague]
    for manager in managers:
        world.headers(manager)
    run_together([lambda m=m: unread(world, m) for m in managers * 3])
    assert stored(world, "attendance_review", record) == sorted(
        m.user_id for m in managers)
    assert [unread(world, m) for m in managers] == [1, 1]

    name = world.scalar("SELECT username FROM users WHERE user_id = :u",
                        u=world.employee.user_id)
    answers = run_together([lambda: world.http.post(
        "/auth/password-reset-requests", json={"username": name})] * 4)
    assert {a.status_code for a in answers} == {202}
    request = world.scalar("SELECT request_id FROM password_reset_requests"
                           " WHERE user_id = :u", u=world.employee.user_id)
    assert stored(world, "password_reset_request", request) == sorted(
        m.user_id for m in managers)


def test_the_same_event_cannot_be_stored_twice(world, engine):  # noqa: F811
    request = ask_reset(world, world.employee)
    with engine.begin() as conn:
        for _ in range(2):
            conn.execute(text(
                """SELECT finex_private.add_notifications(ARRAY[:u], true,
                       'password_reset_request', 'password_reset_request:' || :r,
                       'password_reset_requested', 'password_reset_request', :r)"""),
                {"u": world.manager.user_id, "r": request})
    assert stored(world, "password_reset_request", request) == [world.manager.user_id]


def test_no_event_no_notification(world, engine):  # noqa: F811
    """Both are of one transaction."""
    count = world.scalar("SELECT count(*) FROM notifications")
    with engine.connect() as conn:
        conn.execute(text(
            """INSERT INTO password_reset_requests (user_id, branch_id, expires_at)
               VALUES (:u, :b, now() + interval '1 hour')"""),
            {"u": world.employee.user_id, "b": world.employee.branch_id})
        assert conn.scalar(text("SELECT count(*) FROM notifications")) == count + 1
        conn.rollback()
    assert world.scalar("SELECT count(*) FROM notifications") == count


def test_a_failed_push_loses_nothing(world):  # noqa: F811
    """There is no push channel yet. Whatever delivers later works on stored rows, after
    the commit, so its failure leaves the notification as it is."""
    def push(item):
        raise ConnectionError("the push provider is unreachable")

    ask_reset(world, world.employee)
    (before,) = inbox(world, world.manager)["items"]
    with pytest.raises(ConnectionError):
        push(before)
    assert inbox(world, world.manager) == {
        "items": [before], "has_more": False, "unread_count": 1}
