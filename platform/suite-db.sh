#!/bin/bash
# The suite's shared PostgreSQL server: one database and one role for each app that joins. Sharing is opt-in; nothing
# here reads or changes an app's own server.
#
#   platform/suite-db.sh up                  make the networks and the superuser's password, start the server
#   platform/suite-db.sh provision <app>     the app's role, database, extensions and password file; can be repeated
#       --needs FILE        what the app needs (default: platform/apps/<app>.needs)
#       --locale NAME       locale of a database that is created now (default: the server's)
#       --reset-password    make a new password; the app must then be given it again
#   platform/suite-db.sh check               versions, isolation, connections and backups; exit 1 on a problem
#   platform/suite-db.sh dump <app> [DIR]    one database into DIR (default: <backup folder>/manual)
#   platform/suite-db.sh restore <app> FILE  FILE into a second database, checked, then renamed to <app>
#   platform/suite-db.sh backup              a backup set of every database now
#   platform/suite-db.sh verify              restore the newest set into a throwaway server
#   platform/suite-db.sh status              the last backup and restore test; exit 1 when one needs a person
#
# Settings: platform/.env (platform/.env.example). COMPOSE_PROJECT_NAME runs a second, separate server.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=platform/names.sh
source "$here/names.sh"
compose=(docker compose --project-directory "$here" -f "$here/compose.yaml")
failures=0

die() {
    echo "suite-db: $*" >&2
    exit 1
}

usage() {
    echo "usage: platform/suite-db.sh up | check | backup | verify | status | dump <app> [DIR] | restore <app> FILE" >&2
    echo "       platform/suite-db.sh provision <app> [--needs FILE] [--locale NAME] [--reset-password]" >&2
    exit 2
}

# The value compose would use: the shell's environment, then platform/.env.
setting() {
    local value
    value="$(sed -n "s/^$1=//p" <<< "$resolved" | tail -n 1)"
    printf '%s' "${value:-$2}"
}

