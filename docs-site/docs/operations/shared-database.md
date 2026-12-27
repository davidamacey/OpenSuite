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

The shared server has **no backup job yet**, and an app cannot yet be moved to it by command. Use it
for new or throw-away data until both exist, or dump it yourself.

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
in use. It exits with 1 on a problem.

## Settings

Copy `platform/.env.example` to `platform/.env`. The memory values are starting values that have not
been measured under load; lower them on a small machine.

## Passwords

`platform/secrets/` is git-ignored and holds one file per app and the superuser's. Give an app its own
file only. No app is ever given the superuser's password.

## Stop or remove it

```bash
docker compose --project-directory platform -f platform/compose.yaml down
```

The data stays in the volume `opensuite-platform_pgdata`. `down -v` deletes it, with the databases of
every app that joined.
