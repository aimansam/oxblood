#!/usr/bin/env bash
# Update OxBlood on this server.
#
#   scripts/update.sh                  update to the newest released version
#   scripts/update.sh --check          only say whether there is one
#   scripts/update.sh --to v1.2.3      use one version, or an unreleased commit of main as sha-1a2b3c4
#   scripts/update.sh --back           return to the version used before the last update
#   scripts/update.sh --setup          once per server: the Update page in Settings and a nightly backup (needs root)
#
# An update is refused while an exercise runs. It backs up the database, restarts only the app and checks it; if the
# new version does not come up, the old one returns. The backup is loaded back only when the failed version had
# already changed the database structure. Works on deploy/docker-compose.yml with a published image; see
# docs/operations.md, "Updating".
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${OXBLOOD_ENV_FILE:-$REPO/deploy/.env}"
STATE="${OXBLOOD_UPDATE_DIR:-/var/lib/oxblood-update}"
READY_TIMEOUT_S="${OXBLOOD_UPDATE_TIMEOUT_S:-180}"
KEEP_VERSIONS=3
UNITS="${OXBLOOD_SYSTEMD_DIR:-/etc/systemd/system}"
API=oxblood-api
PG=oxblood-postgres
RELEASE='v[0-9]+\.[0-9]+\.[0-9]+'
VERSION="($RELEASE|sha-[0-9a-f]{7,40})"
# The shell must not override what deploy/.env says.
unset OXBLOOD_API_IMAGE OXBLOOD_API_TAG

ACTION="" STARTED="" STEP="" TARGET="" CURRENT="" HERE="" PREVIOUS="" NOTE="" FINISHED=1 WORK="" REQUEST=""

