#!/bin/bash
# Dumps, restores and restore tests of the shared database server. Runs only in the platform's suite-backup
# container (platform/compose.yaml), which reaches the server through its unix socket and has no network. Use it
# through platform/suite-db.sh.
#
#   loop                     a backup of every database each day at PLATFORM_BACKUP_TIME, and a weekly restore test
#   run                      one backup set now
#   verify                   restore the newest set into a throwaway server and compare the row counts
#   status                   the last backup and restore test; exit 1 when either needs a person
#   dump <app> <folder>      one database into <folder>
#   restore <app> <file>     <file> into a second database, checked, then renamed to <app>
#
# A dump is <file> (pg_dump's custom format) with <file>.rows (rows per table in the dump's own snapshot),
# <file>.info (encoding and locale) and <file>.sha256 (checksums of the three).
set -euo pipefail
umask 077

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=platform/names.sh
source "$here/names.sh"

backups=/backup
scratch=/verify
export PGUSER=postgres
export PGHOST="${PGHOST:-/var/run/postgresql}"

die() {
    echo "backup: $*" >&2
    exit 1
}

log() {
    echo "$(date '+%F %T') $*"
}

# SQL from standard input, as the superuser: database, then psql arguments. Nothing an app can create is on the search
# path, or its functions and operators would run as the superuser where they match better than the built-in ones.
sql() {
    local database="$1"
    shift
    PGOPTIONS='-c search_path=pg_catalog -c statement_timeout=0' psql -X -q -At -v ON_ERROR_STOP=1 -d "$database" "$@" -f -
}

# One backup, restore or restore test at a time, across containers: they share the scratch volume.
lock() {
    local file="$scratch/.backup.lock"
    [[ -e "$file" ]] || (umask 000 && : >> "$file")
    exec 9< "$file"
    flock -w 3600 9 || die "another backup or restore has not finished after an hour"
}

