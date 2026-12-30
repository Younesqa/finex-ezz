"""PostgreSQL tests: wages belong to the managers of the employee's own branch.

Real HTTP requests and access tokens; the fixtures are those of the attendance tests.
"""

import base64
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import settings
from app.core.security import create_access_token
from app.db.session import get_db
from app.main import app
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)


@pytest.fixture(params=["new branch", 8])
def wages(staff, request, tmp_path, monkeypatch):  # noqa: F811
    """Branch A, and branch B: a new branch, or one with the id of the real branch 8."""
    monkeypatch.setattr(settings, "EMPLOYEE_ID_IMAGE_STORAGE_DIR", tmp_path)

    def override_db():
        db = staff.Session()
        try:
            yield db
        finally:
            db.close()

    def user(branch_id, role, **flags):
        name = f"wage-{uuid4().hex[:10]}"
        return SimpleNamespace(branch_id=branch_id, user_id=staff.owner(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                  hourly_wage_ils, can_manage_users)
               VALUES (:b, :n, :n, 'x', :r, 33.25, :p) RETURNING user_id""",
            b=branch_id, n=name, r=role, p=flags.get("can_manage_users", False)))

    branch_b = staff.other_manager.branch_id
    if request.param == 8:
        branch_b = 8
        staff.owner(
            """INSERT INTO branches (branch_id, branch_name, location, phone)
               OVERRIDING SYSTEM VALUE VALUES (8, 'Branch 8', 'x', '0')
               ON CONFLICT DO NOTHING""")
    a = staff.manager.branch_id
    app.dependency_overrides[get_db] = override_db
    client = TestClient(app, raise_server_exceptions=False)

    def call(method, path, actor, body=None, **params):
        session = staff.owner(
            """INSERT INTO auth_sessions (user_id, expires_at)
               VALUES (:u, now() + interval '1 day') RETURNING session_id""",
            u=actor.user_id)
        token = create_access_token(actor.user_id, "x", 0, session)
        return client.request(method, f"/api/users{path}", json=body, params=params,
                              headers={"Authorization": f"Bearer {token}"})

    def state(who):
        """Everything a wage change writes."""
        with staff.Session() as db:
            return (
                db.scalar(text("SELECT hourly_wage_ils FROM users WHERE user_id = :u"),
                          {"u": who.user_id}),
                db.execute(text("""SELECT old_wage_ils, new_wage_ils, changed_by_user_id
                                   FROM user_wage_history WHERE user_id = :u
                                   ORDER BY effective_at"""), {"u": who.user_id}).all(),
                db.execute(text("""SELECT event_type, actor_user_id, branch_id
                                   FROM user_audit_events WHERE target_user_id = :u
                                   ORDER BY event_id"""), {"u": who.user_id}).all(),
            )

    def set_wage(who, actor, amount="45.50", **extra):
        return call("PATCH", f"/{who.user_id}/hourly-wage", actor,
                    {"hourly_wage_ils": amount, **extra})

    def create(actor, branch_id, wage, role="employee"):
        return call("POST", "", actor, {
            "full_name_ar": "موظف جديد", "identity_number": str(uuid4().int)[:9],
            "phone": "0599123456", "address": "Hebron", "branch_id": branch_id,
            "role": role, "username": f"new-{uuid4().hex[:8]}",
            "initial_password": "Employee-Initial-1!", "hourly_wage_ils": wage,
            "id_image_base64": base64.b64encode(b"\xff\xd8\xff\xe0image").decode()})

    yield SimpleNamespace(
        call=call, state=state, set_wage=set_wage, create=create, owner=staff.owner,
        manager_a=user(a, "manager"), manager_b=user(branch_b, "manager"),
        employee_a=user(a, "employee"), employee_b=user(branch_b, "employee"),
        delegate_a=user(a, "employee", can_manage_users=True),
    )
    client.close()
    app.dependency_overrides.pop(get_db, None)


def both_ways(w):
    return ((w.manager_a, w.employee_a, w.employee_b),
            (w.manager_b, w.employee_b, w.employee_a))


def test_manager_reads_and_changes_wages_of_own_branch(wages):
    for manager, own, _ in both_ways(wages):
        changed = wages.set_wage(own, manager)
        assert changed.status_code == 200, changed.text
        assert changed.json()["hourly_wage_ils"] == "45.50"
        assert wages.call("GET", f"/{own.user_id}", manager).json()["hourly_wage_ils"] == "45.50"
        history = wages.call("GET", f"/{own.user_id}/wage-history", manager).json()
        assert [(h["old_wage_ils"], h["new_wage_ils"], h["changed_by_user_id"])
                for h in history] == [("33.25", "45.50", manager.user_id)]
        log = wages.call("GET", f"/{own.user_id}/audit-log", manager).json()
        assert [e["event_type"] for e in log] == ["user_hourly_wage_changed"]
        assert log[0]["changes"]["hourly_wage_ils"]["old"] == "33.25"
        assert wages.state(own)[2] == [
            ("user_hourly_wage_changed", manager.user_id, own.branch_id)]


def test_manager_cannot_change_wages_of_another_branch(wages):
    for manager, _, foreign in both_ways(wages):
        before = wages.state(foreign)
        assert wages.set_wage(foreign, manager).status_code == 403
        # A wage equal to the current one must not answer differently: that is a probe.
        assert wages.set_wage(foreign, manager, "33.25").status_code == 403
        # Neither the body nor the query decides the branch.
        forged = wages.call("PATCH", f"/{foreign.user_id}/hourly-wage", manager,
                            {"hourly_wage_ils": "1.00", "branch_id": manager.branch_id},
                            branch_id=manager.branch_id)
        assert forged.status_code in (403, 422)
        assert wages.state(foreign) == before


def test_manager_cannot_see_wages_of_another_branch(wages):
    for manager, own, foreign in both_ways(wages):
        other_manager = (wages.manager_b if manager is wages.manager_a else wages.manager_a)
        assert wages.set_wage(foreign, other_manager, "77.77").status_code == 200

        path = f"/{foreign.user_id}"
        assert wages.call("GET", f"{path}/wage-history", manager).status_code == 403
        answers = [
            wages.call("GET", path, manager),
            wages.call("GET", "", manager, branch_id=foreign.branch_id, limit=100),
            wages.call("GET", f"{path}/audit-log", manager),
            wages.call("PATCH", path, manager, {"address": "Nablus"}),
            wages.call("PATCH", f"{path}/status", manager, {"is_active": True}),
            wages.call("PATCH", f"{path}/permissions", manager, {"can_view_customers": True}),
        ]
        for answer in answers:
            assert answer.status_code == 403, answer.text
            assert "77.77" not in answer.text and "33.25" not in answer.text
        everyone = wages.call("GET", "", manager, limit=100).json()
        assert foreign.user_id not in {u["user_id"] for u in everyone}
        own_listed = wages.call("GET", "", manager, branch_id=own.branch_id, limit=100).json()
        assert {u["hourly_wage_ils"] for u in own_listed
                if u["user_id"] == own.user_id} != {None}


def test_moving_people_does_not_open_wages(wages):
    for manager, _, foreign in both_ways(wages):
        before = wages.state(foreign)
        pulled = wages.call("PATCH", f"/{foreign.user_id}", manager,
                            {"branch_id": manager.branch_id})
        moved = wages.call("PATCH", f"/{manager.user_id}", manager,
                           {"branch_id": foreign.branch_id})
        assert (pulled.status_code, moved.status_code) == (403, 403)
        assert wages.state(foreign) == before


def test_wage_access_follows_the_registered_branch(wages):
    wages.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=wages.manager_b.branch_id, u=wages.employee_a.user_id)
    assert wages.set_wage(wages.employee_a, wages.manager_a).status_code == 403
    assert wages.set_wage(wages.employee_a, wages.manager_b).status_code == 200


def test_employees_never_reach_wages(wages):
    for actor in (wages.employee_a, wages.delegate_a):
        for target in (wages.employee_a, wages.delegate_a, wages.employee_b):
            before = wages.state(target)
            assert wages.set_wage(target, actor).status_code == 403
            assert wages.call("GET", f"/{target.user_id}/wage-history", actor).status_code == 403
            assert wages.state(target) == before
    # Managing users stays possible, without the wages.
    seen = wages.call("GET", f"/{wages.employee_a.user_id}", wages.delegate_a)
    assert (seen.status_code, seen.json()["hourly_wage_ils"]) == (200, None)
    assert wages.create(wages.delegate_a, wages.delegate_a.branch_id, "50.00").status_code == 403


def test_manager_cannot_change_own_wage(wages):
    before = wages.state(wages.manager_a)
    assert wages.set_wage(wages.manager_a, wages.manager_a).status_code == 403
    assert wages.state(wages.manager_a) == before


def test_initial_wage_is_set_only_in_own_branch(wages):
    a, b = wages.manager_a, wages.manager_b
    assert wages.create(a, b.branch_id, "50.00").status_code == 403
    assert wages.create(a, a.branch_id, "50.00").json()["hourly_wage_ils"] == "50.00"
    # A branch with a manager opens its own accounts. A new one can get its first account
    # from another branch; its own manager sets the wage.
    assert wages.create(a, b.branch_id, "0").status_code == 403
    wages.owner("UPDATE users SET is_active = false WHERE branch_id = :b AND role = 'manager'",
                b=b.branch_id)
    created = wages.create(a, b.branch_id, "0")
    assert created.status_code == 201, created.text
    assert created.json()["hourly_wage_ils"] is None
    wages.owner("UPDATE users SET is_active = true WHERE user_id = :u", u=b.user_id)
    new = SimpleNamespace(user_id=created.json()["user_id"])
    assert wages.set_wage(new, b, "50.00").status_code == 200


def test_attendance_events_stay_with_the_branch_of_the_session(wages):
    who, a, b = wages.employee_a, wages.manager_a, wages.manager_b
    wages.owner(
        """INSERT INTO user_audit_events (event_type, actor_user_id, target_user_id,
                                          branch_id, changes)
           VALUES ('attendance_hours_approved', :m, :u, :b, '{"approved_hours": 8}')""",
        m=a.user_id, u=who.user_id, b=a.branch_id)

    def seen(actor):
        log = wages.call("GET", f"/{who.user_id}/audit-log", actor)
        assert log.status_code == 200
        return [e["event_type"] for e in log.json()]

    assert seen(a) == ["attendance_hours_approved"]
    assert seen(wages.delegate_a) == []
    assert wages.call("GET", f"/{who.user_id}/audit-log", b).status_code == 403
    # The new branch of the employee does not get the events of the old one.
    wages.owner("UPDATE users SET branch_id = :b WHERE user_id = :u",
                b=b.branch_id, u=who.user_id)
    assert seen(b) == []


def test_unknown_user_is_not_found(wages):
    missing = SimpleNamespace(user_id=2**31 - 1)
    assert wages.set_wage(missing, wages.manager_a).status_code == 404
    for path in ("", "/wage-history", "/audit-log"):
        assert wages.call("GET", f"/{missing.user_id}{path}",
                          wages.manager_a).status_code == 404