say() { printf '%s\n' "$*"; }
compose() { docker compose -f "$REPO/deploy/docker-compose.yml" --env-file "$ENV_FILE" "$@"; }
psql_db() { docker exec "$PG" psql -X -U oxblood -v ON_ERROR_STOP=1 "$@"; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
label() { docker image inspect -f "{{index .Config.Labels \"org.opencontainers.image.$2\"}}" "$1" 2>/dev/null; }
version_of() { # version_of IMAGE: its release name, or the commit it was built from
  local name
  name="$(label "$1" version)"
  if [[ ! "$name" =~ ^$RELEASE$ ]]; then
    name="$(label "$1" revision)"
    [[ "$name" =~ ^[0-9a-f]{40}$ ]] || return 1
    name="sha-${name:0:7}"
  fi
  printf '%s\n' "$name"
}
running_image() { docker inspect -f '{{.Config.Image}}' "$API" 2>/dev/null; }
db_version() { psql_db -d oxblood -Atc 'select version_num from alembic_version' 2>/dev/null; }

env_value() {
  grep -m1 "^$1=" "$ENV_FILE" 2>/dev/null | cut -d= -f2- | tr -d '\r' | sed -E 's/[[:space:]]+#.*$//; s/[[:space:]]+$//'
}

# set_env KEY VALUE: change or add one line of deploy/.env, in one step, keeping its owner and mode.
set_env() {
  local tmp="$ENV_FILE.new"
  cp -p "$ENV_FILE" "$tmp" || return 1
  K="$1" V="$2" awk '
    !done && index($0, ENVIRON["K"] "=") == 1 { print ENVIRON["K"] "=" ENVIRON["V"]; done = 1; next }
    { print }
    END { if (!done) print ENVIRON["K"] "=" ENVIRON["V"] }' "$ENV_FILE" >"$tmp" && mv "$tmp" "$ENV_FILE"
}

# ---- progress, read by the app (it cannot write here)
json() { printf '%s' "$1" | tr '\n\t' '  ' | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g'; }
status() { # status STATE MESSAGE
  local file="$STATE/status/status.json"
  printf '{"state":"%s","action":"%s","step":"%s","target":"%s","current":"%s","previous":"%s","message":"%s","started_at":"%s","updated_at":"%s"}\n' \
    "$1" "$ACTION" "$STEP" "$TARGET" "$CURRENT" "$PREVIOUS" "$(json "$2")" "$STARTED" "$(now)" >"$file.new" && mv "$file.new" "$file"
}
step() { STEP="$1"; status running "$2"; say "$2"; }
finish() { # finish STATE EXIT_CODE MESSAGE
  FINISHED=1
  status "$1" "$3${NOTE:+ $NOTE}"
  say "$3${NOTE:+ $NOTE}"
  exit "$2"
}
refuse() { finish refused 3 "$1"; }
on_exit() {
  [ "$FINISHED" = 1 ] || status failed "The update stopped unexpectedly during the step \"$STEP\". See the log on the server: journalctl -u oxblood-update"
  [ -z "$WORK" ] || rm -rf "$WORK"
}
trap on_exit EXIT
trap 'exit 143' TERM INT HUP

# ---- checks
busy() { # prints why an update has to wait; nothing when it can go ahead, 1 when that cannot be told
  local n
  n="$(psql_db -d oxblood -Atc "select (select count(*) from drills where deleted_at is null and status::text in ('active','paused')) + (select count(*) from runs where ended_at is null)" 2>/dev/null)" || return 1
  [[ "$n" =~ ^[0-9]+$ ]] || return 1
  [ "$n" = 0 ] || say "An exercise is running or its range is still up. Stop it first: a restart would break the players' VPN files."
}
require_idle() {
  local why
  why="$(busy)" || refuse "The database did not answer, so it is not certain that no exercise is running. $1"
  [ -z "$why" ] || refuse "$why $1"
}
wait_ready() { # the wanted image is running, healthy, reaches the database and serves the UI
  local end=$((SECONDS + READY_TIMEOUT_S)) state
  while [ "$SECONDS" -lt "$end" ]; do
    state="$(docker inspect -f '{{.Config.Image}} {{.State.Health.Status}} {{.RestartCount}}' "$API" 2>/dev/null)"
    if [ "${state% *}" = "$IMAGE:$1 healthy" ] &&
      [[ "$(docker exec "$API" curl -fsS -m 5 http://127.0.0.1:8000/readyz 2>/dev/null)" == *'"status":"ok"'* ]] &&
      docker exec "$API" curl -fsS -m 5 -o /dev/null http://127.0.0.1:8000/app/ 2>/dev/null; then
      return 0
    fi
    [ "${state##* }" -ge 2 ] 2>/dev/null && return 1 # it keeps crashing
    sleep 2
  done
  return 1
}

# ---- files that belong to a version: the Compose file and these scripts
FILES="deploy/docker-compose.yml scripts/update.sh scripts/backup_db.sh"
shipped() { # shipped VERSION: unpack that version's files, "" when it has none
  local dir="$WORK/$1" id
  mkdir -p "$dir"
  id="$(docker create "$IMAGE:$1" 2>/dev/null)" || return 0
  docker cp "$id:/app/host/." "$dir" >/dev/null 2>&1 || true
  docker rm "$id" >/dev/null 2>&1 || true
}
put() { cp "$1" "$2.new" && chmod "$3" "$2.new" && mv "$2.new" "$2"; }
sync_files() {
  local f mode
  shipped "$TARGET"
  shipped "$CURRENT"
  mkdir -p "$WORK/before"
  for f in $FILES; do
    [ -f "$WORK/$TARGET/$f" ] && [ -f "$REPO/$f" ] || continue
    cmp -s "$WORK/$TARGET/$f" "$REPO/$f" && continue
    if ! cmp -s "$WORK/$CURRENT/$f" "$REPO/$f"; then
      NOTE="${NOTE:+$NOTE }$f was changed on this server, so it was left as it is."
      continue
    fi
    mkdir -p "$WORK/before/$(dirname "$f")"
    cp -p "$REPO/$f" "$WORK/before/$f" || return 1
    mode=644
    case "$f" in scripts/*) mode=755 ;; esac
    put "$WORK/$TARGET/$f" "$REPO/$f" "$mode" || return 1
  done
  compose config --quiet
}
unsync_files() {
  local f
  for f in $FILES; do
    [ ! -f "$WORK/before/$f" ] || put "$WORK/before/$f" "$REPO/$f" "$(stat -c %a "$WORK/before/$f")"
  done
}

# Load the backup next to the current database, then swap their names. The failed one is kept.
restore_db() {
  local kept
  kept="oxblood_failed_$(date -u +%Y%m%d%H%M%S)"
  docker stop "$API" >/dev/null 2>&1
  psql_db -d postgres -qc 'drop database if exists oxblood_restore' &&
    psql_db -d postgres -qc 'create database oxblood_restore' &&
    gunzip -c "$BACKUP" | docker exec -i "$PG" psql -X -U oxblood -v ON_ERROR_STOP=1 -q -d oxblood_restore >/dev/null &&
    [ "$(psql_db -d oxblood_restore -Atc 'select version_num from alembic_version')" = "$DB_BEFORE" ] &&
    psql_db -d postgres -Atqc "select pg_terminate_backend(pid) from pg_stat_activity where datname = 'oxblood'" >/dev/null &&
    psql_db -d postgres -q --single-transaction -c "alter database oxblood rename to $kept" -c 'alter database oxblood_restore rename to oxblood'
}

roll_back() { # roll_back REASON
  local db
  say "--- last lines of the app's log"
  docker logs --tail 40 "$API" 2>&1 || true
  say "---"
  step rollback "$1 Returning to $HERE."
  set_env OXBLOOD_API_TAG "$CURRENT" || finish failed 1 "$1 deploy/.env could not be written; set OXBLOOD_API_TAG=$CURRENT there."
  unsync_files
  db="$(db_version)"
  if [ "$db" != "$DB_BEFORE" ]; then
    say "The failed version had changed the database; loading $BACKUP"
    restore_db || finish failed 1 "$1 The database could not be restored either. Its backup is $BACKUP on the server."
    NOTE="${NOTE:+$NOTE }The database was restored from the backup made just before."
  fi
  compose up -d --no-build --no-deps api || true
  wait_ready "$CURRENT" || finish failed 1 "$1 The old version $HERE did not come back either. The backup is $BACKUP on the server."
  finish rolled_back 1 "$1 OxBlood is back on $HERE."
}

prune_versions() { # keep the running version, the one before it and the newest others, three in all
  local tag id seen="" kept=0
  while read -r tag id; do
    [[ "$tag" =~ ^$VERSION$ ]] || continue
    case " $seen " in *" $id "*) ;; *) seen="$seen $id" kept=$((kept + 1)) ;; esac # one image can have two names
    case "$tag" in "$TARGET" | "$PREVIOUS") continue ;; esac
    [ "$kept" -le "$KEEP_VERSIONS" ] || docker image rm "$IMAGE:$tag" >/dev/null 2>&1 </dev/null || true
  done < <(
    # these two first, so they are always among the ones that are counted
    docker image ls "$IMAGE" --format '{{.Tag}} {{.ID}}' | grep -E "^($TARGET|$PREVIOUS) "
    docker image ls "$IMAGE" --format '{{.Tag}} {{.ID}}'
  )
}

# ---- which version runs, and which one is wanted
find_current() {
  local image
  [ -f "$ENV_FILE" ] || refuse "$ENV_FILE is missing. Install OxBlood first with scripts/install.sh."
  IMAGE="$(env_value OXBLOOD_API_IMAGE)"
  case "$IMAGE" in
    *.*/* | *:*/*) ;;
    *) refuse "This server runs an image built from source. Update it with: git pull && docker compose -f deploy/docker-compose.yml up -d --build api" ;;
  esac
  image="$(running_image)"
  [ "${image%:*}" = "$IMAGE" ] || refuse "The app is not running from $IMAGE. Start it first with scripts/install.sh."
  CURRENT="${image##*:}"
  if [[ ! "$CURRENT" =~ ^$VERSION$ ]]; then # "latest": give it its fixed name
    CURRENT="$(version_of "$(docker inspect -f '{{.Image}}' "$API")")" || refuse "The running image does not say which version it is."
    docker tag "$(docker inspect -f '{{.Image}}' "$API")" "$IMAGE:$CURRENT" || refuse "The running image could not be named."
    # Pin it, or the next restart would pick up whatever "latest" has become.
    set_env OXBLOOD_API_TAG "$CURRENT" || refuse "deploy/.env is not writable; run this as root."
  fi
  # A version installed by its commit can have a release name too; that is the one to show.
  HERE="$(version_of "$IMAGE:$CURRENT")" || HERE="$CURRENT"
  PREVIOUS="$(head -c 60 "$STATE/status/previous" 2>/dev/null | tr -d '\n')"
  [[ "$PREVIOUS" =~ ^$VERSION$ ]] || PREVIOUS=""
}
find_latest() {
  docker pull -q "$IMAGE:latest" >/dev/null || return 1
  TARGET="$(version_of "$IMAGE:latest")" || return 1
  docker tag "$IMAGE:latest" "$IMAGE:$TARGET"
}
latest_is_newer() {
  [ "$(label "$IMAGE:$TARGET" revision)" != "$(label "$IMAGE:$CURRENT" revision)" ] && [[ "$(label "$IMAGE:$TARGET" created)" > "$(label "$IMAGE:$CURRENT" created)" ]]
}

begin() {
  mkdir -p "$STATE/status" "$STATE/requests" 2>/dev/null && [ -w "$STATE/status" ] || { say "error: $STATE is not writable; run this as root" >&2; exit 1; }
  exec 9>"$STATE/lock"
  flock -n 9 || { say "Another update is already running." >&2; exit 4; }
  WORK="$(mktemp -d)"
  STARTED="$(now)" FINISHED=0
}

# ---- the update itself; TARGET is already on this machine
switch_version() {
  local db_known log
  DB_BEFORE="$(db_version)"
  [[ "$DB_BEFORE" =~ ^[A-Za-z0-9_]+$ ]] || refuse "The database did not answer. Nothing was changed."
  db_known="$(docker run --rm --network none --entrypoint sh "$IMAGE:$TARGET" -c "grep -lE \"^revision.*['\\\"]${DB_BEFORE}['\\\"]\" /app/alembic/versions/*.py | wc -l" 2>/dev/null)"
  [ "${db_known:-0}" -ge 1 ] 2>/dev/null ||
    refuse "$TARGET is older than the current database structure and cannot read it, so OxBlood stays on $HERE."

  step backup "Backing up the database"
  log="$("$REPO/scripts/backup_db.sh" 2>&1)"
  say "$log"
  BACKUP="$(sed -n 's/^.* backup_db: wrote \(.*\) (.*$/\1/p' <<<"$log")"
  [ -s "${BACKUP:-}" ] || finish failed 1 "The database backup failed, so nothing was changed."

  require_idle "Nothing was changed." # again: someone may have started one meanwhile
  step restart "Restarting OxBlood on $TARGET"
  sync_files || { unsync_files; finish failed 1 "The new version's Compose file does not work here, so nothing was changed."; }
  set_env OXBLOOD_API_TAG "$TARGET" || { unsync_files; finish failed 1 "deploy/.env could not be written, so nothing was changed."; }
  compose up -d --no-build --no-deps api || roll_back "$TARGET could not be started."
  step verify "Checking that $TARGET works"
  wait_ready "$TARGET" || roll_back "$TARGET did not start properly."

  [ "$HERE" = "$CURRENT" ] || docker tag "$IMAGE:$CURRENT" "$IMAGE:$HERE" || HERE="$CURRENT"
  printf '%s\n' "$HERE" >"$STATE/status/previous.new" && mv "$STATE/status/previous.new" "$STATE/status/previous"
  PREVIOUS="$HERE" CURRENT="$TARGET"
  prune_versions
  STEP="done"
  finish 'done' 0 "OxBlood now runs $TARGET."
}

update_to_latest() { # update_to_latest [EXPECTED]
  require_idle "Nothing was changed."
  step download "Downloading the newest version"
  find_latest || finish failed 1 "The newest version could not be downloaded, so nothing was changed. Check this server's internet connection."
  latest_is_newer || finish 'done' 0 "OxBlood is already up to date ($HERE)."
  [ -z "${1:-}" ] || [ "$1" = "$TARGET" ] || refuse "A newer version, $TARGET, came out in the meantime. Look at it and start the update again."
  switch_version
}
update_to() {
  require_idle "Nothing was changed."
  TARGET="$1"
  if [ "$TARGET" = "$CURRENT" ] || [ "$TARGET" = "$HERE" ]; then finish 'done' 0 "OxBlood already runs $HERE."; fi
  step download "Getting $TARGET"
  docker image inspect "$IMAGE:$TARGET" >/dev/null 2>&1 || docker pull -q "$IMAGE:$TARGET" >/dev/null ||
    finish failed 1 "$TARGET could not be downloaded, so nothing was changed."
  switch_version
}
go_back() {
  [ -n "$PREVIOUS" ] || refuse "There is no earlier version to go back to."
  update_to "$PREVIOUS"
}

# The web page can only leave a small file asking for "back" or for the newest version by name. Anything else, and
# anything that is not an ordinary file, is thrown away.
# It is removed first of all: systemd starts this script again for as long as the file is there.
take_request() {
  local file="$STATE/requests/request"
  if [ -f "$file" ] && [ ! -L "$file" ]; then REQUEST="$(head -c 100 "$file" | head -n 1 | tr -d '\000')"; fi
  rm -rf -- "$file"
  [ "$REQUEST" != back ] || ACTION=back
}
run_request() {
  if [ "$REQUEST" = back ]; then
    go_back
  elif [[ "$REQUEST" =~ ^update\ $VERSION$ ]]; then
    update_to_latest "${BASH_REMATCH[1]}"
  fi
  refuse "The request could not be read."
}

setup() {
  local uid why
  [ "$(id -u)" = 0 ] || { say "error: --setup needs root (sudo scripts/update.sh --setup)" >&2; exit 1; }
  command -v systemctl >/dev/null || { say "error: --setup needs systemd" >&2; exit 1; }
  refuse() { say "error: $1" >&2; exit 1; }
  find_current
  uid="$(docker run --rm --network none --entrypoint id "$(running_image)" -u)" || exit 1
  install -d -m 755 "$STATE" "$STATE/status"
  install -d -m 755 -o "$uid" -g "$uid" "$STATE/requests"
  install -d -m 700 /var/backups/oxblood
  printf '1\n' >"$STATE/status/service"

  cat >"$UNITS/oxblood-update.path" <<UNIT
[Unit]
Description=Wait for an OxBlood update asked for in the web UI

[Path]
PathExists=$STATE/requests/request

[Install]
WantedBy=multi-user.target
UNIT
  cat >"$UNITS/oxblood-update.service" <<UNIT
[Unit]
Description=Update OxBlood
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
Environment=OXBLOOD_UPDATE_DIR=$STATE
ExecStart=$REPO/scripts/update.sh --requested
SuccessExitStatus=1 3 4
TimeoutStartSec=45min
UNIT
  cat >"$UNITS/oxblood-backup.service" <<UNIT
[Unit]
Description=OxBlood Postgres backup
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=$REPO/scripts/backup_db.sh
UNIT
  cat >"$UNITS/oxblood-backup.timer" <<UNIT
[Unit]
Description=Nightly OxBlood Postgres backup

[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true

[Install]
WantedBy=timers.target
UNIT
  systemctl daemon-reload && systemctl enable --now oxblood-update.path oxblood-backup.timer || exit 1
  systemctl start oxblood-backup.service || { say "error: the first backup failed; see journalctl -u oxblood-backup" >&2; exit 1; }
  set_env OXBLOOD_UPDATE_REQUESTS "$STATE/requests" && set_env OXBLOOD_UPDATE_STATUS "$STATE/status" || exit 1
  say "Nightly backups are on (/var/backups/oxblood, 14 days) and the first one is made."
  if why="$(busy)" && [ -z "$why" ]; then
    compose up -d --no-build --no-deps api || exit 1
    say "Settings > Updates in the web UI is ready."
  else
    say "Restart the app when no exercise is running, and Settings > Updates will work: docker compose -f $REPO/deploy/docker-compose.yml up -d --no-build --no-deps api"
  fi
}

main() {
  local mode="${1:-}"
  case "$mode" in
    "" | --check | --back | --requested | --setup) [ $# -le 1 ] || mode=bad ;;
    --to) [ $# = 2 ] && [[ "$2" =~ ^$VERSION$ ]] || mode=bad ;;
    *) mode=bad ;;
  esac
  if [ "$mode" = bad ]; then
    sed -n '4,8s/^#   //p' "$0" >&2
    exit 2
  fi
  if [ "$mode" = --setup ]; then
    setup
    exit 0
  fi
  ACTION=update
  [ "$mode" != --back ] || ACTION=back
  if [ "$mode" = --check ]; then
    refuse() { say "$1"; exit 3; }
    find_current
    find_latest || { say "The newest version could not be looked up."; exit 1; }
    if latest_is_newer; then say "$TARGET is available (this server runs $HERE). Update with scripts/update.sh"; else say "OxBlood is up to date ($HERE)."; fi
    exit 0
  fi
  [ "$mode" != --requested ] || take_request
  begin
  STEP=check
  find_current
  status running "Checking"
  case "$mode" in
    --to) update_to "$2" ;;
    --back) go_back ;;
    --requested) run_request ;;
    *) update_to_latest ;;
  esac
}

# Read to the end before running, since an update replaces this very file.
main "$@"
exit 0