# Rows of every table an app owns, one "schema.table|count" line each, in a stable order.
count_sql() {
    cat << 'SQL'
SELECT format('SELECT %L, count(*) FROM ONLY %I.%I', format('%I.%I', n.nspname, c.relname), n.nspname, c.relname)
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'r' AND c.relpersistence <> 't' AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
   AND NOT EXISTS (SELECT FROM pg_depend d
                    WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')
 ORDER BY n.nspname, c.relname
\gexec
SQL
}

# database, file. The row counts and the dump read one exported snapshot, so they agree while the app writes.
dump_into() {
    local database="$1" file="$2"
    rm -f "$file.ok"
    {
        cat << 'SQL'
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY;
SELECT pg_export_snapshot() AS snapshot \gset
\setenv DUMP_SNAPSHOT :snapshot
\setenv DUMP_FILE :file
\setenv PGDATABASE :DBNAME
\o :rows
SQL
        count_sql
        cat << 'SQL'
\o
\! pg_dump -Fc --lock-wait-timeout=10min --snapshot="$DUMP_SNAPSHOT" -f "$DUMP_FILE" && : > "$DUMP_FILE.ok"
COMMIT;
SQL
    } | sql "$database" -v file="$file" -v rows="$file.rows"
    [[ -e "$file.ok" ]] || die "pg_dump of $database failed"
    rm "$file.ok"
    sql "$database" > "$file.info" << 'SQL'
SELECT concat_ws('|', pg_encoding_to_char(encoding), datlocprovider, datcollate, datctype,
                 coalesce(datlocale, ''), coalesce(daticurules, ''))
  FROM pg_database WHERE datname = current_database();
SQL
    (cd "$(dirname "$file")" && sha256sum "${file##*/}"{,.rows,.info} > "${file##*/}.sha256")
}

database_exists() {
    [[ -n "$(sql postgres -v name="$1" <<< "SELECT 1 FROM pg_database WHERE datname = :'name';")" ]]
}

check_file() {
    local file="$1"
    [[ -f "$file" ]] || die "no dump $file"
    if [[ -f "$file.sha256" ]]; then
        (cd "$(dirname "$file")" && sha256sum --check --quiet --strict "${file##*/}.sha256") \
            || die "$file is damaged: its checksum does not match"
    else
        echo "warn  ${file##*/} has no checksum file"
    fi
    pg_restore --list "$file" > /dev/null || die "$file is not a dump pg_restore can read"
}

# app, file, new database. The data is loaded as the app's own role, signed in as itself: a dump holds code an app
# wrote (defaults, checks, index expressions), and that must never run as the superuser.
restore_into() {
    local app="$1" file="$2" target="$3" info encoding provider collate ctype locale rules name list extensions=""
    check_file "$file"
    if [[ -s "$file.info" ]]; then
        info="$(< "$file.info")"
    else
        info="$(sql postgres -v name="$app" << 'SQL'
SELECT concat_ws('|', pg_encoding_to_char(encoding), datlocprovider, datcollate, datctype,
                 coalesce(datlocale, ''), coalesce(daticurules, ''))
  FROM pg_database WHERE datname = :'name';
SQL
        )"
    fi
    IFS='|' read -r encoding provider collate ctype locale rules <<< "$info"

    # Only a superuser can install most extensions: those of the dump, and those the live database has now.
    extensions="$(pg_restore --list "$file" | sed -n 's/^[0-9]*; [0-9]* [0-9]* EXTENSION - \([^ ]*\).*/\1/p')"
    if database_exists "$app"; then
        extensions+=$'\n'"$(sql "$app" <<< "SELECT extname FROM pg_extension WHERE extname <> 'plpgsql';")"
    fi
    extensions="$(sort -u <<< "$extensions" | sed '/^$/d;/^plpgsql$/d')"
    for name in $extensions; do
        grep -q "^$name=" "$here/VERSIONS" || die "$file needs extension $name, which the shared server does not allow"
    done

    sql postgres -v app="$app" -v target="$target" -v encoding="${encoding:-}" -v provider="${provider:-}" \
        -v collate="${collate:-}" -v ctype="${ctype:-}" -v locale="${locale:-}" -v rules="${rules:-}" << 'SQL'
SELECT format('CREATE DATABASE %I OWNER %I TEMPLATE template0', :'target', :'app')
    || CASE WHEN :'encoding' = '' THEN ''
            ELSE format(' ENCODING %L LOCALE_PROVIDER %s LC_COLLATE %L LC_CTYPE %L', :'encoding',
                        CASE :'provider' WHEN 'i' THEN 'icu' WHEN 'b' THEN 'builtin' ELSE 'libc' END,
                        :'collate', :'ctype') END
    || CASE :'provider' WHEN 'i' THEN format(' ICU_LOCALE %L', :'locale')
                        WHEN 'b' THEN format(' BUILTIN_LOCALE %L', :'locale') ELSE '' END
    || CASE WHEN :'rules' = '' THEN '' ELSE format(' ICU_RULES %L', :'rules') END
\gexec
REVOKE ALL ON DATABASE :"target" FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE :"target" TO :"app";
SQL
    for name in $extensions; do
        sql "$target" -v ext="$name" \
            <<< 'SET client_min_messages = warning; CREATE EXTENSION IF NOT EXISTS :"ext" WITH SCHEMA public CASCADE;'
    done

    list="$(mktemp)"
    pg_restore --list "$file" | sed '/^[0-9]*; [0-9]* [0-9]* \(COMMENT - \)\{0,1\}EXTENSION /d' > "$list"
    pg_restore --username="$app" --dbname="$target" --no-owner --no-privileges --exit-on-error \
        --use-list="$list" "$file" || die "pg_restore of $file failed"
    rm -f "$list"
    sql "$target" <<< "ANALYZE;"

    if [[ -f "$file.rows" ]]; then
        diff <(cat "$file.rows") <(count_sql | sql "$target") \
            || die "the rows of $file do not match: the lines above show the dump (<) and the restore (>)"
    else
        echo "warn  ${file##*/} has no row counts: they were not compared"
    fi
}

