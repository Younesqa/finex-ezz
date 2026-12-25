"""PostgreSQL tests: a customer exists for the staff of one branch only.

Branch A (sender) and branch B (receiver) have a manager and an employee each. Everything
runs over HTTP and as the restricted login of the API.
"""

import base64
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text

from app.core.config import settings
from app.core.dependencies import get_current_user
from app.core.permissions import PERMISSION_FIELDS
from app.db.session import get_db
from app.main import app
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    collect,
    create,
    engine,
    env,
    payout,
    pytestmark,
    run_together,
)

NO_FLAGS = {field: False for field in PERMISSION_FIELDS.values()}


def picture():
    buffer = BytesIO()
    Image.new("RGB", (160, 120), "white").save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.fixture
def world(env, engine, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "CUSTOMER_DOCUMENT_IMAGE_STORAGE_DIR", tmp_path)

    def owner(sql, **params):
        with engine.begin() as conn:
            result = conn.execute(text(sql), params)
            return result.scalar() if result.returns_rows else None

    def employee(branch_id):
        name = f"iso-{uuid4().hex[:10]}"
        user_id = owner(
            """INSERT INTO users (branch_id, full_name, username, password_hash, role,
                                  can_issue_transfers)
               VALUES (:b, :n, :n, 'x', 'employee', true) RETURNING user_id""",
            b=branch_id, n=name)
        # No stored permission for customers: the role of an employee allows them anyway.
        return SimpleNamespace(user_id=user_id, branch_id=branch_id, role="employee",
                               **{**NO_FLAGS, "can_issue_transfers": True})

    def override_db():
        with env.Session() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    client = TestClient(app)

    def call(user, method, path, body=None, **params):
        app.dependency_overrides[get_current_user] = lambda: user
        return client.request(method, f"/customers{path}", json=body, params=params)

    def register(user, number=None, kind="passport", name="زبون", **changes):
        return call(user, "POST", "", {
            "full_name_ar": name, "phone": "0592222222", "document_type": kind,
            "document_number": number or uuid4().hex[:12].upper(),
            "document_image_base64": picture(), **changes})

    def beneficiary(user, customer_id):
        response = call(user, "POST", f"/{customer_id}/beneficiaries", {
            "customer_id": customer_id, "full_name_ar": "مستفيد", "phone": "0593333333"})
        assert response.status_code == 201, response.text
        return response.json()["beneficiary_id"]

    w = SimpleNamespace(
        env=env, owner=owner, call=call, register=register, beneficiary=beneficiary,
        images=tmp_path,
        a=SimpleNamespace(manager=env.sender, employee=employee(env.sender.branch_id)),
        b=SimpleNamespace(manager=env.receiver, employee=employee(env.receiver.branch_id)))
    w.of_a = register(w.a.employee, name="زبون الفرع الأول").json()
    w.of_b = register(w.b.employee, name="زبون الفرع الثاني").json()
    w.beneficiary_of_b = beneficiary(w.b.employee, w.of_b["customer_id"])
    yield w
    client.close()
    app.dependency_overrides.pop(get_db, None)
    app.dependency_overrides.pop(get_current_user, None)


def everything(world, customer_id):
    """The stored customer, beneficiaries, audit events and images."""
    return world.owner(
        """SELECT to_jsonb(c)::text
                  || (SELECT count(*) FROM customer_audit_events e
                      WHERE e.customer_id = c.customer_id)
                  || (SELECT coalesce(jsonb_agg(b ORDER BY beneficiary_id), '[]')
                      FROM beneficiaries b WHERE b.customer_id = c.customer_id)::text
           FROM customers c WHERE customer_id = :c""", c=customer_id
    ), sorted(p.name for p in world.images.iterdir())


@pytest.mark.parametrize("role", ("manager", "employee"))
def test_the_own_customers_can_be_used(world, role):
    user = getattr(world.a, role)
    number = world.of_a["customer_id"]
    assert world.call(user, "GET", f"/{number}").json()["customer_id"] == number
    assert world.call(user, "PATCH", f"/{number}", {"city": "الخليل"}).status_code == 200
    assert world.call(user, "GET", f"/{number}/document").status_code == 200
    assert world.call(user, "GET", f"/{number}/statement").status_code == 200
    own = world.beneficiary(user, number)
    path = f"/{number}/beneficiaries/{own}"
    assert world.call(user, "PATCH", path, {"city": "نابلس"}).json()["city"] == "نابلس"
    off = world.call(user, "PATCH", f"/{number}/status", {"is_active": False})
    assert off.json()["is_active"] is False


