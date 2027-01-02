"""PostgreSQL tests of migration e3c9a7f5b184: customers of one profession were paid."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from tests.test_employee_cashboxes_postgres import rates, staff  # noqa: F401
from tests.test_exchanges_postgres import desk  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    api,
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_vouchers_postgres import till  # noqa: F401

SECTOR, PROFESSOR = "التعليم", "أستاذ جامعي"


@pytest.fixture
def office(till):  # noqa: F811
    """[till] without earlier alerts; the customers of other tests have no profession."""
    def person(sector=SECTOR, profession=PROFESSOR, branch=None):
        customer = till.customer(branch or till.employee.branch_id)
        till.execute("UPDATE customers SET work_sector = :s, profession = :p"
                        " WHERE customer_id = :c", s=sector, p=profession, c=customer)
        return customer

    def serve(customer, user=None):
        response = till.api("/api/customer-vouchers", {
            "customer_id": customer, "purpose": "customer_deposit", "amount": "10.00",
            "currency_id": till.currencies["USD"]}, user or till.employee, uuid4())
        assert response.status_code == 201, response.text

    def alerts(user=None):
        return till.rows(
            """SELECT message FROM notifications
               WHERE notification_type = 'ai_alert' AND user_id = :u ORDER BY 1""",
            u=(user or till.employee).user_id)

    def clean():
        till.execute("DELETE FROM notifications WHERE notification_type = 'ai_alert'")
        till.execute("DELETE FROM finex_private.payday_alerts")
        till.execute("UPDATE customers SET work_sector = NULL, profession = NULL"
                        " WHERE profession IS NOT NULL")

    clean()
    till.person, till.serve, till.alerts = person, serve, alerts
    yield till
    clean()


def age(office, customer, interval):
    office.execute("UPDATE customer_vouchers SET created_at = created_at - CAST(:i AS interval)"
                   " WHERE customer_id = :c", i=interval, c=customer)


def test_two_professors_tell_everybody_once(office):
    office.serve(office.person())
    assert office.alerts() == []
    office.serve(office.person())
    for user in (office.employee, office.manager, office.other):
        ((message,),) = office.alerts(user)
        assert message == ("يبدو أن الموظفين في قطاع التعليم (أستاذ جامعي) قبضوا الرواتب. "
                           "عدد الزبائن منهم خلال آخر 3 أيام: 2.")
    assert office.scalar("SELECT count(*) FROM users u WHERE u.is_active AND NOT EXISTS ("
                         "SELECT 1 FROM notifications n WHERE n.user_id = u.user_id"
                         " AND n.notification_type = 'ai_alert')") == 0
    (item,) = [i for i in office.api.get("/api/notifications", office.employee).json()["items"]
               if i["notification_type"] == "ai_alert"]
    assert item["title"] == "اكتشاف حركة: رواتب محتملة" and item["action_type"] is None

    # A third one is the same payday; the next month is another.
    office.serve(office.person())
    assert len(office.alerts()) == 1
    office.execute("UPDATE finex_private.payday_alerts SET created_at = created_at - interval '15 days'")
    office.serve(office.person())
    assert len(office.alerts()) == 2


def test_one_customer_twice_is_not_two(office):
    customer = office.person()
    office.serve(customer)
    office.serve(customer)
    assert office.alerts() == []


def test_the_same_person_in_two_branches_is_one(office):
    mine, theirs = office.person(), office.person(branch=office.other.branch_id)
    number = uuid4().hex[:10]
    for customer in (mine, theirs):
        office.execute("UPDATE customers SET document_number = :n WHERE customer_id = :c",
                       n=number, c=customer)
    office.execute("UPDATE cashboxes SET balance = 1000 WHERE user_id = :u",
                   u=office.other.user_id)
    office.serve(mine)
    office.serve(theirs, office.other)
    assert office.alerts() == []
    # Customers of two branches do count together.
    office.serve(office.person(branch=office.other.branch_id), office.other)
    assert len(office.alerts()) == 1


@pytest.mark.parametrize(("interval", "count"), [("71 hours", 1), ("73 hours", 0)])
def test_only_three_days_count(office, interval, count):
    first = office.person()
    office.serve(first)
    age(office, first, interval)
    office.serve(office.person())
    assert len(office.alerts()) == count


@pytest.mark.parametrize(("first", "second", "count"), [
    ((SECTOR, "معلم"), (SECTOR, PROFESSOR), 0),
    ((SECTOR, "دكتور جامعي"), (SECTOR, " أستاذ  جامعي "), 1),
    (("الصحة", "ممرّض"), ("الصحه", "ممرض"), 1),
    (("لا يعمل", "متقاعد"), ("لا يعمل", "متقاعد"), 1),
    (("التجارة", "تاجر"), ("التجارة", "تاجر"), 0),
    (("لا يعمل", "طالب"), ("لا يعمل", "طالب"), 0),
    (("المطاعم والسياحة", "صاحب مطعم"), ("المطاعم والسياحة", "صاحب مطعم"), 0),
    ((None, PROFESSOR), (None, PROFESSOR), 0),
    ((SECTOR, None), (SECTOR, None), 0),
])
def test_which_professions_belong_together(office, first, second, count):
    for work in (first, second):
        office.serve(office.person(*work))
    assert len(office.alerts()) == count


def test_an_exchange_counts_unless_it_was_cancelled(office):
    first, second = office.person(), office.person()
    response = office.trade(customer_id=first)
    assert response.status_code == 201, response.text
    office.execute("UPDATE transactions SET transaction_status = 'cancelled'"
                   " WHERE transaction_id = :t", t=response.json()["transaction_id"])
    office.serve(second)
    assert office.alerts() == []
    assert office.trade(customer_id=first).status_code == 201
    assert len(office.alerts()) == 1


def test_two_at_the_same_moment(office):
    customers = [office.person(), office.person()]
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(office.serve, customers, (office.employee, office.manager)))
    assert len(office.alerts()) == 1


def test_a_failure_never_stops_the_operation(office):
    office.serve(office.person())
    office.execute("ALTER TABLE finex_private.payday_alerts RENAME TO payday_alerts_gone")
    try:
        office.serve(office.person())
    finally:
        office.execute("ALTER TABLE finex_private.payday_alerts_gone RENAME TO payday_alerts")
    assert office.alerts() == []