# The live database makes way for the restored one and is kept, closed to connections.
swap_in() {
    local app="$1" target="$2" old
    old="${app:0:40}_old_$(date -u +%Y%m%d%H%M%S)"
    if ! database_exists "$app"; then
        sql postgres -v app="$app" -v target="$target" <<< 'ALTER DATABASE :"target" RENAME TO :"app";'
        return
    fi
    # Settings of a database (ALTER DATABASE ... SET) are not in a dump.
    sql postgres -v app="$app" -v target="$target" > /dev/null << 'SQL'
SELECT format('SELECT set_config(%L, %L, false)', split_part(c, '=', 1), substr(c, strpos(c, '=') + 1)),
       CASE WHEN s.setrole = 0 THEN format('ALTER DATABASE %I SET %s FROM CURRENT', :'target', split_part(c, '=', 1))
            ELSE format('ALTER ROLE %I IN DATABASE %I SET %s FROM CURRENT', :'app', :'target', split_part(c, '=', 1))
       END
  FROM pg_db_role_setting s JOIN pg_database d ON d.oid = s.setdatabase, unnest(s.setconfig) AS c
 WHERE d.datname = :'app'
\gexec
SQL
    if ! sql postgres -v app="$app" -v target="$target" -v old="$old" > /dev/null << 'SQL'
ALTER DATABASE :"app" ALLOW_CONNECTIONS false;
SELECT pg_terminate_backend(pid, 30000) FROM pg_stat_activity WHERE datname = :'app';
BEGIN;
ALTER DATABASE :"app" RENAME TO :"old";
ALTER DATABASE :"target" RENAME TO :"app";
COMMIT;
SQL
    then
        sql postgres -v app="$app" <<< 'ALTER DATABASE :"app" ALLOW_CONNECTIONS true;'
        die "could not rename the databases: $app is unchanged"
    fi
    echo "the database that was there is kept as $old, closed to connections; drop it when you are sure:"
    echo "  DROP DATABASE $old;"
}

drop_database() {
    sql postgres -v name="$1" \
        <<< 'SET client_min_messages = warning; DROP DATABASE IF EXISTS :"name" WITH (FORCE);'
}

cmd_restore() {
    local app="$1" file="$2" role
    valid_app_name "$app" || die "not an app name: '$app'"
    [[ -f "$file" ]] || die "no dump $file"
    lock
    role="$(sql postgres -v name="$app" <<< "SELECT rolsuper FROM pg_roles WHERE rolname = :'name';")"
    [[ -n "$role" ]] || die "there is no role $app: platform/suite-db.sh provision $app, then restore"
    [[ "$role" == f ]] || die "role $app is a superuser, so it is not an app's role"
    # Not local: the EXIT trap reads it after this function has returned.
    restoring="${app:0:50}_restoring"
    drop_database "$restoring"
    trap 'drop_database "$restoring"' EXIT
    restore_into "$app" "$file" "$restoring"
    swap_in "$app" "$restoring"
    trap - EXIT
    echo "restored $app from ${file##*/}"
}

cmd_dump() {
    local app="$1" folder="$2" file
    valid_app_name "$app" || die "not an app name: '$app'"
    lock
    database_exists "$app" || die "there is no database $app"
    file="$folder/$app-$(date -u +%Y%m%dT%H%M%SZ).dump"
    trap 'rm -f "$file"{,.rows,.info,.sha256,.ok}' EXIT
    dump_into "$app" "$file"
    trap - EXIT
    echo "dumped $app to ${file##*/}"
}

# The value of a key in status/<name>; empty when there is none.
status_value() {
    [[ -f "$backups/status/$1" ]] || return 0
    sed -n "s/^$2=//p" "$backups/status/$1"
}

# name, result (ok or failed), backup set, detail
write_status() {
    local ok_time
    ok_time="$(status_value "$1" ok_time)"
    [[ "$2" != ok ]] || ok_time="$(date +%s)"
    mkdir -p "$backups/status"
    printf 'time=%s\nok_time=%s\nresult=%s\nset=%s\ndetail=%s\n' "$(date +%s)" "$ok_time" "$2" "$3" "$4" \
        > "$backups/status/$1.new"
    mv "$backups/status/$1.new" "$backups/status/$1"
}

require_folder() {
    [[ -d "$backups" && -w "$backups" ]] \
        || die "no writable backup folder: set PLATFORM_BACKUP_DIR to a folder of yours"
}

