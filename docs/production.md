# Running FinEx on a server

Prepared, **not yet tried on a server**. `backend_task.ps1` and `docker-compose.yml` are for a
developer's computer only.

| Secret | Who has it | Where |
|---|---|---|
| Password of `postgres` (owner) | database, migrations, backups | `deploy/secrets/db_owner_password` |
| Password of `finex_app_login` | API | `deploy/api.env` |
| `SECRET_KEY`, `IDEMPOTENCY_ENCRYPTION_KEY` | API | `deploy/api.env` |
| Backup key | backup job | elsewhere, see `backup-and-restore.md` |
| Android signing key | whoever publishes | `mobile/android/key.properties`, a second copy in a safe |

All of these files are ignored by Git. Use new values, none from development. Changing
`SECRET_KEY` ends all sessions and needs `python -m app.install_actor_key`.

## First start

1. A server with an encrypted disk, automatic security updates and only ports 80 and 443 open
   (SSH by key, from known addresses). A DNS name that points to it.
2. Copy the `*.example` files in `deploy/`, fill them in, and `chmod 600` the ones with secrets.
3. `docker compose -f deploy/docker-compose.production.yml --env-file deploy/site.env up -d db`
4. Build the database (`database-build.md`) or restore a backup, as the owner, on
   `127.0.0.1:5432` of the server.
5. The same `docker compose` command with `up -d --build`.
6. From outside: `https://<domain>/health` answers, `/docs` does not, port 5432 is closed.
7. Set up the backups, restore one, set up the monitoring. Then the first real transaction.

**An update:** backup, `alembic upgrade head` as the owner, then `up -d --build api`.

## What the API checks itself

With `FINEX_ENVIRONMENT=production` it does not start when a secret is short or a template, when
`DATABASE_URL` is not `finex_app_login`, when it can see the owner's password, when no host name
is set, or when its database account is a superuser, owns tables or can write cashboxes or the
journal. The API documentation is off.

- **HTTPS** ends at Caddy, which gets and renews the certificate. The Android release accepts
  nothing else.
- **CORS** is not configured on purpose: only the mobile app calls the API. A web page would need
  an exact list of origins.
- **Trusted proxy:** only Caddy's fixed address may name the client (`FORWARDED_ALLOW_IPS`). With
  another proxy in front, change it, or all users share one address in the sign-in limits.
- **Logs** hold no addresses of requests and no values of SQL statements.

## Monitoring

| Watch | Alert when |
|---|---|
| `https://<domain>/health`, from outside, every minute | 2 failures in a row |
| Certificate | less than 14 days left |
| Disk and memory of the server | above 80 % |
| Newest backup, both copies | older than 26 hours |
| `docker compose ps` | a container is unhealthy or restarts |
| API log: `ERROR`, answers 5xx | any, grouped |
| `auth_audit_events`: `login_failed`, `login_rate_limited` | unusual numbers |
| PostgreSQL log: statements over 2 s, deadlocks | increasing |

Send the logs to a place that the server cannot change, and keep them as long as the law asks.

## Android release

Create a key with `keytool -genkeypair -v -keystore finex-release.jks -alias finex -keyalg RSA
-keysize 4096 -validity 10000`, and name it in `mobile/android/key.properties` (`storeFile`,
`storePassword`, `keyAlias`, `keyPassword`). Without that file a release build stops; it is never
signed with the debug key. If the key is lost, the installed app can no longer be updated.

    flutter build appbundle --dart-define=FINEX_API_BASE_URL=https://<domain>

**Open decision:** the application ID is still `com.example.mobile`, which Google Play refuses.
It cannot be changed after the first release; a changed ID is another app to the phone.