@pytest.mark.parametrize("role", ("manager", "employee"))
def test_a_foreign_customer_looks_like_a_missing_one(world, role):
    user = getattr(world.a, role)
    number, person = world.of_b["customer_id"], world.beneficiary_of_b
    before = everything(world, number)

    def calls(customer_id, beneficiary_id):
        body = {"customer_id": customer_id, "full_name_ar": "مستفيد"}
        return (
            ("GET", f"/{customer_id}", None),
            ("GET", f"/{customer_id}/document", None),
            ("PATCH", f"/{customer_id}", {"city": "x"}),
            ("PATCH", f"/{customer_id}", {"document_image_base64": picture()}),
            ("PATCH", f"/{customer_id}/status", {"is_active": False}),
            ("GET", f"/{customer_id}/statement", None),
            ("GET", f"/{customer_id}/transactions", None),
            ("GET", f"/{customer_id}/statement/export", None),
            ("GET", f"/{customer_id}/beneficiaries", None),
            ("POST", f"/{customer_id}/beneficiaries", body),
            ("GET", f"/{customer_id}/beneficiaries/{beneficiary_id}", None),
            ("PATCH", f"/{customer_id}/beneficiaries/{beneficiary_id}", {"city": "x"}),
        )

    for foreign, missing in zip(calls(number, person), calls(2**31 - 1, person)):
        first = world.call(user, *foreign)
        second = world.call(user, *missing)
        assert first.status_code == second.status_code == 404, (foreign, first.text)
        assert first.content == second.content, foreign
    assert everything(world, number) == before


def test_a_beneficiary_is_reached_through_its_own_customer_only(world):
    """The own customer in the path does not open a foreign or another beneficiary."""
    user, own = world.a.manager, world.of_a["customer_id"]
    other = world.register(user).json()["customer_id"]
    for person in (world.beneficiary_of_b, world.beneficiary(user, other)):
        path = f"/{own}/beneficiaries/{person}"
        assert world.call(user, "GET", path).status_code == 404
        assert world.call(user, "PATCH", path, {"city": "x"}).status_code == 404


@pytest.mark.parametrize("role", ("manager", "employee"))
def test_lists_and_searches_stay_in_the_branch(world, role):
    user, branch_id = getattr(world.a, role), world.a.manager.branch_id
    of_b = world.of_b
    for _ in range(4):
        world.register(world.a.employee)
        world.register(world.b.employee)
    expected = {world.owner("SELECT customer_id FROM customers WHERE branch_id = :b"
                            " ORDER BY customer_id OFFSET :o LIMIT 1", b=branch_id, o=o)
                for o in range(world.owner(
                    "SELECT count(*) FROM customers WHERE branch_id = :b", b=branch_id))}
    pages = []
    for skip in range(0, 12, 2):
        rows = world.call(user, "GET", "", skip=skip, limit=2).json()
        assert {row["branch_id"] for row in rows} <= {branch_id}
        pages += [row["customer_id"] for row in rows]
    assert len(pages) == len(set(pages)) == len(expected) and set(pages) == expected

    for term in (of_b["full_name_ar"], of_b["document_number"], str(of_b["customer_id"])):
        found = world.call(user, "GET", "", search=term).json()
        assert of_b["customer_id"] not in [row["customer_id"] for row in found]
    assert world.call(user, "GET", "", search=of_b["document_number"]).json() == []
    assert world.call(user, "GET", "", branch_id=branch_id).status_code == 200
    assert world.call(user, "GET", "", branch_id=of_b["branch_id"]).status_code == 403


