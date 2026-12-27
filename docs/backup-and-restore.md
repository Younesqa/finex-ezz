# Backup and restore

`backend/backup_database.py` writes one encrypted file with the dump, the roles without
passwords and, with `--files`, the pictures of the documents. It checks every file after
writing it. Never redirect `pg_dump` with `>` in Windows PowerShell: that damages the file.

## Once

```powershell
python backup_database.py new-key D:\keys\finex-backup.key
```

Keep a second copy of the key in a password manager or a safe, never with the backups. Without
it no backup can be read. Keep `SECRET_KEY` and `IDEMPOTENCY_ENCRYPTION_KEY` there as well.

## Every day

```powershell
$env:FINEX_BACKUP_DB_URL = 'postgresql://postgres:<password>@127.0.0.1:5433/ezz_finex_db'
python backup_database.py backup --container finex_ezz_db --key-file D:\keys\finex-backup.key `
    --to C:\FinExBackups --offsite E:\FinExBackups --files ..\private_data
```

- `--offsite` is another device: a disk that is taken away, or a folder that a storage service
  copies. The same drive is refused. Without `--offsite` the command ends with an error, so a
  schedule that keeps only one copy is noticed. Two partitions of one disk are not recognised.
- On a server with the PostgreSQL 17 tools leave `--container` out.
- Only administrators and the account that runs the backup may read the folders and the key.
- Schedule it with the Task Scheduler or cron, give the URL to that job only, and raise an
  alert when it ends with an error or the newest file is older than 26 hours.

`python backup_database.py prune DIR` lists what is older than 14 daily, 8 weekly and 24 monthly
backups, and deletes it with `--apply`. It touches only files that this script named. How long
financial records must be kept is for the accountant to decide.

## Checking

`python backup_database.py verify FILE --key-file KEY --container NAME` proves that a file is
complete and readable. Only a restore proves that it works: do one every month, into a new,
empty database, and write down the date and how long it took.

## Restoring

Always into a new, empty database. The names of the application's databases and any database
that holds something are refused; nothing is overwritten.

```powershell
$env:FINEX_RESTORE_DB_URL = 'postgresql://postgres:<password>@127.0.0.1:<port>/finex_restored'
python backup_database.py restore FILE --key-file KEY --container NAME --confirm finex_restored `
    --files-to D:\finex_restored_files
```

Then, before the API uses it:

1. Create `finex_app_login` if the server is new (the statement is at the top of
   `database/finex_app_privileges.sql`; do **not** run the rest) and set its password with
   `\password`. Create the personal logins of the System Owners (`database/finex_system_owner.sql`).
2. With another `SECRET_KEY` than before, run `python -m app.install_actor_key`.
3. Compare: the balance of every cashbox with its last movement, the sum of debits and credits,
   the newest transfer. Only then point `DATABASE_URL` to it. Keep the old database.

## To a point in time

**These backups do not give point-in-time recovery.** They bring back the moment of the last
backup; everything after it is lost. With a daily backup that is up to a day of transactions.

The development server has `wal_level=replica`, which is enough, but `archive_mode=off`. For
production, before real money moves:

1. An archive on another machine, encrypted, that the database server can add to but not delete.
2. pgBackRest (or WAL-G) with a weekly full and daily differential base backup.
3. `archive_mode=on` (needs a restart), the `archive_command` of that tool, and
   `archive_timeout=60s`, so that at most about a minute is lost.
4. An alert on `pg_stat_archiver.failed_count` and on the age of `last_archived_time`. When the
   archive is unreachable, WAL fills the disk.
5. A restore to a chosen time, tried on another server.

The daily encrypted backup stays: it is independent of the PostgreSQL version and the tool.
