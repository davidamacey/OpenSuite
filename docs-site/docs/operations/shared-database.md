---
sidebar_position: 2
---

# Shared database server

If you run several apps of the suite, they can share one PostgreSQL server instead of running one
each. **This is opt-in.** Every app, OpenSuite included, keeps its own server unless you change that,
and nothing here reads or changes an app's own server.

Each app that joins gets its own database and its own role. A role can connect to its own database
only. It cannot create databases or roles, or reach another database from its own. Redis, files and
tables are not shared.

:::caution

The shared server makes **no backup until you name a folder** for them ([Backups](#backups)), and an
app cannot yet be moved to it by command.

:::

## Start it

```bash
platform/suite-db.sh up
```

This builds the image, creates two Docker networks if they are missing (`suite-db`, internal, for the
database and its clients; `open-suite`, for the apps' APIs), writes the superuser's password to
`platform/secrets/` and starts `suite-postgres`. No port is published on the host. The server is a
compose project of its own, `opensuite-platform`, so updating an app never restarts it.

## Give an app its database

```bash
platform/suite-db.sh provision openpapers
```

It creates the role and the database, installs the extensions the app needs (only a superuser can
install some of them) and writes the app's password to `platform/secrets/openpapers_db_password`,
readable by you only. Running it again changes nothing.

What an app needs is stated in `platform/apps/<app>.needs`, or in a file of the app's own given with
`--needs`:

```text
postgres=18
connections=40
extension=vchord 1.5.0
```

The command refuses, before changing anything, a need that the server cannot meet, a database that
belongs to someone else, and a role whose password file is gone (`--reset-password` makes a new one).

The app then connects to `suite-postgres:5432` on the `suite-db` network with that password. The apps
do not ship an overlay for this yet.

## Check it

```bash
platform/suite-db.sh check
```

It compares the server's versions with `platform/VERSIONS`, looks for any app role that could reach
another database, signs in with every app's password to every database, and reports the connections
in use and the state of the backups. It exits with 1 on a problem.

## Backups

Name a folder in `platform/.env` and start the server again:

```bash
PLATFORM_BACKUP_DIR=/path/to/a/folder
```

```bash
platform/suite-db.sh up
```

There is no default, and the folder is not created: if its disk is not mounted, the job stops and
writes nothing. **Use another disk than the one that holds Docker's volumes**, or one failure takes
the data and the backups.

The job (`suite-backup`, a container with no network) then:

- makes a set in `daily/` each night at `PLATFORM_BACKUP_TIME`, and at once when the last good one is
  more than a day old: a dump of each database, its row counts, its checksums, and `globals.sql`
  with the roles
- copies the first good set of each week into `weekly/`
- keeps the newest 14 daily and 8 weekly sets, and deletes nothing on a night when a dump failed
- once a week restores the newest set into a throwaway server of its own and compares the row count
  of every table

The files are readable by you only. `globals.sql` holds password hashes, and the dumps hold the
apps' data unencrypted.

The restore test unpacks every database in a Docker volume while it runs, so Docker's disk needs that
much free space. On large databases, raise `PLATFORM_BACKUP_MEMORY_LIMIT`.

A dump holds the database only. **Files an app keeps elsewhere are not in it**: use the app's own
backup as well.

```bash
platform/suite-db.sh status          # the last backup and restore test; exit 1 when one needs you
platform/suite-db.sh backup          # a set now
platform/suite-db.sh verify          # a restore test now
platform/suite-db.sh dump openpapers # one database, into manual/ (or: dump openpapers /some/folder)
```

`status` is also the job's health check, so `docker ps` shows it as unhealthy when a backup or a
restore test failed or is too old. OpenSuite's status page does not show it yet.

## Restore

Stop the app, then:

```bash
platform/suite-db.sh restore openpapers /path/to/a/folder/daily/<set>/openpapers.dump
```

The dump is loaded into a second database, as the app's own role, and checked against its checksum
and row counts. Only then is it renamed to the app's name. If any step fails, the live database is
unchanged. The database that was there is kept, closed to connections, under a name ending in
`_old_<time>`; the command prints how to drop it.

The app's role must exist. On a new server:

```bash
platform/suite-db.sh up
platform/suite-db.sh provision openpapers
platform/suite-db.sh restore openpapers /path/to/openpapers.dump
```

Keep `platform/secrets/` somewhere safe as well: with the old password files in place, `provision`
gives the roles the same passwords again.

## Settings

Copy `platform/.env.example` to `platform/.env`. The memory values are starting values that have not
been measured under load; lower them on a small machine. The backup settings are listed there too.

## Passwords

`platform/secrets/` is git-ignored and holds one file per app and the superuser's. Give an app its own
file only. No app is ever given the superuser's password.

## Stop or remove it

```bash
docker compose --project-directory platform -f platform/compose.yaml --profile backup down
```

The data stays in the volume `opensuite-platform_pgdata`. `down -v` deletes it, with the databases of
every app that joined.