def test_one_identity_may_be_registered_in_each_branch(world):
    number = world.of_b["document_number"]
    body = {"document_type": "passport", "document_number": number.lower()}
    # Nothing tells branch A that branch B knows this person.
    for user in (world.a.manager, world.a.employee):
        assert world.call(user, "POST", "/check-document", body).json() == {"exists": False}
    created = world.register(world.a.employee, number)
    assert created.status_code == 201, created.text
    for user in (world.a.manager, world.b.manager):
        assert world.call(user, "POST", "/check-document", body).json() == {"exists": True}
    # An edit may also arrive at an identity of the other branch.
    another = world.register(world.b.employee).json()["document_number"]
    changed = world.call(world.a.manager, "PATCH", f"/{world.of_a['customer_id']}",
                         {"document_number": another})
    assert changed.status_code == 200, changed.text


def test_an_identity_is_unique_within_the_branch_however_it_is_written(world):
    tag = uuid4().hex[:10]
    assert world.register(world.a.employee, f"Ab-{tag}", "other").status_code == 201
    before = world.owner("SELECT count(*) FROM customers")
    images = len(list(world.images.iterdir()))
    for spelling in (f"Ab-{tag}", f"aB-{tag}", f"  AB-{tag.upper()} ", f"\tab-{tag}\n"):
        refused = world.register(world.a.manager, spelling, "other")
        assert refused.status_code == 409, refused.text
        body = {"document_type": "other", "document_number": spelling}
        assert world.call(world.a.manager, "POST", "/check-document", body).json() == {
            "exists": True}
    # The same number of another kind of document is another identity.
    assert world.register(world.a.manager, tag, "passport").status_code == 201
    assert world.owner("SELECT count(*) FROM customers") == before + 1
    assert len(list(world.images.iterdir())) == images + 1

    edited = world.call(world.a.manager, "PATCH", f"/{world.of_a['customer_id']}",
                        {"document_type": "other", "document_number": f"ab-{tag}"})
    assert edited.status_code == 409


def test_simultaneous_registrations_of_one_identity_leave_one_customer(world):
    from app.schemas.customer import CustomerCreate
    from app.services import customer_service

    data = CustomerCreate(
        full_name_ar="زبون", phone="0592222222", document_type="passport",
        document_number=uuid4().hex[:12], document_image_base64=picture())

    def register():
        with world.env.Session() as db:
            return customer_service.create_customer(
                db, data, actor_user_id=world.a.manager.user_id,
                branch_id=world.a.manager.branch_id).customer_id

    results = run_together([register] * 5)
    assert sum(isinstance(r, int) for r in results) == 1, results


@pytest.mark.parametrize("role", ("manager", "employee"))
def test_transfers_take_an_active_customer_of_the_branch(world, role):
    env, user = world.env, getattr(world.a, role)
    inactive = world.register(world.a.employee).json()["customer_id"]
    own_person = world.beneficiary(world.a.employee, inactive)
    world.call(world.a.manager, "PATCH", f"/{inactive}/status", {"is_active": False})
    own = env.payload["customer_id"]
    app.dependency_overrides[get_current_user] = lambda: user
    http = TestClient(app)
    before = env.transfer_count()
    answers = set()
    for customer_id, beneficiary_id in (
        (world.of_b["customer_id"], world.beneficiary_of_b),
        (world.of_b["customer_id"], env.payload["beneficiary_id"]),
        (own, world.beneficiary_of_b),
        (inactive, own_person),
        (2**31 - 1, 2**31 - 1),
    ):
        response = http.post("/transfers", headers={"Idempotency-Key": str(uuid4())}, json={
            **env.payload, "customer_id": customer_id, "beneficiary_id": beneficiary_id})
        assert response.status_code == 409, response.text
        answers.add(response.text)
    assert len(answers) == 1
    assert env.transfer_count() == before
    response = http.post("/transfers", headers={"Idempotency-Key": str(uuid4())},
                         json=env.payload)
    assert response.status_code == 201, response.text


TRACES = """SELECT concat_ws('|',
    (SELECT count(*) FROM transactions), (SELECT count(*) FROM transfer_details),
    (SELECT count(*) FROM transaction_items), (SELECT count(*) FROM idempotency_records),
    (SELECT count(*) FROM journal_entries), (SELECT count(*) FROM journal_entry_lines),
    (SELECT count(*) FROM cashbox_transactions), (SELECT sum(balance) FROM cashboxes),
    (SELECT count(*) FROM transfer_beneficiary_snapshots))"""


