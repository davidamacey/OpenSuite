# shellcheck shell=bash
# Sourced by platform/suite-db.sh (on the host) and platform/backup.sh (in the backup container).

# A role and database name an app may have on the shared server.
valid_app_name() {
    [[ "$1" =~ ^[a-z][a-z0-9_]{1,62}$ && ! "$1" =~ ^(pg_|template) && "$1" != postgres && "$1" != public ]]
}
