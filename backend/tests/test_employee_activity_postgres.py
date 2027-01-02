"""PostgreSQL tests of migration c8e5a2f7d941: what each employee of a branch did."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.db_actor import act_as
from tests.test_employee_cashboxes_postgres import issue, rates, staff  # noqa: F401
from tests.test_exchanges_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    approved_transfer,
    engine,
    env,
    payout,
    pytestmark,
)
from tests.test_vouchers_postgres import till  # noqa: F401

D = Decimal
URL = "/api/reports/employee-activity"


@pytest.fixture
def report(till):  # noqa: F811
    def period(start=-1, end=1):
        now = datetime.now(timezone.utc)
        return {"created_from": (now + timedelta(days=start)).isoformat(),
                "created_to": (now + timedelta(days=end)).isoformat()}

    def read(user=None, **days):
        response = till.api.get(URL, user or till.manager, **period(**days))
        assert response.status_code == 200, response.text
        return {row["user_id"]: row for row in response.json()}

    def did(user, code="USD", reader=None):
        """Only what is not zero."""
        row = read(reader)[user.user_id]
        for currency in row["currencies"]:
            if currency.pop("currency_code") == code:
                return {k: D(v) for k, v in currency.items() if D(v)}
        return {}

    till.period, till.read, till.did = period, read, did
    return till


def test_transfers_count_for_who_issued_and_who_paid(report):
    transfer = approved_transfer(report)    # 100.00 and a fee of 2.50
    payout(report, transfer, uuid4())
    assert report.did(report.manager) == {
        "issued_count": 1, "issued": 100, "fees": D("2.5"), "cash_in": D("102.5")}
    assert report.did(report.other, reader=report.other) == {
        "paid_count": 1, "paid": 100, "cash_out": 100}
    # Each manager sees the own branch only.
    assert report.other.user_id not in report.read()
    waiting = issue(report, report.api, report.employee, "ILS")
    assert report.did(report.employee, "ILS")["issued_count"] == 1
    report.execute("UPDATE transactions SET transaction_status = 'rejected' "
                   "WHERE transaction_id = :t",
                   t=waiting["transaction_id"] if isinstance(waiting, dict) else waiting)
    assert report.did(report.employee, "ILS") == {}


def test_exchanges_and_cash(report):
    for trade in (report.trade("buy", "100", "3.60"), report.trade("buy", "50", "3.60"),
                  report.trade("sell", "20", "3.70")):
        assert trade.status_code == 201, trade.text
    assert report.pay(amount="7.25").status_code == 201
    assert report.did(report.employee) == {
        "bought_count": 2, "bought": 150, "sold_count": 1, "sold": 20,
        "cash_in": 150, "cash_out": D("27.25")}
    assert report.did(report.employee, "ILS") == {"cash_in": 74, "cash_out": 540}
    assert report.did(report.manager) == {}


def test_a_large_exchange_counts_once_it_is_approved(report):
    asked = report.trade("buy", "20000", "3.60", customer_id=report.customer_id)
    assert asked.status_code == 201 and asked.json()["status"] == "pending", asked.text
    assert report.did(report.employee) == {}
    done = report.decide(report.manager, asked.json()["transaction_id"], "approve")
    assert done.status_code == 200, done.text
    assert report.did(report.employee)["bought"] == 20000
    assert report.did(report.manager) == {}


def test_differences_of_closings(report):
    shift = report.api.get("/cashboxes/shift", report.employee).json()
    counted = {"USD": "99995.00", "ILS": "100010.00"}
    response = report.api("/cashboxes/closings", {"notes": "خطأ في الصرف", "counts": [
        {"currency_id": r["currency_id"], "expected": r["expected"],
         "counted": counted.get(r["currency_code"], r["expected"])}
        for r in shift["currencies"]]}, report.employee, None)
    assert response.status_code in (200, 201), response.text
    # Not before the manager agreed to it.
    assert report.read()[report.employee.user_id]["closings"] == 0
    assert report.did(report.employee) == {}
    done = report.api(f"/cashboxes/closings/{response.json()['closing_id']}/decision",
                      {"decision": "approve", "reason": None}, report.manager, None)
    assert done.status_code == 200, done.text
    assert report.read()[report.employee.user_id]["closings"] == 1
    assert report.did(report.employee) == {"shortage": 5, "cash_out": 5}
    assert report.did(report.employee, "ILS") == {"surplus": 10, "cash_in": 10}


def test_the_period_and_who_is_listed(report):
    assert report.pay().status_code == 201
    row = report.read(start=-3, end=-2)[report.employee.user_id]
    assert (row["full_name"], row["is_active"], row["closings"], row["currencies"]) == (
        report.employee.full_name, True, 0, [])
    swapped = report.api.get(URL, report.manager, **report.period(start=1, end=-1))
    report.refused(swapped, 400, "تاريخ البداية")
    # Who moved away is listed here for what they did here, and not there.
    idle = report.add_employee(report.manager.branch_id)
    report.execute("UPDATE cashboxes SET balance = 0 WHERE user_id = :u",
                   u=report.employee.user_id)    # only then an employee may move
    report.execute("UPDATE users SET branch_id = :b WHERE user_id IN (:u, :i)",
                   b=report.other.branch_id, u=report.employee.user_id, i=idle)
    here, there = report.read(), report.read(report.other)
    assert here[report.employee.user_id]["currencies"] and idle not in here
    assert there[report.employee.user_id]["currencies"] == [] and idle in there


def test_who_may(report):
    assert report.api.get(URL, report.employee, **report.period()).status_code == 403
    assert report.api.get(URL, report.manager).status_code == 422
    with report.Session() as db:
        for actor, claimed in ((None, report.manager), (report.employee, report.manager),
                               (report.employee, report.employee)):
            if actor:
                act_as(db, actor.user_id)
            with pytest.raises(DBAPIError) as error:
                db.execute(text("SELECT * FROM finex_api_employee_activity(:u, now(), now())"),
                           {"u": claimed.user_id})
            assert error.value.orig.sqlstate == "42501"
            db.rollback()