load_settings() {
    resolved="$("${compose[@]}" config --environment)" || die "docker compose cannot read platform/compose.yaml"
    secrets_dir="$(setting PLATFORM_SECRETS_DIR ./secrets)"
    [[ "$secrets_dir" == /* ]] || secrets_dir="$here/${secrets_dir#./}"
    db_network="$(setting SUITE_DB_NETWORK suite-db)"
    api_network="$(setting SUITE_API_NETWORK open-suite)"
    # The backup job writes files as the user who runs this, under sudo too.
    PLATFORM_BACKUP_USER="$(setting PLATFORM_BACKUP_USER "${SUDO_UID:-$(id -u)}:${SUDO_GID:-$(id -g)}")"
    export PLATFORM_BACKUP_USER
    backup_dir="$(setting PLATFORM_BACKUP_DIR "")"
    if [[ -n "$backup_dir" ]]; then
        [[ "$backup_dir" == /* ]] || die "PLATFORM_BACKUP_DIR takes a full path, not '$backup_dir'"
        compose+=(-f "$here/compose.backup.yaml")
    fi
}

require_backup_dir() {
    [[ -n "$backup_dir" ]] || die "PLATFORM_BACKUP_DIR is not set: name the backup folder in platform/.env"
    [[ -d "$backup_dir" ]] || die "the backup folder $backup_dir does not exist (is its disk mounted?)"
    [[ "$PLATFORM_BACKUP_USER" != 0:* ]] || die "the backup job cannot run as root: set PLATFORM_BACKUP_USER=uid:gid"
}

# platform/backup.sh in a container of its own that is removed afterwards. Arguments of `docker compose run`
# (mounts), then "--", then those of the script.
backup_tool() {
    local options=()
    while [[ "$1" != -- ]]; do
        options+=("$1")
        shift
    done
    shift
    timeout 86400 "${compose[@]}" --profile backup run --rm --no-deps -T "${options[@]}" suite-backup "$@"
}

# A random password in a file only its owner reads; written whole or not at all.
write_password() {
    local path="$1" value
    value="$(head -c 32 /dev/urandom | od -An -v -tx1 | tr -d ' \n')"
    (umask 077 && printf '%s\n' "$value" > "$path.new")
    chmod 600 "$path.new"
    mv "$path.new" "$path"
}

make_secrets_dir() {
    mkdir -p "$secrets_dir"
    chmod 700 "$secrets_dir"
}

# name, internal (true or false)
ensure_network() {
    local internal
    if internal="$(docker network inspect -f '{{.Internal}}' "$1" 2> /dev/null)"; then
        [[ "$2" != true || "$internal" == true ]] \
            || die "network $1 exists and is not internal: remove it, or name another in SUITE_DB_NETWORK"
    elif [[ "$2" == true ]]; then
        docker network create --internal "$1" > /dev/null
    else
        docker network create "$1" > /dev/null
    fi
}

require_running() {
    local id
    id="$("${compose[@]}" ps --status running -q suite-postgres)"
    [[ -n "$id" ]] || die "the shared server is not running: platform/suite-db.sh up"
}

# SQL from standard input, as the superuser over the container's own socket: database, then psql arguments. Nothing an
# app can create is on the search path, or its functions and operators would run as the superuser where they match
# better than the built-in ones.
super_sql() {
    local database="$1"
    shift
    timeout 600 "${compose[@]}" exec -T -e 'PGOPTIONS=-c search_path=pg_catalog' suite-postgres \
        psql -X -q -At -v ON_ERROR_STOP=1 -U postgres -d "$database" "$@" -f -
}

# Signs in over the network with the password of a file, as an app does: role, database, password file.
try_login() {
    timeout 60 "${compose[@]}" exec -T suite-postgres sh -c \
        'IFS= read -r PGPASSWORD; export PGPASSWORD; exec psql -X -At -w -h suite-postgres -U "$1" -d "$2" -c "SELECT 1"' \
        sh "$1" "$2" < "$3" 2>&1
}

# What platform/VERSIONS states for "postgres" or an extension; empty when it is not offered.
offered() {
    sed -n "s/^$1=//p" "$here/VERSIONS"
}

# have, wanted
version_at_least() {
    [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n 1)" == "$2" ]]
}

# Reads an app's needs file into `connections` and `extensions`, and refuses what this server does not offer.
# The file is parsed, never sourced: it may come from another repository.
read_needs() {
    local file="$1" line key value name minimum have
    [[ -f "$file" ]] || die "no needs file $file (give one with --needs)"
    connections=""
    extensions=()
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%%#*}"
        line="${line%"${line##*[![:space:]]}"}"
        [[ -n "$line" ]] || continue
        [[ "$line" == *=* ]] || die "$file: not 'key=value': $line"
        key="${line%%=*}"
        value="${line#*=}"
        case "$key" in
            postgres)
                have="$(offered postgres)"
                [[ "$value" =~ ^[0-9]+$ ]] || die "$file: postgres= takes a major version"
                ((value <= have)) || die "$app needs PostgreSQL $value; this server is $have"
                ;;
            connections)
                [[ "$value" =~ ^[1-9][0-9]{0,2}$ ]] || die "$file: connections= takes 1 to 999"
                connections="$value"
                ;;
            extension)
                name="${value%% *}"
                minimum="${value#"$name"}"
                minimum="${minimum# }"
                [[ "$name" =~ ^[a-z][a-z0-9_-]*$ && "$name" != postgres ]] || die "$file: not an extension name: $name"
                have="$(offered "$name")"
                [[ -n "$have" ]] || die "$app needs extension $name, which the shared server does not offer"
                [[ -z "$minimum" ]] || version_at_least "$have" "$minimum" \
                    || die "$app needs $name $minimum or newer; the server offers $have"
                extensions+=("$name")
                ;;
            *) die "$file: unknown key '$key'" ;;
        esac
    done < "$file"
    [[ -n "$connections" ]] || die "$file: no connections= line"
}

cmd_up() {
    [[ $# -eq 0 ]] || usage
    load_settings
    [[ -z "$backup_dir" ]] || require_backup_dir
    make_secrets_dir
    [[ -s "$secrets_dir/superuser_password" ]] || write_password "$secrets_dir/superuser_password"
    ensure_network "$db_network" true
    ensure_network "$api_network" false
    timeout 1800 "${compose[@]}" up -d --build --wait --wait-timeout 600
    # PUBLIC may connect to any database by default, these two included.
    super_sql postgres <<< "REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC;"
    echo "the shared server is up: suite-postgres:5432 on network $db_network"
    if [[ -n "$backup_dir" ]]; then
        # Not waited for: the first backup of large databases takes a while.
        timeout 600 "${compose[@]}" --profile backup up -d suite-backup
        echo "the backup job writes to $backup_dir; see it with: platform/suite-db.sh status"
    else
        echo "warn  no backups: PLATFORM_BACKUP_DIR is not set"
    fi
}

cmd_provision() {
    local needs="" locale="" reset=false set_password=false
    local password_file password state found=() available name
    app=""
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --needs)
                [[ $# -ge 2 ]] || usage
                needs="$2"
                shift 2
                ;;
            --locale)
                [[ $# -ge 2 ]] || usage
                locale="$2"
                shift 2
                ;;
            --reset-password)
                reset=true
                shift
                ;;
            -*) usage ;;
            *)
                [[ -z "$app" ]] || usage
                app="$1"
                shift
                ;;
        esac
    done
    [[ -n "$app" ]] || usage
    valid_app_name "$app" || die "not an app name: '$app' (lower case letters, digits and _)"
    [[ -z "$locale" || "$locale" =~ ^[A-Za-z0-9_.@-]+$ ]] || die "not a locale name: $locale"
    read_needs "${needs:-$here/apps/$app.needs}"
    load_settings
    require_running

    # Everything that can refuse runs before anything changes.
    state="$(
        super_sql postgres -v name="$app" << 'SQL'
SELECT coalesce((SELECT CASE WHEN rolsuper THEN 'superuser' ELSE 'role' END FROM pg_roles WHERE rolname = :'name'), 'none');
SELECT coalesce((SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname = :'name'), '');
SELECT current_setting('server_version_num')::int / 10000;
SQL
    )"
    mapfile -t found <<< "$state"
    [[ "${found[0]}" != superuser ]] || die "role $app is a superuser, so it is not an app's role"
    [[ -z "${found[1]}" || "${found[1]}" == "$app" ]] || die "database $app belongs to ${found[1]}: not taking it over"
    [[ "${found[2]}" == "$(offered postgres)" ]] || die "the server is PostgreSQL ${found[2]}, VERSIONS says otherwise"
    available="$(super_sql postgres <<< "SELECT name FROM pg_available_extensions;")"
    for name in "${extensions[@]}"; do
        grep -qxF "$name" <<< "$available" || die "the server's image has no extension $name: run 'up' again"
    done

    make_secrets_dir
    password_file="$secrets_dir/${app}_db_password"
    if [[ "${found[0]}" == none || "$reset" == true ]]; then
        set_password=true
    elif [[ ! -s "$password_file" ]]; then
        die "role $app exists but $password_file is missing; --reset-password makes a new one"
    fi
    [[ -s "$password_file" && "$reset" == false ]] || write_password "$password_file"
    password="$(< "$password_file")"
    [[ "$password" =~ ^[A-Za-z0-9_-]+$ ]] || die "$password_file does not hold a password of this tool"

    # The password reaches psql on standard input, never as an argument, and no log or statistics view keeps it.
    super_sql postgres -v name="$app" -v limit="$connections" -v locale="$locale" -v set_password="$set_password" << SQL
SET log_statement = 'none';
SET log_min_error_statement = 'panic';
SET log_min_duration_statement = -1;
SET pg_stat_statements.track_utility = off;
\\set password '$password'
SELECT format('CREATE ROLE %I LOGIN', :'name')
 WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'name') \\gexec
ALTER ROLE :"name" LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT :limit;
\\if :set_password
ALTER ROLE :"name" PASSWORD :'password';
\\endif
SELECT format('CREATE DATABASE %I OWNER %I TEMPLATE template0', :'name', :'name')
       || CASE WHEN :'locale' <> '' THEN format(' LOCALE %L', :'locale') ELSE '' END
 WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \\gexec
REVOKE ALL ON DATABASE postgres, template1 FROM PUBLIC;
REVOKE ALL ON DATABASE :"name" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"name" TO :"name";
SQL
    # Only the superuser can install these; the app's own migrations then find them there.
    for name in "${extensions[@]}"; do
        super_sql "$app" -v ext="$name" <<< 'SET client_min_messages = warning; CREATE EXTENSION IF NOT EXISTS :"ext" WITH SCHEMA public CASCADE;'
    done

    echo "provisioned $app: role and database $app, $connections connections, extensions: ${extensions[*]:-none}"
    echo "server suite-postgres:5432 on network $db_network; password in $password_file"
}

fail() {
    echo "FAIL  $*"
    failures=$((failures + 1))
}

check_versions() {
    local major available name version
    major="$(super_sql postgres <<< "SELECT current_setting('server_version_num')::int / 10000;")"
    [[ "$major" == "$(offered postgres)" ]] || fail "server is PostgreSQL $major, VERSIONS says $(offered postgres)"
    available="$(super_sql postgres <<< "SELECT name || '=' || default_version FROM pg_available_extensions;")"
    while IFS='=' read -r name version; do
        [[ -n "$name" && "$name" != \#* && "$name" != postgres ]] || continue
        grep -qxF "$name=$version" <<< "$available" || fail "the server does not offer $name $version (VERSIONS)"
    done < "$here/VERSIONS"
    echo "ok    PostgreSQL $major"
}

# What the catalogs say about every login role but the superuser. Each line printed is a breach.
check_grants() {
    local breaches line
    breaches="$(
        super_sql postgres << 'SQL'
WITH app AS (SELECT * FROM pg_roles WHERE rolcanlogin AND rolname <> 'postgres' AND rolname !~ '^pg_')
SELECT format('role %s may act as superuser, create databases or roles, replicate or bypass row security', rolname)
  FROM app WHERE rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls
UNION ALL
SELECT format('role %s has no connection limit', rolname) FROM app WHERE rolconnlimit < 0
UNION ALL
SELECT format('role %s is a member of %s', app.rolname, pg_get_userbyid(m.roleid))
  FROM app JOIN pg_auth_members m ON m.member = app.oid
UNION ALL
SELECT format('role %s may connect to database %s', app.rolname, d.datname)
  FROM app CROSS JOIN pg_database d
 WHERE d.datallowconn AND d.datname <> app.rolname AND has_database_privilege(app.oid, d.oid, 'CONNECT');
SQL
    )"
    if [[ -z "$breaches" ]]; then
        echo "ok    no app role has a server-wide right or may connect to another database"
        return
    fi
    while IFS= read -r line; do
        fail "$line"
    done <<< "$breaches"
}

# app, every database that takes connections
check_app() {
    local app="$1" installed line name version password_file database answer
    shift
    installed="$(super_sql "$app" <<< "SELECT extname || '=' || extversion FROM pg_extension WHERE extname <> 'plpgsql';")"
    while IFS='=' read -r name version; do
        [[ -n "$name" ]] || continue
        line="$(offered "$name")"
        if [[ -z "$line" ]]; then
            fail "database $app has extension $name, which is not allowed on the shared server"
        elif [[ "$line" != "$version" ]]; then
            echo "warn  database $app has $name $version, the server offers $line (ALTER EXTENSION ... UPDATE)"
        fi
    done <<< "$installed"

    password_file="$secrets_dir/${app}_db_password"
    if [[ ! -s "$password_file" ]]; then
        echo "warn  $app has no password file here: its sign-in was not tried"
        return
    fi
    for database in "$@"; do
        if answer="$(try_login "$app" "$database" "$password_file")"; then
            [[ "$database" == "$app" ]] || fail "the password of $app opens database $database"
        elif [[ "$answer" == *"too many connections"* ]]; then
            echo "warn  $app is at its connection limit: sign-in to $database was not tried"
        elif [[ "$database" == "$app" ]]; then
            fail "the password of $app does not open its own database: $answer"
        elif [[ "$answer" != *"permission denied for database"* ]]; then
            fail "sign-in of $app to $database failed for another reason than the missing right: $answer"
        fi
    done
    echo "ok    $app: sign-in tried on every database"
}

check_connections() {
    local report line
    report="$(
        super_sql postgres << 'SQL'
SELECT format('%s %s of %s connections', r.rolname, count(a.pid), r.rolconnlimit)
  FROM pg_roles r LEFT JOIN pg_stat_activity a ON a.usename = r.rolname
 WHERE r.rolcanlogin AND r.rolname <> 'postgres' AND r.rolname !~ '^pg_'
 GROUP BY r.rolname, r.rolconnlimit ORDER BY r.rolname;
SELECT format('all %s of %s connections', count(*), current_setting('max_connections'))
  FROM pg_stat_activity WHERE backend_type = 'client backend';
SELECT format('warn the limits of the app roles add up to %s, more than the server has for them', sum(rolconnlimit))
  FROM pg_roles WHERE rolcanlogin AND rolname <> 'postgres' AND rolconnlimit > 0
HAVING sum(rolconnlimit) > current_setting('max_connections')::int
       - current_setting('superuser_reserved_connections')::int;
SQL
    )"
    while IFS= read -r line; do
        if [[ "$line" == warn\ * ]]; then
            echo "warn  ${line#warn }"
        else
            echo "info  $line"
        fi
    done <<< "$report"
}

check_backups() {
    local report line kept
    kept="$(super_sql postgres <<< "SELECT datname FROM pg_database WHERE NOT datallowconn AND datname ~ '_old_';")"
    for line in $kept; do
        echo "info  database $line is kept from a restore; drop it when you are sure"
    done
    if [[ -z "$backup_dir" ]]; then
        echo "warn  no backups: PLATFORM_BACKUP_DIR is not set"
    elif report="$(backup_tool -- status 2>&1)"; then
        echo "ok    backups:"
        echo "$report"
    else
        fail "backups need a look:"
        echo "$report"
    fi
}

cmd_backup() {
    [[ $# -eq 0 ]] || usage
    load_settings
    require_backup_dir
    require_running
    backup_tool -- run
}

cmd_verify() {
    [[ $# -eq 0 ]] || usage
    load_settings
    require_backup_dir
    require_running
    backup_tool -- verify
}

cmd_status() {
    [[ $# -eq 0 ]] || usage
    load_settings
    require_backup_dir
    backup_tool -- status
}

# A folder that `docker compose run -v` can mount: its full path, without a colon.
mountable() {
    local folder
    folder="$(cd "$1" 2> /dev/null && pwd)" || die "no folder $1"
    [[ "$folder" != *:* ]] || die "a folder with a colon in its path cannot be mounted: $folder"
    printf '%s' "$folder"
}

cmd_dump() {
    local folder
    [[ $# -eq 1 || $# -eq 2 ]] || usage
    load_settings
    require_running
    if [[ $# -eq 2 ]]; then
        folder="$(mountable "$2")"
        [[ "$PLATFORM_BACKUP_USER" != 0:* ]] || die "set PLATFORM_BACKUP_USER=uid:gid to dump as root"
    else
        require_backup_dir
        (umask 077 && mkdir -p "$backup_dir/manual")
        folder="$(mountable "$backup_dir/manual")"
    fi
    backup_tool -v "$folder:/out" -- dump "$1" /out
    echo "in $folder"
}

cmd_restore() {
    local folder
    [[ $# -eq 2 ]] || usage
    [[ -f "$2" ]] || die "no dump $2"
    load_settings
    require_running
    folder="$(mountable "$(dirname "$2")")"
    backup_tool -v "$folder:/in:ro" -- restore "$1" "/in/$(basename "$2")"
}

cmd_check() {
    [[ $# -eq 0 ]] || usage
    local apps=() databases=() name
    load_settings
    require_running
    check_versions
    check_grants
    mapfile -t apps < <(
        super_sql postgres <<< "SELECT d.datname FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba
            WHERE r.rolcanlogin AND r.rolname = d.datname AND r.rolname <> 'postgres' ORDER BY 1;"
    )
    mapfile -t databases < <(super_sql postgres <<< "SELECT datname FROM pg_database WHERE datallowconn ORDER BY 1;")
    ((${#databases[@]} > 0)) || fail "no list of databases"
    for name in "${apps[@]}"; do
        [[ -z "$name" ]] || check_app "$name" "${databases[@]}"
    done
    check_connections
    check_backups
    ((failures == 0)) || die "check: $failures problem(s)"
}

case "${1:-}" in
    up | provision | check | backup | verify | status | dump | restore)
        command="$1"
        shift
        "cmd_$command" "$@"
        ;;
    *) usage ;;
esac
