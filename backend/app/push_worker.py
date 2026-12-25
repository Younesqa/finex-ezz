"""Sends the queued push messages through Firebase Cloud Messaging, HTTP v1.

    python -m app.push_worker

from the backend directory, with the settings of the API. The key of the service account
stays outside the project and .env: FINEX_FCM_CREDENTIALS names its file, by default
%LOCALAPPDATA%\\FinEx\\secrets\\fcm-service-account.json.

A message carries a fixed text and a random event_id. The app reads the notification itself
from GET /api/push/events/{event_id}. A message may arrive twice, if the worker dies between
sending and reporting; Android shows it once, because both have the same tag.
"""

import json
import logging
import os
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from uuid import UUID

from jose import jwt
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.db_actor import API_ITSELF, ActorProofRefused, act_as
from app.db.session import SessionLocal


logger = logging.getLogger("finex.push")

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
IDLE_SECONDS = 5
CLEAN_EVERY = 3600
BATCH = 50


class Retry(Exception):
    """Firebase or the network cannot do it now."""

    def __init__(self, reason: str, wait: int | None = None) -> None:
        super().__init__(reason)
        self.wait = wait


class Refused(Exception):
    """Firebase will never accept this message."""


class Unregistered(Exception):
    """The app is gone from the phone, or belongs to another Firebase project."""


def credentials_file() -> Path:
    named = os.environ.get("FINEX_FCM_CREDENTIALS")
    if named:
        return Path(named)
    return (Path(os.environ.get("LOCALAPPDATA", Path.home()))
            / "FinEx" / "secrets" / "fcm-service-account.json")


def message(fid: str, event_id: UUID) -> dict:
    """Everything that leaves for Google. Nothing here may depend on the notification."""
    return {
        "message": {
            "fid": fid,
            "data": {"event_id": str(event_id)},
            "notification": {"title": "FinEx", "body": "لديك إشعار جديد"},
            "android": {
                "priority": "HIGH",
                "ttl": "86400s",
                "notification": {"channel_id": "finex_events", "tag": str(event_id)},
            },
        }
    }


class FirebaseClient:
    def __init__(self, account: dict, base_url: str = "https://fcm.googleapis.com") -> None:
        self._account = account
        self._url = f"{base_url}/v1/projects/{account['project_id']}/messages:send"
        self._token = ""
        self._token_ends = 0.0

    def _access_token(self) -> str:
        """An OAuth 2.0 token of an hour, for the key of the service account."""
        now = time.time()
        if now > self._token_ends - 60:
            claims = {"iss": self._account["client_email"], "scope": SCOPE, "iat": int(now),
                      "aud": self._account["token_uri"], "exp": int(now) + 3600}
            signed = jwt.encode(claims, self._account["private_key"], algorithm="RS256")
            body = urllib.parse.urlencode({
                "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                "assertion": signed}).encode()
            answer = self._open(urllib.request.Request(self._account["token_uri"], body))
            self._token = answer["access_token"]
            self._token_ends = now + answer["expires_in"]
        return self._token

    @staticmethod
    def _open(request: urllib.request.Request) -> dict:
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)
        except urllib.error.HTTPError:
            raise
        except (OSError, ValueError) as error:
            raise Retry(type(error).__name__) from error

    def send(self, fid: str, event_id: UUID) -> None:
        try:
            request = urllib.request.Request(
                self._url, json.dumps(message(fid, event_id)).encode(),
                {"Authorization": f"Bearer {self._access_token()}",
                 "Content-Type": "application/json"})
        except urllib.error.HTTPError as error:
            # The key itself was refused: no fault of the message.
            raise Retry(f"token {error.code}") from error
        try:
            self._open(request)
        except urllib.error.HTTPError as error:
            raise self._failure(error) from error

    def _failure(self, error: urllib.error.HTTPError) -> Exception:
        code = ""
        try:
            for detail in json.load(error)["error"].get("details", []):
                code = detail.get("errorCode", code)
        except (ValueError, KeyError, AttributeError, OSError):
            pass
        if code in ("UNREGISTERED", "SENDER_ID_MISMATCH"):
            return Unregistered(code)
        if error.code == 401:
            self._token_ends = 0
        if error.code in (401, 403, 429) or error.code >= 500:
            wait = error.headers.get("Retry-After", "")
            return Retry(f"{error.code} {code}".strip(), int(wait) if wait.isdigit() else None)
        # A wrong message, or INVALID_ARGUMENT. The device stays: the fault may be ours.
        return Refused(f"{error.code} {code}".strip())


def _call(sql: str, **values) -> list:
    """One function of the database, as the API itself, in its own transaction."""
    with SessionLocal() as db:
        act_as(db, API_ITSELF)
        rows = db.execute(text(f"SELECT * FROM public.{sql}"), values).all()
        db.commit()
        return rows


def _finish(outbox_id: int, outcome: str, error: str | None = None,
            wait: int = 0, fid: str | None = None) -> None:
    _call("finex_push_finish(:o, :r, :e, :w, :f)",
          o=outbox_id, r=outcome, e=error, w=wait, f=fid)


def send_due(client: FirebaseClient) -> int:
    """One batch. Returns how many were tried."""
    claimed = _call("finex_push_claim(:n)", n=BATCH)
    for row in claimed:
        try:
            client.send(row.fid, row.event_id)
        except Retry as failure:
            # Eight attempts over about an hour, apart from what Firebase asks for.
            wait = failure.wait or random.randint(30, 60) * 2 ** min(row.attempts - 1, 5)
            _finish(row.outbox_id, "retry", str(failure), min(wait, 3600))
        except Unregistered as failure:
            _finish(row.outbox_id, "unregistered", str(failure), fid=row.fid)
        except Refused as failure:
            logger.error("Firebase refused message %s: %s", row.outbox_id, failure)
            _finish(row.outbox_id, "failed", str(failure))
        else:
            _finish(row.outbox_id, "sent")
    return len(claimed)


def run(client: FirebaseClient) -> None:
    cleaned = 0.0
    while True:
        try:
            if time.monotonic() - cleaned > CLEAN_EVERY or not cleaned:
                _call("finex_push_clean()")
                cleaned = time.monotonic()
            if send_due(client) < BATCH:
                time.sleep(IDLE_SECONDS)
        except (SQLAlchemyError, ActorProofRefused) as error:
            # Also without migration d6a2f8b4c917: it waits, and nothing else is affected.
            logger.warning("The database is not ready: %s", type(error).__name__)
            time.sleep(30)


def main() -> None:
    path = credentials_file()
    if not path.is_file():
        sys.exit(f"Push is not set up: no service account key at {path}")
    logger.info("Sending push messages")
    run(FirebaseClient(json.loads(path.read_text("utf-8"))))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    main()
