"""PostgreSQL tests of the push devices, the outbox and its worker (migration d6a2f8b4c917).

A local server stands for Google: it checks the signed request for a token and what is sent,
and gives the documented answers of FCM HTTP v1. No message leaves this computer.
"""

import json
import secrets
import urllib.parse
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jose import jwt
from sqlalchemy import text

from app import push_worker
from app.core.security import create_access_token
from app.services import password_reset_service
from tests.test_attendance_api_postgres import run_together, world  # noqa: F401
from tests.test_attendance_concurrency_postgres import (  # noqa: F401
    second_manager,
    sqlstates,
)
from tests.test_attendance_postgres import staff  # noqa: F401
from tests.test_attendance_security_postgres import attacker  # noqa: F401
from tests.test_notifications_postgres import ask_reset, inbox, unread
from tests.test_transfer_idempotency_postgres import (  # noqa: F401
    app_engine,
    engine,
    env,
    pytestmark,
)
from tests.test_user_management_concurrency_postgres import change

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PRIVATE = KEY.private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption()).decode()
PUBLIC = KEY.public_key().public_bytes(
    serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


@pytest.fixture
def google():
    """[answers] are given first, in order: (status, FCM error code, headers)."""
    state = SimpleNamespace(sent=[], tokens=0, answers=[], token_status=200)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            status, answer, headers = 200, {"name": "projects/p/messages/1"}, {}
            if self.path == "/token":
                grant = dict(urllib.parse.parse_qsl(body))
                claims = jwt.decode(grant["assertion"], PUBLIC, algorithms=["RS256"],
                                    audience=state.account["token_uri"])
                assert claims["scope"] == push_worker.SCOPE
                state.tokens += 1
                status = state.token_status
                answer = {"access_token": f"token-{state.tokens}", "expires_in": 3600}
            else:
                assert self.path == "/v1/projects/finex-test/messages:send"
                assert self.headers["Authorization"] == f"Bearer token-{state.tokens}"
                state.sent.append(json.loads(body))
                if state.answers:
                    status, code, headers = state.answers.pop(0)
                    if status != 200:
                        answer = {"error": {"code": status, "details": [{"errorCode": code}]}}
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    state.account = {"project_id": "finex-test", "client_email": "push@finex-test",
                     "private_key": PRIVATE, "token_uri": f"{base}/token"}
    state.client = push_worker.FirebaseClient(state.account, base)
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def phones(world, google, monkeypatch):  # noqa: F811
    monkeypatch.setattr(push_worker, "SessionLocal", world.Session)
    monkeypatch.setattr(password_reset_service, "is_rate_limited", lambda *_, **__: False)
    world.owner("DELETE FROM push_devices")
    world.owner("DELETE FROM push_outbox")

    def sign_in(user):
        """Another session of the user, as on another phone."""
        session = world.owner(
            """INSERT INTO auth_sessions (user_id, expires_at)
               VALUES (:u, now() + interval '1 day') RETURNING session_id""", u=user.user_id)
        token = create_access_token(user.user_id, "x", 0, session)
        return SimpleNamespace(user=user, session=session,
                               headers={"Authorization": f"Bearer {token}"})

    def register(phone, fid=None):
        phone.fid = fid or secrets.token_urlsafe(16)
        return world.http.put("/api/push/device", headers=phone.headers, json={
            "installation_id": phone.fid, "platform": "android"})

    def phone(user, fid=None):
        found = sign_in(user)
        response = register(found, fid)
        assert response.status_code == 204, response.text
        return found

    def event(employee=None):
        """Something that the managers of the first branch are told."""
        return ask_reset(world, employee or world.new_employee(world.manager.branch_id))

    def devices():
        return world.scalar("SELECT coalesce(array_agg(fid ORDER BY device_id), '{}')"
                            " FROM push_devices")

    def outbox():
        return world.scalar("SELECT coalesce(array_agg(status::text ORDER BY outbox_id), '{}')"
                            " FROM push_outbox")

    def due():
        world.owner("UPDATE push_outbox SET next_attempt_at = now()")

    return SimpleNamespace(
        world=world, google=google, sign_in=sign_in, register=register, phone=phone,
        event=event, devices=devices, outbox=outbox, due=due,
        send=lambda: push_worker.send_due(google.client),
        targets=lambda: [m["message"]["fid"] for m in google.sent])


# Devices


def test_every_phone_of_the_user_and_no_other(phones):
    world = phones.world  # noqa: F811
    first, second = phones.phone(world.manager), phones.phone(world.manager)
    for other in (world.other_manager, world.employee):
        phones.phone(other)
    phones.event()
    assert phones.send() == 2
    assert sorted(phones.targets()) == sorted([first.fid, second.fid])
    assert phones.outbox() == ["sent", "sent"] and phones.send() == 0
    assert phones.google.tokens == 1


def test_a_phone_goes_to_whoever_signs_in_on_it(phones):
    world = phones.world  # noqa: F811
    old = phones.phone(world.manager)
    phones.event()
    new = phones.phone(world.other_manager, old.fid)
    assert phones.devices() == [old.fid]
    phones.event()
    phones.send()
    # Neither what waited nor what came later for the former user.
    assert phones.google.sent == [] and set(phones.outbox()) == {"dropped"}
    # The former user's sign-out does not take the phone from the new one.
    assert world.http.delete("/api/push/device", headers=old.headers).status_code == 204
    assert phones.devices() == [new.fid]


def test_a_new_installation_id_replaces_the_old_one(phones):
    phone = phones.phone(phones.world.manager)
    seen = phones.world.scalar("SELECT last_seen_at FROM push_devices")
    assert phones.register(phone, phone.fid).status_code == 204
    assert phones.world.scalar("SELECT last_seen_at FROM push_devices") > seen
    phones.register(phone)
    assert phones.devices() == [phone.fid]


def test_what_is_not_an_installation_is_refused(phones):
    phone = phones.sign_in(phones.world.manager)
    for fid in ("short", "x" * 201, "with space in the middle", "a:token-of-the-old-kind-x"):
        assert phones.register(phone, fid).status_code == 422
    assert phones.world.http.put("/api/push/device", json={}).status_code in (401, 403)
    assert phones.devices() == []


@pytest.mark.parametrize("end", ("logout", "logout-all", "disable", "reset", "demote"))
def test_the_end_of_the_session_ends_the_phone(phones, end):
    world = phones.world  # noqa: F811
    boss = second_manager(world) if end == "demote" else world.employee
    if end.startswith("logout"):
        password = "A-Test-Passw0rd!"
        from app.core.security import hash_password
        name = f"push-{uuid4().hex[:8]}"
        world.owner("UPDATE users SET password_hash = :p, username = :n WHERE user_id = :u",
                    p=hash_password(password), n=name, u=boss.user_id)
        signed = world.http.post("/auth/login", json={"username": name, "password": password})
        assert signed.status_code == 200, signed.text
        body = signed.json()
        phone = SimpleNamespace(headers={"Authorization": f"Bearer {body['access_token']}"})
        assert phones.register(phone).status_code == 204
        assert phones.devices() == [phone.fid]
        done = world.http.post(f"/auth/{end}", headers=phone.headers,
                               json={"refresh_token": body["refresh_token"]})
        assert done.status_code == 200, done.text
    else:
        phones.phone(boss), phones.phone(boss)
        assert len(phones.devices()) == 2
        assert change(world, world.manager, boss, end).status_code == 200
    assert phones.devices() == []


# What is sent


def test_a_message_carries_nothing_but_a_random_id(phones):
    world = phones.world  # noqa: F811
    phone = phones.phone(world.manager)
    request = phones.event()
    phones.send()
    (sent,) = phones.google.sent
    event = sent["message"]["data"]["event_id"]
    assert sent == {"message": {
        "fid": phone.fid, "data": {"event_id": event},
        "notification": {"title": "FinEx", "body": "لديك إشعار جديد"},
        "android": {"priority": "HIGH", "ttl": "86400s",
                    "notification": {"channel_id": "finex_events", "tag": event}}}}
    path = f"/api/push/events/{event}"
    shown = world.http.get(path, headers=phone.headers)
    assert shown.status_code == 200 and shown.json()["action_id"] == request
    assert shown.json() == inbox(world, world.manager)["items"][0]
    for other in (world.other_manager, world.employee, second_manager(world)):
        assert world.http.get(path, headers=world.headers(other)).status_code == 404
    assert world.http.get(path).status_code in (401, 403)
    assert world.http.get(f"/api/push/events/{uuid4()}",
                          headers=phone.headers).status_code == 404


@pytest.mark.parametrize("sql", (
    "UPDATE notifications SET is_read = true, read_at = now()",
    "UPDATE users SET is_active = false WHERE user_id = :u",
    "UPDATE users SET must_change_password = true WHERE user_id = :u",
    "UPDATE users SET branch_id = :b WHERE user_id = :u",
    "UPDATE auth_sessions SET expires_at = now() WHERE user_id = :u",
    "UPDATE push_outbox SET created_at = now() - interval '25 hours'"))
def test_nothing_is_sent_that_may_no_longer_be_seen(phones, sql):
    world = phones.world  # noqa: F811
    colleague = second_manager(world)
    phones.phone(colleague)
    phones.event()
    given = {k: v for k, v in (("u", colleague.user_id), ("b", world.other_manager.branch_id))
             if f":{k}" in sql}
    world.owner(sql, **given)
    assert phones.send() == 0 and phones.google.sent == []
    assert phones.outbox() == ["dropped"]


# Failures


def test_a_passing_failure_is_tried_again(phones):
    phones.phone(phones.world.manager)
    phones.event()
    phones.google.answers = [(503, "UNAVAILABLE", {}), (429, "QUOTA_EXCEEDED",
                                                        {"Retry-After": "600"})]
    waited = "SELECT extract(epoch FROM next_attempt_at - now())::int FROM push_outbox"
    phones.send()
    assert phones.outbox() == ["pending"] and 25 <= phones.world.scalar(waited) <= 61
    assert phones.send() == 0                     # not before its time
    phones.due()
    phones.send()
    assert 590 <= phones.world.scalar(waited) <= 601
    phones.due()
    phones.send()
    assert phones.outbox() == ["sent"] and len(phones.google.sent) == 3
    assert len({m["message"]["data"]["event_id"] for m in phones.google.sent}) == 1


def test_it_gives_up_and_the_notification_stays(phones):
    world = phones.world  # noqa: F811
    phones.phone(world.manager)
    phones.event()
    phones.google.answers = [(500, "INTERNAL", {})] * 20
    for _ in range(12):
        phones.due() if phones.outbox() == ["pending"] else None
        phones.send()
    assert phones.outbox() == ["failed"] and len(phones.google.sent) == 8
    assert unread(world, world.manager) == 1


@pytest.mark.parametrize("status, code, kept", (
    (404, "UNREGISTERED", False), (403, "SENDER_ID_MISMATCH", False),
    (400, "INVALID_ARGUMENT", True)))
def test_a_final_refusal(phones, status, code, kept):
    phone = phones.phone(phones.world.manager)
    phones.event()
    phones.google.answers = [(status, code, {})]
    phones.send()
    assert phones.outbox() == ["failed"]
    assert phones.devices() == ([phone.fid] if kept else [])
    assert phones.world.scalar("SELECT last_error FROM push_outbox").endswith(code)


def test_a_refused_key_loses_no_message(phones):
    phones.phone(phones.world.manager)
    phones.event()
    phones.google.token_status = 400
    phones.send()
    assert phones.outbox() == ["pending"] and phones.google.sent == []
    phones.google.token_status = 200
    phones.google.answers = [(401, "THIRD_PARTY_AUTH_ERROR", {})]
    for _ in range(2):
        phones.due()
        phones.send()
    assert phones.outbox() == ["sent"]
    assert phones.google.tokens == 3              # refused, then one that ended, then new


def test_an_unreachable_firebase(phones):
    phones.phone(phones.world.manager)
    phones.event()
    client = push_worker.FirebaseClient(
        {**phones.google.account, "token_uri": "http://127.0.0.1:9/token"})
    assert push_worker.send_due(client) == 1
    assert phones.outbox() == ["pending"]


def test_a_worker_that_dies_leaves_its_messages(phones):
    phones.phone(phones.world.manager)
    phones.event()
    assert len(push_worker._call("finex_push_claim(:n)", n=10)) == 1    # and no report
    assert phones.send() == 0
    phones.world.owner("UPDATE push_outbox SET next_attempt_at ="
                       " next_attempt_at - interval '2 minutes'")
    assert phones.send() == 1 and phones.outbox() == ["sent"]


def test_two_workers_send_once(phones, sqlstates):  # noqa: F811
    for _ in range(3):
        phones.phone(phones.world.manager)
    for _ in range(5):
        phones.event()
    run_together([phones.send] * 4)
    assert phones.outbox() == ["sent"] * 15
    sent = [m["message"]["data"]["event_id"] for m in phones.google.sent]
    assert len(sent) == len(set(sent)) == 15


def test_a_broken_outbox_does_not_stop_the_event(phones, engine):  # noqa: F811
    world = phones.world  # noqa: F811
    phones.phone(world.manager)
    world.owner("ALTER TABLE push_outbox RENAME TO push_outbox_gone")
    try:
        phones.event()
        assert unread(world, world.manager) == 1
    finally:
        world.owner("ALTER TABLE push_outbox_gone RENAME TO push_outbox")
    phones.event()
    assert unread(world, world.manager) == 2 and phones.outbox() == ["pending"]


def test_a_sign_out_during_events(phones, sqlstates):  # noqa: F811
    """No deadlock, and no message to a phone that is gone."""
    world = phones.world  # noqa: F811
    people = [world.new_employee(world.manager.branch_id) for _ in range(4)]
    phone = phones.phone(world.manager)
    revoke = """UPDATE auth_sessions SET revoked_at = now() WHERE session_id = :s"""
    run_together([lambda p=p: ask_reset(world, p) for p in people]
                 + [lambda: world.owner(revoke, s=phone.session)])
    assert phones.devices() == []
    phones.send()
    assert phones.google.sent == [] and unread(world, world.manager) == 4


def test_old_rows_go(phones):
    world = phones.world  # noqa: F811
    phones.phone(world.manager)
    gone = phones.phone(world.other_manager)
    phones.event()
    phones.send()
    world.owner("UPDATE push_outbox SET finished_at = now() - interval '31 days'")
    world.owner("UPDATE auth_sessions SET expires_at = now() WHERE session_id = :s",
                s=gone.session)
    push_worker._call("finex_push_clean()")
    assert phones.outbox() == [] and gone.fid not in phones.devices()
    assert len(phones.devices()) == 1 and unread(world, world.manager) == 1


# The login of the API with SQL alone


def test_sql_alone_reaches_nothing(phones, attacker):  # noqa: F811
    world = phones.world  # noqa: F811
    phone = phones.phone(world.manager)
    phones.event()
    for sql in ("SELECT * FROM push_devices", "SELECT * FROM push_outbox",
                "DELETE FROM push_devices", "UPDATE push_outbox SET status = 'sent'"):
        attacker.refused("42501", (sql, {}), actor=world.manager)
    for sql in ("SELECT finex_push_claim(10)", "SELECT finex_push_clean()",
                "SELECT finex_push_finish(1, 'sent', NULL, 0, NULL)"):
        attacker.refused("42501", (sql, {}))
        attacker.refused("42501", (sql, {}), actor=world.manager)
    # Nobody registers a phone for, or takes it from, the session of another.
    for sql in ("SELECT finex_api_register_push_device(:s, repeat('a', 22), 'android')",
                "SELECT finex_api_unregister_push_device(:s)"):
        attacker.refused("42501", (sql, {"s": phone.session}))
        attacker.refused("42501", (sql, {"s": phone.session}), actor=world.other_manager)
    assert phones.devices() == [phone.fid] and phones.outbox() == ["pending"]


def test_without_a_key_the_worker_says_so(monkeypatch, tmp_path):
    monkeypatch.setenv("FINEX_FCM_CREDENTIALS", str(tmp_path / "none.json"))
    with pytest.raises(SystemExit, match="Push is not set up"):
        push_worker.main()