@pytest.fixture
def issue(world):
    app.dependency_overrides[get_current_user] = lambda: world.a.employee
    http = TestClient(app)

    def post(**changes):
        return http.post("/transfers", headers={"Idempotency-Key": str(uuid4())},
                         json={**world.env.payload, **changes})

    return post


def test_a_refused_customer_leaves_no_trace(world, issue):
    before = world.owner(TRACES)
    for customer_id, beneficiary_id in (
        (world.of_b["customer_id"], world.beneficiary_of_b), (2**31 - 1, 2**31 - 1)):
        response = issue(customer_id=customer_id, beneficiary_id=beneficiary_id)
        assert response.status_code == 409, response.text
    assert world.owner(TRACES) == before


def test_a_branch_named_by_the_app_counts_for_nothing(world, issue):
    a, b = world.a.employee, world.b.employee
    forged = {"branch_id": b.branch_id, "sending_branch_id": b.branch_id,
              "user_id": b.user_id, "current_user_id": b.user_id}
    before = world.owner(TRACES)
    foreign = issue(customer_id=world.of_b["customer_id"],
                    beneficiary_id=world.beneficiary_of_b, **forged)
    assert foreign.status_code in (409, 422), foreign.text
    assert world.owner(TRACES) == before
    own = issue(**forged)
    if own.status_code == 201:
        stored = world.owner(
            """SELECT ARRAY[t.branch_id, d.sending_branch_id, t.user_id]
               FROM transactions t JOIN transfer_details d USING (transaction_id)
               WHERE t.transaction_id = :t""", t=own.json()["transaction_id"])
        assert stored == [a.branch_id, a.branch_id, a.user_id]
    else:
        assert own.status_code == 422 and world.owner(TRACES) == before


def test_simultaneous_attempts_stay_in_the_branch(world, issue):
    """Foreign customers among own ones, at the same moment."""
    count = """SELECT count(*) FROM transactions t JOIN customers c USING (customer_id)
               WHERE t.branch_id <> c.branch_id"""
    before = world.env.transfer_count()
    foreign = {"customer_id": world.of_b["customer_id"],
               "beneficiary_id": world.beneficiary_of_b}
    results = run_together([lambda: issue(**foreign), issue] * 4)
    assert sorted(r.status_code for r in results) == [201] * 4 + [409] * 4, results
    assert world.env.transfer_count() == before + 4
    assert world.owner(count) == 0
    assert world.owner("SELECT count(*) FROM transactions WHERE customer_id = :c",
                       c=world.of_b["customer_id"]) == 0


def test_a_transfer_issued_before_the_deactivation_is_finished(world):
    env, customer_id = world.env, world.env.payload["customer_id"]
    key = uuid4()
    first = create(env, key)
    transaction_id = first["transaction_id"]
    world.owner("UPDATE customers SET is_active = false WHERE customer_id = :c", c=customer_id)
    with pytest.raises(Exception, match="customer_not_found"):
        create(env, uuid4())
    assert create(env, key) == {**first, "already_processed": True}
    collect(env, transaction_id, uuid4())
    payout(env, transaction_id, uuid4())
    assert world.owner("SELECT is_active FROM customers WHERE customer_id = :c",
                       c=customer_id) is False


def test_the_database_ties_transactions_to_customers_of_the_branch(world):
    env = world.env
    transaction_id = create(env, uuid4())["transaction_id"]

    def change(column, value):
        world.owner(f"UPDATE transactions SET {column} = :v WHERE transaction_id = :t",
                    v=value, t=transaction_id)

    with pytest.raises(Exception, match="fk_transaction_"):
        change("customer_id", world.of_b["customer_id"])
    with pytest.raises(Exception, match="fk_transaction_beneficiary_customer"):
        change("beneficiary_id", world.beneficiary_of_b)
    with pytest.raises(Exception, match="fk_transaction_customer_branch"):
        world.owner("UPDATE customers SET branch_id = :b WHERE customer_id = :c",
                    b=env.receiver.branch_id, c=env.payload["customer_id"])
    with pytest.raises(Exception, match="branch_id"):
        world.owner("UPDATE customers SET branch_id = NULL WHERE customer_id = :c",
                    c=world.of_a["customer_id"])
