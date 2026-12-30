"""PostgreSQL tests of migration e5b1c8d3f260: the functions that read cashboxes and rates
believe only the proof of the actor, never the number that is passed."""

import pytest
from sqlalchemy import text

from app.core.db_actor import API_ITSELF, act_as
from tests.test_attendance_api_postgres import world  # noqa: F401
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import attacker  # noqa: F401
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)

READS = {
    "cashboxes of the branch": "SELECT count(*) FROM finex_api_list_cashboxes(:u, true)",
    "own cashbox": "SELECT count(*) FROM finex_api_list_cashboxes(:u, false)",
    "statement": "SELECT count(*) FROM finex_api_cashbox_statement("
                 ":u, :u, NULL, NULL, NULL, 0, 50)",
    "rates": "SELECT count(*) FROM finex_api_list_valuation_rates(:u)",
    "currencies": "SELECT count(*) FROM finex_api_branch_currencies(:u)",
}


@pytest.mark.parametrize("name", READS)
def test_only_the_verified_actor_reads(world, attacker, name):  # noqa: F811
    sql, boss = READS[name], world.manager
    call = (sql, {"u": boss.user_id})
    with world.Session() as db:
        act_as(db, boss.user_id)
        old = db.scalar(text("SELECT current_setting('finex.actor')"))
    attacker(call, actor=boss)
    attacker.refused("42501", call)
    for other in (world.other_manager, world.employee):
        attacker.refused("42501", call, actor=other)
    use = "SELECT set_config('finex.actor', :p, true)"
    for proof in (old, f"{boss.user_id}:{'0' * 64}", f"{boss.user_id}", ""):
        attacker.refused("42501", (use, {"p": proof}), call)
    with world.Session() as db, pytest.raises(Exception, match="Not authorized"):
        act_as(db, API_ITSELF)
        db.execute(text(sql), {"u": boss.user_id})


def test_nobody_learns_whether_a_branch_has_cash(world, attacker):  # noqa: F811
    branch = world.other_manager.branch_id
    call = ("SELECT finex_api_branch_has_cash(:b)", {"b": branch})
    attacker.refused("42501", call)
    attacker.refused("42501", call, actor=world.employee)
    expected = world.scalar("SELECT EXISTS (SELECT 1 FROM cashboxes WHERE branch_id = :b"
                            " AND balance <> 0)", b=branch)
    assert attacker(call, actor=world.manager) is expected
    # Whoever may deactivate branches needs the answer.
    world.owner("UPDATE users SET can_manage_branches = true WHERE user_id = :u",
                u=world.employee.user_id)
    assert attacker(call, actor=world.employee) is expected


def test_the_screens_still_read(world):  # noqa: F811
    def get(user, path, **params):
        return world.http.get(path, headers=world.headers(user), params=params)

    world.owner("UPDATE cashboxes SET balance = 4321 WHERE user_id = :u",
                u=world.other_manager.user_id)
    for path in ("/cashboxes/balances", "/cashboxes/employees", "/cashboxes/statement",
                 "/valuation-rates", "/transfers/currencies"):
        response = get(world.manager, path)
        assert response.status_code == 200, (path, response.text)
        assert "4321" not in response.text
    assert get(world.employee, "/cashboxes/employees").status_code == 403
    assert get(world.employee, "/cashboxes/statement",
               user_id=world.manager.user_id).status_code == 403
    # A cashbox of another branch looks like one that does not exist.
    foreign = get(world.manager, "/cashboxes/statement", user_id=world.other_manager.user_id)
    missing = get(world.manager, "/cashboxes/statement", user_id=2**31 - 1)
    assert (foreign.status_code, foreign.text) == (missing.status_code, missing.text)
    assert foreign.status_code == 404


def test_deactivating_a_branch_with_cash_is_still_refused(world):  # noqa: F811
    branch = world.other_manager.branch_id
    world.owner("UPDATE cashboxes SET balance = 5 WHERE user_id = :u",
                u=world.other_manager.user_id)
    path = f"/api/branches/{branch}/status"
    refused = world.http.patch(path, headers=world.headers(world.manager),
                               json={"is_active": False})
    assert refused.status_code == 409, refused.text
    assert world.scalar("SELECT is_active FROM branches WHERE branch_id = :b", b=branch)