# folder, how many to keep: names start with a date, so the oldest sort first.
prune() {
    local sets=() index
    shopt -s nullglob
    sets=("$1"/2*)
    shopt -u nullglob
    for ((index = 0; index < ${#sets[@]} - $2; index++)); do
        rm -rf -- "${sets[index]}"
    done
}

cmd_run() {
    local stamp part week database databases failed=()
    local keep_daily="${PLATFORM_BACKUP_KEEP_DAILY:-14}" keep_weekly="${PLATFORM_BACKUP_KEEP_WEEKLY:-8}"
    [[ "$keep_daily" =~ ^[1-9][0-9]*$ && "$keep_weekly" =~ ^[1-9][0-9]*$ ]] \
        || die "PLATFORM_BACKUP_KEEP_DAILY and _WEEKLY take a number of 1 or more"
    require_folder
    lock
    mkdir -p "$backups/daily" "$backups/weekly"
    rm -rf -- "$backups"/daily/.partial-* "$backups"/weekly/.partial-*
    stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    while [[ -e "$backups/daily/$stamp" ]]; do
        sleep 1
        stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    done
    part="$backups/daily/.partial-$stamp"
    mkdir "$part"

    # pg_dump leaves roles out; this file holds their password hashes.
    pg_dumpall --globals-only -f "$part/globals.sql" || failed+=(globals)
    if databases="$(sql postgres << 'SQL'
SELECT datname FROM pg_database
 WHERE datallowconn AND NOT datistemplate AND datname <> 'postgres' AND datname !~ '_restoring$'
 ORDER BY datname;
SQL
    )"; then
        while IFS= read -r database; do
            [[ -n "$database" ]] || continue
            # The name becomes a file name, and psql reads a name with "=" as a connection string.
            if [[ ! "$database" =~ ^[A-Za-z0-9_][A-Za-z0-9_-]*$ ]]; then
                log "no backup of '$database': the job takes names of letters, digits, _ and - only"
                failed+=("$database")
            elif ! "$here/backup.sh" dump-into "$database" "$part/$database.dump"; then
                rm -f "$part/$database.dump"{,.rows,.info,.sha256,.ok}
                failed+=("$database")
            fi
        done <<< "$databases"
    else
        failed+=(list-of-databases)
    fi
    mv "$part" "$backups/daily/$stamp"

    if ((${#failed[@]} > 0)); then
        # Nothing old is deleted after a failure: an older set may hold the last good dump.
        write_status backup failed "$stamp" "${failed[*]}"
        die "backup $stamp failed for: ${failed[*]}"
    fi
    week="$(date -u +%G-W%V)"
    if [[ ! -e "$backups/weekly/$week" ]]; then
        # Hard links take no space; a filesystem without them gets a copy.
        cp -al "$backups/daily/$stamp" "$backups/weekly/.partial-$week" 2> /dev/null || {
            rm -rf -- "$backups/weekly/.partial-$week"
            cp -a "$backups/daily/$stamp" "$backups/weekly/.partial-$week"
        }
        mv "$backups/weekly/.partial-$week" "$backups/weekly/$week"
    fi
    prune "$backups/daily" "$keep_daily"
    prune "$backups/weekly" "$keep_weekly"
    write_status backup ok "$stamp" ""
    log "backup $stamp done"
}

stop_throwaway() {
    pg_ctl -D "$work/data" -m immediate stop > /dev/null 2>&1 || true
    rm -rf -- "$work"
}

# A server of its own in the scratch volume, listening on a socket only; PGHOST then points at it.
start_throwaway() {
    local library
    rm -rf -- "$scratch"/pg.*
    work="$(mktemp -d "$scratch/pg.XXXXXX")"
    trap stop_throwaway EXIT
    # initdb asks for the name of its user; the host's uid has none here (as the image's own entrypoint does).
    if ! getent passwd "$(id -u)" > /dev/null; then
        printf 'postgres:x:%s:%s::%s:/bin/false\n' "$(id -u)" "$(id -g)" "$work" > "$work/passwd"
        printf 'postgres:x:%s:\n' "$(id -g)" > "$work/group"
        for library in /usr/lib/*/libnss_wrapper.so; do
            export LD_PRELOAD="$library"
        done
        export NSS_WRAPPER_PASSWD="$work/passwd" NSS_WRAPPER_GROUP="$work/group"
    fi
    initdb -D "$work/data" -U postgres --auth=trust --no-sync > /dev/null
    # The server must not inherit the lock.
    pg_ctl -D "$work/data" -l "$work/log" -w -t 300 start -o "-k $work -c listen_addresses= \
        -c shared_preload_libraries=vchord,pg_textsearch -c fsync=off" 9<&- > /dev/null \
        || die "the throwaway server did not start: $(tail -n 5 "$work/log")"
    export PGHOST="$work"
}

cmd_verify() {
    local sets=() set_folder file database dumps=0 failed=()
    require_folder
    lock
    shopt -s nullglob
    sets=("$backups"/daily/2*)
    ((${#sets[@]} > 0)) || die "no backup set to test"
    set_folder="${sets[-1]}"
    start_throwaway
    for file in "$set_folder"/*.dump; do
        database="${file##*/}"
        database="${database%.dump}"
        dumps=$((dumps + 1))
        sql postgres -v name="$database" <<< 'CREATE ROLE :"name" LOGIN;'
        if [[ -f "$file.rows" && -f "$file.sha256" ]] \
            && "$here/backup.sh" restore-into "$database" "$file" "$database"; then
            log "restored $database: the row counts match"
        else
            failed+=("$database")
        fi
        drop_database "$database" || failed+=("$database")
    done
    shopt -u nullglob
    if ((${#failed[@]} > 0 || dumps == 0)); then
        write_status verify failed "${set_folder##*/}" "${failed[*]:-the set holds no dump}"
        die "restore test of ${set_folder##*/} failed for: ${failed[*]:-the set holds no dump}"
    fi
    write_status verify ok "${set_folder##*/}" "$dumps databases"
    log "restore test of ${set_folder##*/} passed: $dumps databases"
}

# label, status file, hours before a good result is too old, 1 when "never" needs a person
report() {
    local result ok_time age
    result="$(status_value "$2" result)"
    ok_time="$(status_value "$2" ok_time)"
    if [[ -z "$result" ]]; then
        echo "$1: none yet"
        return "$4"
    fi
    age=""
    [[ -z "$ok_time" ]] || age=$((($(date +%s) - ok_time) / 3600))
    echo "$1: last $result ($(status_value "$2" set) $(status_value "$2" detail)); last good ${age:-never}${age:+ h ago}"
    [[ "$result" == ok && -n "$age" ]] && ((age < $3))
}

cmd_status() {
    local healthy=0
    [[ -d "$backups" ]] || die "no backup folder: set PLATFORM_BACKUP_DIR"
    report backup backup "${PLATFORM_BACKUP_MAX_AGE_HOURS:-26}" 1 || healthy=1
    # The first restore test follows the first backup, so none yet is not a fault.
    report "restore test" verify 192 0 || healthy=1
    return "$healthy"
}

# True when status/<name> has no good result of the last <hours>.
older_than() {
    local ok_time
    ok_time="$(status_value "$1" ok_time)"
    [[ -z "$ok_time" ]] || (($(date +%s) - ok_time >= $2 * 3600))
}

# A failure is in the status file; the schedule goes on.
nightly() {
    "$here/backup.sh" run || log "the backup failed"
    # Weekly, with half a day of slack so that the time of day does not push it to the eighth day.
    if older_than verify 156; then
        "$here/backup.sh" verify || log "the restore test failed"
    fi
}

cmd_loop() {
    local at="${PLATFORM_BACKUP_TIME:-03:00}" now next
    [[ "$at" =~ ^([01][0-9]|2[0-3]):[0-5][0-9]$ ]] || die "PLATFORM_BACKUP_TIME takes HH:MM, not '$at'"
    require_folder
    trap 'exit 0' TERM INT
    # A machine that was off at the hour catches up.
    if older_than backup 24; then
        nightly
    fi
    while true; do
        now="$(date +%s)"
        next="$(date -d "today $at" +%s)"
        ((next > now)) || next="$(date -d "tomorrow $at" +%s)"
        log "next backup at $(date -d "@$next" '+%F %H:%M %Z')"
        sleep "$((next - now))" &
        wait $!
        nightly
    done
}

command="${1:-}"
[[ $# -eq 0 ]] || shift
case "$command:$#" in
    loop:0 | run:0 | verify:0 | status:0) "cmd_$command" ;;
    dump:2 | restore:2) "cmd_$command" "$@" ;;
    # One database, in a process of its own, so that a failure stops it and not the whole set.
    dump-into:2) dump_into "$@" ;;
    restore-into:3) restore_into "$@" ;;
    *) die "usage: backup.sh loop | run | verify | status | dump <app> <folder> | restore <app> <file>" ;;
esac
