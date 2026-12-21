#!/usr/bin/env bats
# Tests for scripts/next-game with fake docker and sleep on PATH, so no
# Docker daemon is needed and nothing waits for real.

SCRIPTS="$BATS_TEST_DIRNAME/.."

setup() {
  export NG_TEST_DIR="$BATS_TEST_TMPDIR"
  export NG_TEST_CALLS="$NG_TEST_DIR/calls"
  : > "$NG_TEST_CALLS"
  mkdir -p "$NG_TEST_DIR/bin" "$NG_TEST_DIR/repo"
  printf 'healthy\n' > "$NG_TEST_DIR/health"
  echo postgres > "$NG_TEST_DIR/running"

  # Prints the first line of $NG_TEST_DIR/health per call; the last line repeats.
  cat > "$NG_TEST_DIR/bin/docker" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >> "$NG_TEST_CALLS"
# What the LAN settings looked like for this call, for the lan tests.
echo "bind=${NG_FRONTEND_BIND-unset} url=${NG_PUBLIC_URL-unset}" >> "$NG_TEST_DIR/env-log"
# Where compose was told the key file is, for the token key tests.
echo "keyfile=${NG_TOKEN_KEY_FILE-unset}" >> "$NG_TEST_DIR/key-log"
# What the AI setting looked like for this call, for the ai tests.
echo "ai=${NG_AI_ENABLED-unset}" >> "$NG_TEST_DIR/ai-log"
case "$*" in
  info) [[ ! -f "$NG_TEST_DIR/docker-down" ]] ;;
  "compose ps --format {{.Health}} backend")
    file="$NG_TEST_DIR/health"
    head -n 1 "$file"
    if (( $(wc -l < "$file") > 1 )); then sed -i 1d "$file"; fi ;;
  "compose ps --status running --services") cat "$NG_TEST_DIR/running" ;;
  "compose up -d --wait postgres") echo postgres > "$NG_TEST_DIR/running" ;;
  "compose exec -T postgres pg_dump "*)
    [[ -f "$NG_TEST_DIR/dump-fails" ]] && exit 1
    printf 'PGDMP-fake\n' ;;
  "compose exec -T postgres pg_restore --list")
    content="$(cat)"
    # A dump whose content starts with BROKEN stands in for a corrupt file.
    [[ ! -f "$NG_TEST_DIR/list-fails" && "$content" != BROKEN* ]] ;;
  "compose exec -T postgres pg_restore "*) cat > /dev/null ;;
  # How many stored tokens are encrypted, for the "key was lost" check.
  "compose exec -T postgres psql "*)
    [[ -f "$NG_TEST_DIR/encrypted-rows" ]] && cat "$NG_TEST_DIR/encrypted-rows" || echo 0 ;;
  # The maintenance commands inside the backend; the canned answer is per command.
  "compose exec -T backend python -m services.token_cli "*)
    [[ -f "$NG_TEST_DIR/token-cli-fails" ]] && { echo "error: boom" >&2; exit 1; }
    cmd="${*: -1}"
    [[ -f "$NG_TEST_DIR/token-cli-$cmd" ]] && cat "$NG_TEST_DIR/token-cli-$cmd" || true ;;
  "volume inspect "*) [[ ! -f "$NG_TEST_DIR/no-volume" ]] ;;
  # A build stamps the images with what the script exported; ps reads it back.
  "compose up -d --build "*)
    printf '%s|%s|%s|%s|%s\n' "$NG_GIT_SHA" "$NG_GIT_BRANCH" "$NG_GIT_TREE" \
      "$NG_GIT_DIRTY" "$NG_BUILD_TIME" > "$NG_TEST_DIR/stamp" ;;
  "compose ps --format {{.Label "*)
    [[ -f "$NG_TEST_DIR/app-stopped" ]] && exit 0
    [[ -f "$NG_TEST_DIR/stamp" ]] && cat "$NG_TEST_DIR/stamp" || echo "||||" ;;
esac
FAKE
  cat > "$NG_TEST_DIR/bin/sleep" <<'FAKE'
#!/usr/bin/env bash
/usr/bin/sleep 0.01
FAKE
  # A crontab that keeps the table in a file instead of the user's real one.
  cat > "$NG_TEST_DIR/bin/crontab" <<'FAKE'
#!/usr/bin/env bash
table="$NG_TEST_DIR/crontab"
if [[ "$1" == "-l" ]]; then
  [[ -f "$table" ]] && cat "$table"
  exit 0
fi
# Read everything first, as the real crontab does, because the writer in
# a pipeline may still be reading the old table.
content="$(cat)"
printf '%s\n' "$content" > "$table"
FAKE
  chmod +x "$NG_TEST_DIR/bin/docker" "$NG_TEST_DIR/bin/sleep" "$NG_TEST_DIR/bin/crontab"

  export PATH="$NG_TEST_DIR/bin:/usr/bin:/bin"
  export NG_REPO="$NG_TEST_DIR/repo"
  export NG_HEALTH_TIMEOUT=3 NG_POLL_SECONDS=1 NG_MAX_RESTARTS=2 NG_DOCKER_TIMEOUT=30
  export NG_DOCKER_DESKTOP=""
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  export NG_BACKUP_DIR="$NG_TEST_DIR/backups"
  # Stands in for the terminal the owner types the confirmation into.
  export NG_TTY="$NG_TEST_DIR/tty"
  export NG_CONFIG_DIR="$NG_TEST_DIR/config"
  : > "$NG_TTY"
}

health_sequence() { printf '%s\n' "$@" > "$NG_TEST_DIR/health"; }
calls() { cat "$NG_TEST_CALLS"; }
count_calls() { grep -cx "$1" "$NG_TEST_CALLS" || true; }
# Line number of the first call that starts with the given text.
call_line() { grep -nF -m 1 -- "$1" "$NG_TEST_CALLS" | cut -d: -f1; }
backups() { find "$NG_BACKUP_DIR" -type f -name '*.dump' 2>/dev/null | sort; }
answer() { printf '%s\n' "$1" > "$NG_TTY"; }
stamp() { cat "$NG_TEST_DIR/stamp"; }
# A repo with one commit on the given branch; commits need an identity
# because the global git config is isolated.
make_repo() {
  git init -q -b "$1" "$NG_REPO"
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: start"
}
commit_in_repo() {
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: $1"
}
head_sha() { git -C "$NG_REPO" rev-parse --short HEAD; }

@test "up starts the stack and reports ready once the backend is healthy" {
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  grep -qx "compose up -d" "$NG_TEST_CALLS"
  [[ "$output" == *"Ready: http://localhost:3000"* ]]
  [ "$(count_calls 'compose restart backend')" -eq 0 ]
}

@test "up --no-llm starts every service except Ollama" {
  run "$SCRIPTS/next-game" up --no-llm
  [ "$status" -eq 0 ]
  grep -qx "compose up -d postgres redis frontend backend celery celery-sync celery-beat" "$NG_TEST_CALLS"
}

@test "up rejects an unknown option" {
  run "$SCRIPTS/next-game" up --fast
  [ "$status" -ne 0 ]
  [[ "$output" == *"unknown option for up: --fast"* ]]
}

@test "a backend still unhealthy after the timeout is restarted once, then becomes ready" {
  # 3 polls plus the final check exhaust the first wait.
  health_sequence starting starting starting starting healthy
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ "$(count_calls 'compose restart backend')" -eq 1 ]
  [[ "$output" == *"restarting the backend (1 of 2)"* ]]
  [[ "$output" == *"Ready:"* ]]
}

@test "restarts are bounded and up fails when the backend never gets healthy" {
  health_sequence unhealthy
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 1 ]
  [ "$(count_calls 'compose restart backend')" -eq 2 ]
  [[ "$output" == *"still not healthy after 2 restart(s)"* ]]
}

@test "a stopped Docker with no Docker Desktop found gives a clear error" {
  touch "$NG_TEST_DIR/docker-down"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 1 ]
  [[ "$output" == *"Docker is not running. Start Docker Desktop"* ]]
  [ "$(count_calls 'compose up -d')" -eq 0 ]
}

@test "a stopped Docker is started through Docker Desktop before up continues" {
  touch "$NG_TEST_DIR/docker-down"
  printf '#!/usr/bin/env bash\nrm -f "%s/docker-down"\n' "$NG_TEST_DIR" > "$NG_TEST_DIR/desktop.exe"
  chmod +x "$NG_TEST_DIR/desktop.exe"
  NG_DOCKER_DESKTOP="$NG_TEST_DIR/desktop.exe" run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$output" == *"starting Docker Desktop"* ]]
  grep -qx "compose up -d" "$NG_TEST_CALLS"
}

@test "update pulls main when the tree is clean" {
  git init -q -b main "$NG_TEST_DIR/origin"
  git -C "$NG_TEST_DIR/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: start"
  rmdir "$NG_REPO" && git clone -q "$NG_TEST_DIR/origin" "$NG_REPO"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$output" == *"Pulling the latest main"* ]]
  grep -qx "compose up -d --build frontend backend celery celery-sync celery-beat" "$NG_TEST_CALLS"
}

@test "update skips the pull when the tree has changes" {
  git init -q -b main "$NG_REPO"
  touch "$NG_REPO/unsaved.txt"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$output" == *"Skipping git pull"* ]]
}

@test "update.sh runs next-game update" {
  git init -q -b feature "$NG_REPO"
  run "$SCRIPTS/update.sh"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Skipping git pull (on 'feature'"* ]]
  grep -q "compose up -d --build" "$NG_TEST_CALLS"
}

@test "restart waits for health only for the backend" {
  run "$SCRIPTS/next-game" restart frontend
  [ "$status" -eq 0 ]
  grep -qx "compose restart frontend" "$NG_TEST_CALLS"
  [[ "$output" != *"Waiting for the backend"* ]]
}

@test "status reports the backend's health" {
  health_sequence starting
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Backend: starting"* ]]
}

@test "logs follow the backend by default" {
  run "$SCRIPTS/next-game" logs
  [ "$status" -eq 0 ]
  grep -qx "compose logs -f --tail 100 backend" "$NG_TEST_CALLS"
}

@test "llm down stops only Ollama" {
  run "$SCRIPTS/next-game" llm down
  [ "$status" -eq 0 ]
  grep -qx "compose stop ollama" "$NG_TEST_CALLS"
}

@test "llm without a subcommand shows its usage" {
  run "$SCRIPTS/next-game" llm
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game llm up|down|status"* ]]
}

@test "install links both commands and keeps an old regular file as a backup" {
  export NG_BIN_DIR="$NG_TEST_DIR/localbin"
  mkdir -p "$NG_BIN_DIR"
  echo "old" > "$NG_BIN_DIR/next-game-update"
  run "$SCRIPTS/next-game" install
  [ "$status" -eq 0 ]
  [ "$(readlink "$NG_BIN_DIR/next-game")" = "$NG_REPO/scripts/next-game" ]
  [ "$(readlink "$NG_BIN_DIR/next-game-update")" = "$NG_REPO/scripts/update.sh" ]
  [ "$(cat "$NG_BIN_DIR/next-game-update.bak")" = "old" ]
}

@test "an unknown command prints usage and exits 2" {
  run "$SCRIPTS/next-game" launch
  [ "$status" -eq 2 ]
  [[ "$output" == *"Usage: next-game"* ]]
}

# --- Database protection (specs/database-protection.md) ----------------------

@test "backup writes a verified dump that only the owner can read" {
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
  file="$(backups)"
  [[ "$file" == "$NG_BACKUP_DIR"/nextgame-*.dump ]]
  [ "$(cat "$file")" = "PGDMP-fake" ]
  [ "$(stat -c %a "$file")" = "600" ]
  grep -qx "compose exec -T postgres pg_dump -U nextgame -Fc nextgame" "$NG_TEST_CALLS"
  grep -qx "compose exec -T postgres pg_restore --list" "$NG_TEST_CALLS"
  [[ "$output" == *"Backup saved: $file"* ]]
}

@test "backup starts Postgres alone when it is stopped" {
  : > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(call_line 'compose up -d --wait postgres')" -lt "$(call_line 'compose exec -T postgres pg_dump')" ]
}

@test "a failed dump leaves no file behind and fails" {
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 1 ]
  [[ "$output" == *"Backup failed"* ]]
  [ -z "$(backups)" ]
}

@test "a dump that pg_restore cannot read is not kept" {
  touch "$NG_TEST_DIR/list-fails"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 1 ]
  [ -z "$(backups)" ]
}

@test "down refuses options so volumes cannot be passed through" {
  run "$SCRIPTS/next-game" down -v
  [ "$status" -ne 0 ]
  [[ "$output" == *"next-game wipe-db"* ]]
  [ "$(count_calls 'compose down')" -eq 0 ]
  [ "$(count_calls 'compose down -v')" -eq 0 ]
}

@test "up creates the database volume only when it is missing" {
  run "$SCRIPTS/next-game" up
  [ "$(count_calls 'volume create next-game_postgres_data')" -eq 0 ]
  : > "$NG_TEST_CALLS"
  touch "$NG_TEST_DIR/no-volume"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ "$(call_line 'volume create next-game_postgres_data')" -lt "$(call_line 'compose up -d')" ]
}

@test "update takes a backup before rebuilding" {
  git init -q -b feature "$NG_REPO"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-update.dump ]]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose up -d --build')" ]
}

@test "update stops before rebuilding when the backup fails" {
  git init -q -b feature "$NG_REPO"
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 1 ]
  [ "$(count_calls 'compose up -d --build frontend backend celery celery-sync celery-beat')" -eq 0 ]
}

@test "wipe-db takes a backup, then stops on a wrong answer" {
  answer "yes"
  run "$SCRIPTS/next-game" wipe-db
  [ "$status" -eq 1 ]
  [[ "$output" == *"Not confirmed; nothing was changed"* ]]
  [[ "$(backups)" == *pre-wipe.dump ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db is refused without a terminal to confirm on" {
  NG_TTY="$NG_TEST_DIR/no-such-tty" run "$SCRIPTS/next-game" wipe-db
  [ "$status" -eq 1 ]
  [[ "$output" == *"No terminal"* ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db is refused when the backup fails" {
  touch "$NG_TEST_DIR/dump-fails"
  answer "nextgame"
  run "$SCRIPTS/next-game" wipe-db
  [ "$status" -eq 1 ]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db recreates an empty database once the name is typed" {
  answer "nextgame"
  run "$SCRIPTS/next-game" wipe-db
  [ "$status" -eq 0 ]
  dump="$(call_line 'compose exec -T postgres pg_dump')"
  stop="$(call_line 'compose stop frontend backend celery celery-sync celery-beat')"
  drop="$(call_line 'compose exec -T postgres dropdb -U nextgame --force nextgame')"
  create="$(call_line 'compose exec -T postgres createdb -U nextgame nextgame')"
  start="$(call_line 'compose up -d frontend backend celery celery-sync celery-beat')"
  [ "$dump" -lt "$stop" ] && [ "$stop" -lt "$drop" ] && [ "$drop" -lt "$create" ] && [ "$create" -lt "$start" ]
  [[ "$output" == *"Ready:"* ]]
}

@test "restore refuses a file that does not exist" {
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/missing.dump"
  [ "$status" -eq 1 ]
  [[ "$output" == *"No backup file"* ]]
  [ "$(count_calls 'compose exec -T postgres pg_dump -U nextgame -Fc nextgame')" -eq 0 ]
}

@test "restore checks the file before touching anything" {
  echo "not a dump" > "$NG_TEST_DIR/bad.dump"
  touch "$NG_TEST_DIR/list-fails"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/bad.dump"
  [ "$status" -eq 1 ]
  [[ "$output" == *"not a readable backup"* ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "restore replaces the database from the file after a backup and confirmation" {
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-restore.dump ]]
  dump="$(call_line 'compose exec -T postgres pg_dump')"
  drop="$(call_line 'compose exec -T postgres dropdb')"
  load="$(call_line 'compose exec -T postgres pg_restore -U nextgame -d nextgame --no-owner --single-transaction')"
  start="$(call_line 'compose up -d frontend backend celery celery-sync celery-beat')"
  [ "$dump" -lt "$drop" ] && [ "$drop" -lt "$load" ] && [ "$load" -lt "$start" ]
}

# --- Rebuild and build stamps ------------------------------------------------

@test "rebuild backs up, then rebuilds what is checked out on any branch" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-rebuild.dump ]]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose up -d --build frontend backend celery celery-sync celery-beat')" ]
  [[ "$output" == *"Rebuilding feature at $(head_sha)"* ]]
  [[ "$output" == *"Ready:"* ]]
}

@test "rebuild never pulls, even on a clean main that is behind" {
  git init -q -b main "$NG_TEST_DIR/origin"
  git -C "$NG_TEST_DIR/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: start"
  rmdir "$NG_REPO" && git clone -q "$NG_TEST_DIR/origin" "$NG_REPO"
  before="$(head_sha)"
  git -C "$NG_TEST_DIR/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: newer"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  [ "$(head_sha)" = "$before" ]
  [[ "$output" != *"Pulling"* ]]
}

@test "rebuild stops before building when the backup fails" {
  make_repo feature
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 1 ]
  [ "$(grep -c 'compose up -d --build' "$NG_TEST_CALLS")" -eq 0 ]
}

@test "rebuild stamps the images with the commit, branch and uncommitted changes" {
  make_repo feature
  echo "draft" > "$NG_REPO/notes.txt"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  IFS='|' read -r sha branch tree dirty built < <(stamp)
  [ "$sha" = "$(git -C "$NG_REPO" rev-parse HEAD)" ]
  [ "$branch" = "feature" ]
  [ -n "$tree" ]
  [ "$dirty" = "true" ]
  [[ "$built" == 20*T*Z ]]
  [[ "$output" == *"with uncommitted changes"* ]]
}

@test "update on a clean main stamps the commit it pulled" {
  git init -q -b main "$NG_TEST_DIR/origin"
  git -C "$NG_TEST_DIR/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: start"
  rmdir "$NG_REPO" && git clone -q "$NG_TEST_DIR/origin" "$NG_REPO"
  git -C "$NG_TEST_DIR/origin" -c user.name=t -c user.email=t@t commit -q --allow-empty -m "chore: newer"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  IFS='|' read -r sha _ < <(stamp)
  [ "$sha" = "$(git -C "$NG_TEST_DIR/origin" rev-parse HEAD)" ]
}

@test "status shows the running build and the checked-out code when they match" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Running:     $(head_sha) on feature"* ]]
  [[ "$output" == *"Checked out: $(head_sha) on feature"* ]]
  [[ "$output" == *"matches the checked-out code"* ]]
  [[ "$output" != *"WARNING"* ]]
}

@test "status warns when a newer commit is checked out than the one running" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  old="$(head_sha)"
  commit_in_repo "newer"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Running:     $old on feature"* ]]
  [[ "$output" == *"WARNING"*"next-game rebuild"* ]]
}

@test "status warns when files changed after the build" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  echo "edit" > "$NG_REPO/notes.txt"
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"Checked out: $(head_sha) on feature (with uncommitted changes)"* ]]
  [[ "$output" == *"WARNING"* ]]
}

@test "status says the build is unknown for images built before stamping" {
  make_repo feature
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Running:     unknown"* ]]
  [[ "$output" == *"cannot tell which code"*"next-game rebuild"* ]]
}

@test "up warns when the running build is not the checked-out code" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  commit_in_repo "newer"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$output" == *"Ready:"* ]]
  [[ "$output" == *"WARNING"*"next-game rebuild"* ]]
}

@test "up stays quiet about the build when it matches" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$output" != *"WARNING"* ]]
}

@test "status says nothing is running when the app is stopped" {
  make_repo feature
  touch "$NG_TEST_DIR/app-stopped"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Running:     nothing (the app is stopped)"* ]]
  [[ "$output" != *"WARNING"* ]]
}

@test "status says the daily backup is off when it was never scheduled" {
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: off"* ]]
}

@test "status says the daily backup is on after schedule on" {
  "$SCRIPTS/next-game" schedule on
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: on"* ]]
  "$SCRIPTS/next-game" schedule off
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"Daily backup: off"* ]]
}

@test "status still works and says so when cron is not installed" {
  rm "$NG_TEST_DIR/bin/crontab"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: unknown (crontab is not installed)"* ]]
}

# --- Pruning old backups -------------------------------------------------------

# Makes n dumps named like real ones, oldest first, one per day.
make_dumps() {
  local n="$1" label="${2:-}" i
  mkdir -p "$NG_BACKUP_DIR"
  for (( i = 1; i <= n; i++ )); do
    printf 'PGDMP-fake\n' > "$NG_BACKUP_DIR/$(printf 'nextgame-202601%02d-030000' "$i")${label:+-$label}.dump"
  done
}

@test "prune keeps the newest N and deletes the older ones" {
  make_dumps 6
  run "$SCRIPTS/next-game" prune --keep 3
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
  [[ "$(backups | head -n 1)" == *nextgame-20260104-030000.dump ]]
  [[ "$output" == *"Removed 3"* ]]
}

@test "prune keeps the newest 5 by default" {
  make_dumps 8
  run "$SCRIPTS/next-game" prune
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 5 ]
  [[ "$(backups | head -n 1)" == *nextgame-20260104-030000.dump ]]
  [[ "$output" == *"Removed 3"* ]]
}

@test "prune does nothing when there are no more than N backups" {
  make_dumps 3
  run "$SCRIPTS/next-game" prune --keep 3
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
}

@test "prune refuses a keep value that is not a positive number" {
  make_dumps 4
  for bad in 0 -1 abc ""; do
    run "$SCRIPTS/next-game" prune --keep "$bad"
    [ "$status" -ne 0 ]
  done
  [ "$(backups | wc -l)" -eq 4 ]
}

@test "prune never deletes when one of the newest backups does not read back" {
  make_dumps 5
  printf 'BROKEN\n' > "$NG_BACKUP_DIR/nextgame-20260105-030000.dump"
  run "$SCRIPTS/next-game" prune --keep 2
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was deleted"* ]]
  [ "$(backups | wc -l)" -eq 5 ]
}

@test "prune keeps an old backup it cannot verify" {
  make_dumps 5
  printf 'BROKEN\n' > "$NG_BACKUP_DIR/nextgame-20260101-030000.dump"
  run "$SCRIPTS/next-game" prune --keep 2
  [ "$status" -eq 0 ]
  [ -f "$NG_BACKUP_DIR/nextgame-20260101-030000.dump" ]
  [ ! -f "$NG_BACKUP_DIR/nextgame-20260102-030000.dump" ]
  [[ "$output" == *"could not be verified"* ]]
}

@test "prune leaves safety copies from restore and wipe-db alone" {
  make_dumps 4
  make_dumps 2 pre-wipe
  printf 'PGDMP-fake\n' > "$NG_BACKUP_DIR/nextgame-20251201-030000-pre-restore.dump"
  run "$SCRIPTS/next-game" prune --keep 1
  [ "$status" -eq 0 ]
  [ "$(backups | grep -c 'pre-wipe\|pre-restore')" -eq 3 ]
}

@test "prune ignores files that are not backups" {
  make_dumps 4
  printf 'notes\n' > "$NG_BACKUP_DIR/readme.txt"
  printf 'partial\n' > "$NG_BACKUP_DIR/nextgame-20260101-030000.dump.partial"
  run "$SCRIPTS/next-game" prune --keep 1
  [ "$status" -eq 0 ]
  [ -f "$NG_BACKUP_DIR/readme.txt" ]
  [ -f "$NG_BACKUP_DIR/nextgame-20260101-030000.dump.partial" ]
}

@test "a new backup prunes old ones down to NG_BACKUP_KEEP and keeps the new one" {
  make_dumps 5
  NG_BACKUP_KEEP=3 run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
  [[ "$output" == *"Backup saved: "* ]]
  [[ "$(backups | tail -n 1)" != *202601* ]]
}

@test "a new backup keeps only the newest 5 when NG_BACKUP_KEEP is not set" {
  make_dumps 7
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 5 ]
}

@test "a failed prune after a good backup does not fail the backup" {
  make_dumps 5
  printf 'BROKEN\n' > "$NG_BACKUP_DIR/nextgame-20260105-030000.dump"
  NG_BACKUP_KEEP=2 run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 6 ]
}

# --- Retention setting ---------------------------------------------------------

@test "retention with no argument shows the default of 5" {
  run "$SCRIPTS/next-game" retention
  [ "$status" -eq 0 ]
  [[ "$output" == *"Keeping the newest 5"* ]]
}

@test "retention N is remembered and used by prune" {
  run "$SCRIPTS/next-game" retention 3
  [ "$status" -eq 0 ]
  run "$SCRIPTS/next-game" retention
  [[ "$output" == *"Keeping the newest 3"* ]]
  make_dumps 6
  run "$SCRIPTS/next-game" prune
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
}

@test "a new backup uses the remembered retention" {
  "$SCRIPTS/next-game" retention 2
  make_dumps 4
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "retention refuses a value that is not a positive whole number" {
  for bad in 0 -1 abc 2.5 ""; do
    run "$SCRIPTS/next-game" retention "$bad"
    [ "$status" -ne 0 ]
  done
  run "$SCRIPTS/next-game" retention
  [[ "$output" == *"Keeping the newest 5"* ]]
}

@test "NG_BACKUP_KEEP overrides the remembered retention" {
  "$SCRIPTS/next-game" retention 4
  make_dumps 6
  NG_BACKUP_KEEP=2 run "$SCRIPTS/next-game" prune
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "prune --keep overrides the remembered retention for one run" {
  "$SCRIPTS/next-game" retention 4
  make_dumps 6
  run "$SCRIPTS/next-game" prune --keep 1
  [ "$(backups | wc -l)" -eq 1 ]
}

# --- Daily backup --------------------------------------------------------------

@test "schedule on adds one hourly cron line and is safe to repeat" {
  "$SCRIPTS/next-game" schedule on
  run "$SCRIPTS/next-game" schedule on
  [ "$status" -eq 0 ]
  [ "$(grep -c next-game-daily-backup "$NG_TEST_DIR/crontab")" -eq 1 ]
  grep -q "scripts/next-game\" scheduled-backup" "$NG_TEST_DIR/crontab"
}

@test "schedule on keeps the owner's other cron lines" {
  printf '0 5 * * * echo mine\n' > "$NG_TEST_DIR/crontab"
  "$SCRIPTS/next-game" schedule on
  grep -qx '0 5 \* \* \* echo mine' "$NG_TEST_DIR/crontab"
}

@test "schedule off removes only its own line" {
  printf '0 5 * * * echo mine\n' > "$NG_TEST_DIR/crontab"
  "$SCRIPTS/next-game" schedule on
  run "$SCRIPTS/next-game" schedule off
  [ "$status" -eq 0 ]
  if grep -q next-game-daily-backup "$NG_TEST_DIR/crontab"; then return 1; fi
  grep -qx '0 5 \* \* \* echo mine' "$NG_TEST_DIR/crontab"
}

@test "schedule status says whether the daily backup is on" {
  run "$SCRIPTS/next-game" schedule status
  [[ "$output" == *"off"* ]]
  "$SCRIPTS/next-game" schedule on
  run "$SCRIPTS/next-game" schedule status
  [[ "$output" == *"on"* ]]
}

@test "schedule rejects unknown arguments" {
  run "$SCRIPTS/next-game" schedule sometimes
  [ "$status" -ne 0 ]
}

@test "scheduled-backup saves a dump labelled daily when none is recent" {
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *-daily.dump ]]
}

@test "scheduled-backup skips when a backup is less than 23 hours old" {
  make_dumps 1
  touch -d '2 hours ago' "$NG_BACKUP_DIR"/nextgame-20260101-030000.dump
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
  [[ "$output" == *"recent backup"* ]]
}

@test "scheduled-backup runs when the newest backup is older than 23 hours" {
  make_dumps 1
  touch -d '2 days ago' "$NG_BACKUP_DIR"/nextgame-20260101-030000.dump
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "scheduled-backup does not start Docker when it is not running" {
  touch "$NG_TEST_DIR/docker-down"
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ -z "$(backups)" ]
  [[ "$output" == *"Docker is not running"* ]]
}

@test "scheduled-backup does not start Postgres when the app is stopped" {
  : > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ -z "$(backups)" ]
  if grep -q 'compose up -d --wait postgres' "$NG_TEST_CALLS"; then return 1; fi
}

@test "scheduled-backup fails loudly when the dump fails" {
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 1 ]
}

# --- Off-machine copy ----------------------------------------------------------

@test "offsite status says when no folder is set" {
  run "$SCRIPTS/next-game" offsite status
  [ "$status" -eq 0 ]
  [[ "$output" == *"off"* ]]
}

@test "offsite set remembers the folder and creates it" {
  run "$SCRIPTS/next-game" offsite set "$NG_TEST_DIR/win/backups"
  [ "$status" -eq 0 ]
  [ -d "$NG_TEST_DIR/win/backups" ]
  run "$SCRIPTS/next-game" offsite status
  [[ "$output" == *"$NG_TEST_DIR/win/backups"* ]]
}

@test "offsite set refuses a folder inside the backup folder or a relative path" {
  run "$SCRIPTS/next-game" offsite set "$NG_BACKUP_DIR/copy"
  [ "$status" -ne 0 ]
  run "$SCRIPTS/next-game" offsite set relative/dir
  [ "$status" -ne 0 ]
}

@test "offsite off forgets the folder and keeps the copies" {
  "$SCRIPTS/next-game" offsite set "$NG_TEST_DIR/win"
  make_dumps 1
  "$SCRIPTS/next-game" offsite now
  run "$SCRIPTS/next-game" offsite off
  [ "$status" -eq 0 ]
  [ -f "$NG_TEST_DIR/win/nextgame-20260101-030000.dump" ]
  run "$SCRIPTS/next-game" offsite status
  [[ "$output" == *"off"* ]]
}

@test "a new backup is copied to the folder, readable only by the owner" {
  "$SCRIPTS/next-game" offsite set "$NG_TEST_DIR/win"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  file="$(backups)"
  cmp "$file" "$NG_TEST_DIR/win/$(basename "$file")"
  [ "$(stat -c %a "$NG_TEST_DIR/win/$(basename "$file")")" = "600" ]
}

@test "offsite now copies every backup that is missing and skips the rest" {
  make_dumps 3
  "$SCRIPTS/next-game" offsite set "$NG_TEST_DIR/win"
  printf 'already\n' > "$NG_TEST_DIR/win/nextgame-20260101-030000.dump"
  run "$SCRIPTS/next-game" offsite now
  [ "$status" -eq 0 ]
  [ "$(find "$NG_TEST_DIR/win" -type f | wc -l)" -eq 3 ]
  [ "$(cat "$NG_TEST_DIR/win/nextgame-20260101-030000.dump")" = "already" ]
}

@test "pruning never deletes from the off-machine folder" {
  "$SCRIPTS/next-game" offsite set "$NG_TEST_DIR/win"
  make_dumps 5
  "$SCRIPTS/next-game" offsite now
  run "$SCRIPTS/next-game" prune --keep 2
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 2 ]
  [ "$(find "$NG_TEST_DIR/win" -type f | wc -l)" -eq 5 ]
}

@test "a copy that fails does not fail the backup" {
  printf 'x\n' > "$NG_TEST_DIR/blocker"
  NG_COPY_DIR="$NG_TEST_DIR/blocker/sub" run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
}

# --- help ---------------------------------------------------------------------

# Every command the script accepts: the labels of the case in main().
script_commands() {
  awk '/^main\(\)/ {m=1} m && /case "\$command" in/ {c=1; next} c && /^  esac/ {exit}
       c && /^    [a-z|-]+\) / {sub(/\).*/, ""); gsub(/ /, ""); print}' "$SCRIPTS/next-game" \
    | tr '|' '\n' | grep -v '^-'
}

# The part of the help that describes one command: from its line to the next
# command or section.
help_entry() {
  "$SCRIPTS/next-game" help | awk -v name="$1" '
    $0 ~ "^  " name "( |$)" {p=1; print; next}
    p && /^      / {print; next}
    p {exit}'
}

esc=$'\033'

@test "help lists every command the script accepts" {
  run "$SCRIPTS/next-game" help
  [ "$status" -eq 0 ]
  [ -n "$(script_commands)" ]
  local missing=() name
  while read -r name; do
    grep -Eq "^  $name( |$)" <<< "$output" || missing+=("$name")
  done < <(script_commands)
  [ "${#missing[@]}" -eq 0 ] || { echo "not in help: ${missing[*]}"; return 1; }
}

@test "help has an example for every command" {
  local name
  while read -r name; do
    [[ "$(help_entry "$name")" == *"Example: next-game $name"* ]] || { echo "no example for $name"; return 1; }
  done < <(script_commands)
}

@test "help warns on every command that deletes or overwrites data" {
  local name
  for name in wipe-db restore prune retention; do
    [[ "$(help_entry "$name")" == *"WARNING:"* ]] || { echo "no warning for $name"; return 1; }
  done
}

@test "help does not warn on commands that keep your data" {
  local name
  for name in up down status backup logs; do
    [[ "$(help_entry "$name")" != *"WARNING:"* ]] || { echo "unexpected warning for $name"; return 1; }
  done
}

@test "help groups the backup commands under their own sections" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *$'\nBackups: save and tidy\n'* ]]
  [[ "$output" == *$'\nBackups: automatic and off-machine\n'* ]]
  [[ "$output" == *$'\nReplace or delete the database\n'* ]]
}

@test "help has no colors when the output is not a terminal" {
  run "$SCRIPTS/next-game" help
  [[ "$output" != *"$esc"* ]]
}

@test "help has colors when forced on" {
  NG_COLOR=always run "$SCRIPTS/next-game" help
  [[ "$output" == *"${esc}[36mExample: next-game up --no-llm"* ]]   # examples in cyan
  [[ "$output" == *"${esc}[1;31mWARNING:"* ]]                       # warnings in red
  [[ "$output" == *"${esc}[1;33mBackups: save and tidy"* ]]         # sections in yellow
  [[ "$output" == *"${esc}[32mbackup"* ]]                           # commands in green
}

@test "NO_COLOR turns colors off even when forced on" {
  NO_COLOR=1 NG_COLOR=always run "$SCRIPTS/next-game" help
  [[ "$output" != *"$esc"* ]]
}

@test "a dumb terminal gets no colors" {
  TERM=dumb NG_COLOR=always run "$SCRIPTS/next-game" help
  [[ "$output" != *"$esc"* ]]
}

# The services in docker-compose.yml: the keys under the top-level services:.
compose_services() {
  awk '/^services:/ {s=1; next} s && /^[a-z]/ {exit}
       s && /^  [a-z][a-z-]*:[[:space:]]*$/ {sub(/:.*/, ""); gsub(/ /, ""); print}' \
    "$SCRIPTS/../docker-compose.yml"
}

@test "help lists the services first, before any command section" {
  run "$SCRIPTS/next-game" help
  [ "$status" -eq 0 ]
  local before_first_section="${output%%$'\n\n'*}"
  [[ "$before_first_section" == *"Services:"* ]]
  [[ "$before_first_section" == *"restart"* && "$before_first_section" == *"logs"* ]]
}

@test "the services in help are exactly the ones in docker-compose.yml" {
  run "$SCRIPTS/next-game" help
  local listed expected
  listed="$(grep -m1 '^Services:' <<< "$output" | sed 's/^Services: *//; s/, */\n/g' | sort)"
  expected="$(compose_services | sort)"
  [ -n "$expected" ]
  [ "$listed" = "$expected" ] || { echo "help: $listed"; echo "compose: $expected"; return 1; }
}

@test "help does not show the home folder of whoever runs it" {
  unset NG_BIN_DIR NG_BACKUP_DIR
  export HOME="$NG_TEST_DIR/some-person"
  run "$SCRIPTS/next-game" help
  [ "$status" -eq 0 ]
  [[ "$output" != *"$HOME"* ]]
  [[ "$output" == *"Link next-game and next-game-update into ~/.local/bin."* ]]
  [[ "$output" == *"Save a verified copy of the database to ~/next-game-backups."* ]]
}

@test "help shows a folder outside the home folder as it is" {
  export NG_BIN_DIR=/opt/tools/bin
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"into /opt/tools/bin."* ]]
}

@test "help no longer has the line about when colors are off" {
  run "$SCRIPTS/next-game" help
  [[ "$output" != *"Colors are off"* ]]
}

@test "help says status shows whether the daily backup is on" {
  [[ "$(help_entry status)" == *"daily backup"* ]]
}

@test "help, -h and --help print the same text and exit 0" {
  run "$SCRIPTS/next-game" help
  local expected="$output"
  run "$SCRIPTS/next-game" --help
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  run "$SCRIPTS/next-game" -h
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  run "$SCRIPTS/next-game"
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
}

# --- LAN access ---------------------------------------------------------------

last_env() { tail -n 1 "$NG_TEST_DIR/env-log"; }

@test "lan status says off when it was never turned on" {
  run "$SCRIPTS/next-game" lan status
  [ "$status" -eq 0 ]
  [[ "$output" == *"LAN access: off"* ]]
}

@test "lan without a valid subcommand shows its usage" {
  run "$SCRIPTS/next-game" lan
  [ "$status" -eq 1 ]
  [[ "$output" == *"usage: next-game lan on <address>|off|status"* ]]
  run "$SCRIPTS/next-game" lan sometimes
  [ "$status" -eq 1 ]
}

@test "lan on needs the address other devices will type" {
  run "$SCRIPTS/next-game" lan on
  [ "$status" -eq 1 ]
  [[ "$output" == *"needs the address"* ]]
  [[ "$(next_state)" == "" ]]
}

@test "lan on rejects anything that is not a plain host name or IPv4 address" {
  local bad
  for bad in "http://192.168.1.50" "192.168.1.50:3000" "a b" "x;rm" 'a$(b)' "192.168.1.50/" "0.0.0.0" "127.0.0.1" "localhost" "999.1.1.1" "-evil"; do
    run "$SCRIPTS/next-game" lan on "$bad"
    [ "$status" -eq 1 ] || { echo "accepted: $bad"; return 1; }
  done
  [[ "$(next_state)" == "" ]]
}

next_state() { cat "$NG_CONFIG_DIR/lan-host" 2>/dev/null || true; }

@test "lan on saves the address and says what is exposed" {
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  [[ "$(next_state)" == "192.168.1.50" ]]
  [[ "$output" == *"http://192.168.1.50:3000"* ]]
  [[ "$output" == *"only the app (port 3000)"* ]]
  [[ "$output" == *"not encrypted"* ]]
}

@test "lan on accepts a host name" {
  run "$SCRIPTS/next-game" lan on my-pc.local
  [ "$status" -eq 0 ]
  [[ "$(next_state)" == "my-pc.local" ]]
}

@test "lan on recreates only the frontend when the app is running" {
  printf 'postgres\nfrontend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  grep -qx "compose up -d --no-deps frontend" "$NG_TEST_CALLS"
  [[ "$(last_env)" == "bind=0.0.0.0 url=http://192.168.1.50:3000" ]]
}

@test "lan on does not start the app when it is stopped" {
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  ! grep -q "compose up" "$NG_TEST_CALLS"
  [[ "$output" == *"next time you run: next-game up"* ]]
}

@test "up passes the LAN settings once lan is on" {
  "$SCRIPTS/next-game" lan on 192.168.1.50
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$(last_env)" == "bind=0.0.0.0 url=http://192.168.1.50:3000" ]]
}

@test "lan off removes the setting and recreates the frontend on loopback" {
  "$SCRIPTS/next-game" lan on 192.168.1.50
  printf 'postgres\nfrontend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" lan off
  [ "$status" -eq 0 ]
  [[ "$(next_state)" == "" ]]
  [[ "$(last_env)" == "bind=unset url=unset" ]]
  grep -qx "compose up -d --no-deps frontend" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" lan status
  [[ "$output" == *"LAN access: off"* ]]
}

@test "lan off is safe to repeat" {
  run "$SCRIPTS/next-game" lan off
  [ "$status" -eq 0 ]
  [[ "$output" == *"LAN access: off"* ]]
}

@test "lan status shows the address while it is on" {
  "$SCRIPTS/next-game" lan on 192.168.1.50
  run "$SCRIPTS/next-game" lan status
  [ "$status" -eq 0 ]
  [[ "$output" == *"LAN access: on"* ]]
  [[ "$output" == *"http://192.168.1.50:3000"* ]]
}

@test "status includes the LAN line" {
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"LAN access: off"* ]]
  "$SCRIPTS/next-game" lan on 192.168.1.50
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"LAN access: on"* ]]
}

@test "LAN settings from the shell never leak in while lan is off" {
  NG_FRONTEND_BIND=0.0.0.0 NG_PUBLIC_URL=http://evil.example:3000 run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$(last_env)" == "bind=unset url=unset" ]]
}

@test "help lists the lan command" {
  [[ "$(help_entry lan)" == *"Example: next-game lan on"* ]]
  [[ "$(help_entry lan)" != *"WARNING:"* ]]
}

@test "the compose file publishes every port on loopback unless the LAN switch says otherwise" {
  local compose="$SCRIPTS/../docker-compose.yml" line
  while IFS= read -r line; do
    case "$line" in
      *'"127.0.0.1:'*) ;;
      *'"${NG_FRONTEND_BIND:-127.0.0.1}:3000:3000"'*) ;;
      *) echo "port is not loopback by default: $line"; return 1 ;;
    esac
  done < <(grep -E '^[[:space:]]+- "[^"]*[0-9]+:[0-9]+"' "$compose")
}

@test "rendered compose config: loopback by default, all interfaces and the LAN URL when asked" {
  [[ -x /usr/bin/docker ]] && /usr/bin/docker compose version >/dev/null 2>&1 || skip "docker compose is not installed"
  local dir="$NG_TEST_DIR/render"
  mkdir -p "$dir"
  cp "$SCRIPTS/../docker-compose.yml" "$dir/"
  : > "$dir/.env"
  run env -i PATH=/usr/bin:/bin HOME="$dir" AUTH_SECRET=x API_SECRET_KEY=x STEAM_API_KEY=x NEXTAUTH_URL=http://localhost:3000 \
    /usr/bin/docker compose --project-directory "$dir" -f "$dir/docker-compose.yml" config
  [ "$status" -eq 0 ]
  [[ "$output" == *"host_ip: 127.0.0.1"* ]]
  [[ "$output" != *"host_ip: 0.0.0.0"* ]]
  [[ "$output" == *"NEXTAUTH_URL: http://localhost:3000"* ]]
  run env -i PATH=/usr/bin:/bin HOME="$dir" AUTH_SECRET=x API_SECRET_KEY=x STEAM_API_KEY=x NEXTAUTH_URL=http://localhost:3000 \
    NG_FRONTEND_BIND=0.0.0.0 NG_PUBLIC_URL=http://192.168.1.50:3000 \
    /usr/bin/docker compose --project-directory "$dir" -f "$dir/docker-compose.yml" config
  [ "$status" -eq 0 ]
  [[ "$output" == *"host_ip: 0.0.0.0"* ]]
  [[ "$output" == *"NEXTAUTH_URL: http://192.168.1.50:3000"* ]]
  # Only the frontend is ever opened up: exactly one service is on 0.0.0.0.
  [[ "$(grep -c 'host_ip: 0.0.0.0' <<< "$output")" -eq 1 ]]
}


# ── ai on|off|status ──────────────────────────────────────────────────────────

last_ai() { tail -n 1 "$NG_TEST_DIR/ai-log"; }
APP_ONLY="backend celery celery-sync celery-beat"

@test "ai status says on when it was never changed" {
  run "$SCRIPTS/next-game" ai status
  [ "$status" -eq 0 ]
  [[ "$output" == *"AI: on"* ]]
}

@test "ai without a valid subcommand shows its usage" {
  run "$SCRIPTS/next-game" ai
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game ai on|off|status"* ]]
  run "$SCRIPTS/next-game" ai maybe
  [ "$status" -ne 0 ]
}

@test "ai off saves the setting, stops Ollama and restarts the backend side with AI off" {
  printf 'postgres\nfrontend\nbackend\nollama\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" ai off
  [ "$status" -eq 0 ]
  grep -qx "compose stop ollama" "$NG_TEST_CALLS"
  grep -qx "compose up -d --no-deps $APP_ONLY" "$NG_TEST_CALLS"
  [[ "$(last_ai)" == "ai=false" ]]
  [[ "$output" == *"AI is off"* ]]
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: off"* ]]
}

@test "ai off only changes the setting while the app is stopped" {
  run "$SCRIPTS/next-game" ai off
  [ "$status" -eq 0 ]
  [ "$(count_calls "compose up -d --no-deps $APP_ONLY")" -eq 0 ]
  [[ "$output" == *"next time you run: next-game up"* ]]
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: off"* ]]
}

@test "ai off never removes containers, volumes or data" {
  printf 'postgres\nfrontend\nbackend\nollama\n' > "$NG_TEST_DIR/running"
  "$SCRIPTS/next-game" ai off
  "$SCRIPTS/next-game" ai on
  ! grep -E "(^| )(down|rm|-v|--volumes)( |$)|volume rm|dropdb" "$NG_TEST_CALLS"
}

@test "up leaves Ollama out while AI is off" {
  "$SCRIPTS/next-game" ai off
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  grep -qx "compose up -d postgres redis frontend backend celery celery-sync celery-beat" "$NG_TEST_CALLS"
  [[ "$(last_ai)" == "ai=false" ]]
}

@test "up starts Ollama again after ai on" {
  "$SCRIPTS/next-game" ai off
  "$SCRIPTS/next-game" ai on
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" up
  grep -qx "compose up -d" "$NG_TEST_CALLS"
  [[ "$(last_ai)" == "ai=true" ]]
}

@test "ai on starts Ollama and restarts the backend side with AI on" {
  "$SCRIPTS/next-game" ai off
  printf 'postgres\nfrontend\nbackend\n' > "$NG_TEST_DIR/running"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" ai on
  [ "$status" -eq 0 ]
  grep -qx "compose up -d ollama" "$NG_TEST_CALLS"
  grep -qx "compose up -d --no-deps $APP_ONLY" "$NG_TEST_CALLS"
  [[ "$(last_ai)" == "ai=true" ]]
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: on"* ]]
}

@test "ai on while the app is stopped does not start anything" {
  "$SCRIPTS/next-game" ai off
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" ai on
  [ "$status" -eq 0 ]
  [ "$(count_calls 'compose up -d ollama')" -eq 0 ]
  [[ "$output" == *"next time you run: next-game up"* ]]
}

@test "llm up refuses while AI is off" {
  "$SCRIPTS/next-game" ai off
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" llm up
  [ "$status" -ne 0 ]
  [[ "$output" == *"AI is off"* ]]
  [[ "$output" == *"next-game ai on"* ]]
  [ "$(count_calls 'compose up -d ollama')" -eq 0 ]
}

@test "the AI setting from the shell never leaks in while it is on" {
  NG_AI_ENABLED=false run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$(last_ai)" == "ai=true" ]]
}

@test "status shows whether AI is on" {
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"AI: on"* ]]
  "$SCRIPTS/next-game" ai off
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"AI: off"* ]]
}

@test "help lists the ai command" {
  [[ "$(help_entry ai)" == *"Example: next-game ai off"* ]]
  [[ "$(help_entry ai)" != *"WARNING:"* ]]
}

@test "the compose file passes the AI setting to the backend and celery, on by default" {
  grep -q 'AI_ENABLED: ${NG_AI_ENABLED:-true}' "$SCRIPTS/../docker-compose.yml"
}


# --- Token encryption (specs/token-encryption.md) ------------------------------

KEY_FILE() { printf '%s/token-key' "$NG_CONFIG_DIR"; }
# The first 8 hex characters of the SHA-256 of the key, as the backend prints them.
fingerprint_of() { printf '%s' "$1" | sha256sum | cut -c1-8; }
FERNET_SHAPE='^[A-Za-z0-9_-]{43}=$'
write_key() { mkdir -p "$NG_CONFIG_DIR"; printf '%s\n' "$@" > "$(KEY_FILE)"; chmod 600 "$(KEY_FILE)"; }
K1="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa="
K2="bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb="

@test "up creates the token key on first run, owner-only, outside the repo and backups" {
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ -f "$(KEY_FILE)" ]
  [ "$(stat -c %a "$(KEY_FILE)")" = 600 ]
  [ "$(stat -c %a "$NG_CONFIG_DIR")" = 700 ]
  [ "$(wc -l < "$(KEY_FILE)")" -eq 1 ]
  [[ "$(head -n 1 "$(KEY_FILE)")" =~ $FERNET_SHAPE ]]
  [[ "$(KEY_FILE)" != "$NG_REPO"* && "$(KEY_FILE)" != "$NG_BACKUP_DIR"* ]]
}

@test "the key is never printed when it is created" {
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$output" != *"$(head -n 1 "$(KEY_FILE)")"* ]]
  [[ "$output" == *"token key"* ]]
}

@test "an existing key is never overwritten" {
  write_key "$K1"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ "$(cat "$(KEY_FILE)")" = "$K1" ]
}

@test "up does not create a key file when the key is set in .env" {
  printf 'TOKEN_ENCRYPTION_KEY=%s\n' "$K1" > "$NG_REPO/.env"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ ! -e "$(KEY_FILE)" ]
}

@test "compose is told where the key file is only once it exists" {
  run "$SCRIPTS/next-game" down
  [ ! -e "$(KEY_FILE)" ]
  grep -q "keyfile=unset" "$NG_TEST_DIR/key-log"
  run "$SCRIPTS/next-game" up
  grep -q "keyfile=$(KEY_FILE)" "$NG_TEST_DIR/key-log"
}

@test "up stops instead of making a new key when encrypted tokens exist and the key is gone" {
  echo 2 > "$NG_TEST_DIR/encrypted-rows"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 1 ]
  [[ "$output" == *"encrypted"* && "$output" == *"key new --force"* ]]
  [ ! -e "$(KEY_FILE)" ]
  [ "$(count_calls 'compose up -d')" -eq 0 ]
}

@test "key new refuses to replace an existing key without --force" {
  write_key "$K1"
  run "$SCRIPTS/next-game" key new
  [ "$status" -eq 1 ]
  [ "$(cat "$(KEY_FILE)")" = "$K1" ]
}

@test "key new --force starts over and keeps the old key file beside it" {
  write_key "$K1"
  run "$SCRIPTS/next-game" key new --force
  [ "$status" -eq 0 ]
  [[ "$(head -n 1 "$(KEY_FILE)")" =~ $FERNET_SHAPE ]]
  [ "$(head -n 1 "$(KEY_FILE)")" != "$K1" ]
  kept="$(find "$NG_CONFIG_DIR" -name "token-key.replaced-*" | head -n 1)"
  [ "$(cat "$kept")" = "$K1" ]
  [ "$(stat -c %a "$kept")" = 600 ]
  [[ "$output" != *"$K1"* ]]
}

@test "key new creates a key when none exists and no tokens are encrypted" {
  run "$SCRIPTS/next-game" key new
  [ "$status" -eq 0 ]
  [ -f "$(KEY_FILE)" ]
}

@test "key new refuses when encrypted tokens exist and no key does, unless forced" {
  echo 1 > "$NG_TEST_DIR/encrypted-rows"
  run "$SCRIPTS/next-game" key new
  [ "$status" -eq 1 ]
  [ ! -e "$(KEY_FILE)" ]
  run "$SCRIPTS/next-game" key new --force
  [ "$status" -eq 0 ]
  [ -f "$(KEY_FILE)" ]
}

@test "key show asks first, then prints the key to the terminal only, with a do-not-share warning" {
  write_key "$K1"
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 0 ]
  [[ "$output" != *"$K1"* ]]
  grep -qF "$K1" "$NG_TTY"
  grep -qi "chat" "$NG_TTY"
  grep -qi "email" "$NG_TTY"
  grep -qi "repo" "$NG_TTY"
}

@test "key show prints nothing on a wrong answer" {
  write_key "$K1"
  answer nope
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 1 ]
  [[ "$output" != *"$K1"* ]]
  ! grep -qF "$K1" "$NG_TTY"
}

@test "key show is refused when there is no terminal" {
  write_key "$K1"
  NG_TTY="$NG_TEST_DIR/no-such-dir/tty" run "$SCRIPTS/next-game" key show
  [ "$status" -eq 1 ]
  [[ "$output" == *"terminal"* && "$output" != *"$K1"* ]]
}

@test "key saved records only the fingerprint, after confirmation" {
  write_key "$K1"
  answer saved
  run "$SCRIPTS/next-game" key saved
  [ "$status" -eq 0 ]
  [ -f "$(KEY_FILE).saved" ]
  [ "$(stat -c %a "$(KEY_FILE).saved")" = 600 ]
  [[ "$(cat "$(KEY_FILE).saved")" == "$(fingerprint_of "$K1")"* ]]
  ! grep -qF "$K1" "$(KEY_FILE).saved"
  [[ "$output" != *"$K1"* ]]
}

@test "key saved changes nothing on a wrong answer or without a terminal" {
  write_key "$K1"
  answer nope
  run "$SCRIPTS/next-game" key saved
  [ "$status" -eq 1 ]
  [ ! -e "$(KEY_FILE).saved" ]
  NG_TTY="$NG_TEST_DIR/no-such-dir/tty" run "$SCRIPTS/next-game" key saved
  [ "$status" -eq 1 ]
  [ ! -e "$(KEY_FILE).saved" ]
}

@test "key saved needs a key file, and is for the file only, not .env" {
  run "$SCRIPTS/next-game" key saved
  [ "$status" -eq 1 ]
  [[ "$output" == *"No token key"* ]]
  printf 'TOKEN_ENCRYPTION_KEY=%s\n' "$K1" > "$NG_REPO/.env"
  run "$SCRIPTS/next-game" key saved
  [ "$status" -eq 1 ]
  [[ "$output" == *".env"* && "$output" != *"$K1"* ]]
}

@test "once marked saved, key show refuses and names the deliberate way back" {
  write_key "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  : > "$NG_TTY"
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 1 ]
  [[ "$output" == *"marked as saved"* && "$output" == *"key show --force"* ]]
  [[ "$output" != *"$K1"* ]]
  ! grep -qF "$K1" "$NG_TTY"
}

@test "key show --force prints a saved key again, after its own confirmation" {
  write_key "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  answer nope
  run "$SCRIPTS/next-game" key show --force
  [ "$status" -eq 1 ]
  ! grep -qF "$K1" "$NG_TTY"
  answer show
  run "$SCRIPTS/next-game" key show --force
  [ "$status" -eq 0 ]
  [[ "$output" != *"$K1"* ]]
  grep -qF "$K1" "$NG_TTY"
}

@test "key show rejects an unknown option" {
  write_key "$K1"
  run "$SCRIPTS/next-game" key show --all
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game key"* ]]
}

@test "a new key starts unsaved again after key new --force" {
  write_key "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  run "$SCRIPTS/next-game" key new --force
  [ "$status" -eq 0 ]
  [ ! -e "$(KEY_FILE).saved" ]
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 0 ]
  grep -qF "$(head -n 1 "$(KEY_FILE)")" "$NG_TTY"
}

@test "a new key starts unsaved again after key rotate" {
  write_key "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  run "$SCRIPTS/next-game" key rotate
  [ "$status" -eq 0 ]
  [ ! -e "$(KEY_FILE).saved" ]
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 0 ]
}

@test "a saved marker for a different key does not count (key replaced by hand)" {
  write_key "$K2" "$K1"
  printf '%s 2026-01-01\n' "$(fingerprint_of "$K1")" > "$(KEY_FILE).saved"
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 0 ]
  grep -qF "$K2" "$NG_TTY"
}

@test "pruning old keys keeps the saved state, because the newest key did not change" {
  write_key "$K2" "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  printf '%s\n' "$(fingerprint_of "$K2")" > "$NG_TEST_DIR/token-cli-in-use"
  answer prune
  run "$SCRIPTS/next-game" key prune
  [ -f "$(KEY_FILE).saved" ]
}

@test "key show refuses a key file others can read, and says how to fix it" {
  write_key "$K1"
  chmod 644 "$(KEY_FILE)"
  answer show
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 1 ]
  [[ "$output" == *"chmod 600"* && "$output" != *"$K1"* ]]
  ! grep -qF "$K1" "$NG_TTY"
}

@test "key status warns about loose permissions and shows the saved state, never a key" {
  write_key "$K1"
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"not marked as saved"* ]]
  chmod 640 "$(KEY_FILE)"
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"chmod 600"* ]]
  chmod 600 "$(KEY_FILE)"
  answer saved
  "$SCRIPTS/next-game" key saved
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"marked as saved"* && "$output" != *"not marked"* && "$output" != *"$K1"* ]]
}

@test "key show with no key says so" {
  run "$SCRIPTS/next-game" key show
  [ "$status" -eq 1 ]
  [[ "$output" == *"No token key"* ]]
}

@test "key status shows fingerprints and counts, never a key" {
  write_key "$K2" "$K1"
  printf 'keys: x\nencrypted: 2\nplain: 0\nunreadable: 0\nkey: ok\n' > "$NG_TEST_DIR/token-cli-status"
  run "$SCRIPTS/next-game" key status
  [ "$status" -eq 0 ]
  [[ "$output" == *"$(fingerprint_of "$K2")"* && "$output" == *"$(fingerprint_of "$K1")"* ]]
  [[ "$output" == *"encrypted: 2"* ]]
  [[ "$output" != *"$K1"* && "$output" != *"$K2"* ]]
}

@test "backup writes a sidecar with only the fingerprint of the key in use" {
  write_key "$K2" "$K1"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  sidecar="$(ls "$NG_BACKUP_DIR"/*.dump.keyid)"
  [ "$(cat "$sidecar")" = "$(fingerprint_of "$K2")" ]
  [ "$(stat -c %a "$sidecar")" = 600 ]
}

@test "backup writes no sidecar when there is no key" {
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ -z "$(ls "$NG_BACKUP_DIR"/*.keyid 2>/dev/null)" ]
}

@test "the off-machine copy takes the sidecar along, and prune removes it with its dump" {
  write_key "$K1"
  mkdir -p "$NG_TEST_DIR/copy"
  NG_COPY_DIR="$NG_TEST_DIR/copy" run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(find "$NG_TEST_DIR/copy" -name "*.keyid" | wc -l)" -eq 1 ]
  make_dumps 3
  NG_BACKUP_KEEP=1 run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(find "$NG_BACKUP_DIR" -name "*.dump" | wc -l)" -eq "$(find "$NG_BACKUP_DIR" -name "*.keyid" | wc -l)" ]
}

@test "restore warns, without failing, when the backup was made under another key" {
  write_key "$K1"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  fingerprint_of "$K2" > "$NG_TEST_DIR/old.dump.keyid"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" == *"needs key $(fingerprint_of "$K2")"* ]]
  [[ "$output" != *"$K1"* && "$output" != *"$K2"* ]]
}

@test "restore is quiet about keys when the backup matches the current key" {
  write_key "$K1"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  fingerprint_of "$K1" > "$NG_TEST_DIR/old.dump.keyid"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" != *"needs key"* ]]
}

@test "restore accepts an older key kept as a second line" {
  write_key "$K1" "$K2"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  fingerprint_of "$K2" > "$NG_TEST_DIR/old.dump.keyid"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [[ "$output" != *"needs key"* ]]
}

@test "restore of a backup with no sidecar says nothing about keys" {
  write_key "$K1"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" != *"needs key"* ]]
}

@test "encrypt-tokens backs up first, then encrypts inside the backend" {
  write_key "$K1"
  printf 'migrated: 3\nalready_encrypted: 0\nunreadable: 0\n' > "$NG_TEST_DIR/token-cli-encrypt"
  run "$SCRIPTS/next-game" encrypt-tokens
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-encrypt.dump ]]
  dump="$(call_line 'compose exec -T postgres pg_dump')"
  enc="$(call_line 'compose exec -T backend python -m services.token_cli encrypt')"
  [ "$dump" -lt "$enc" ]
  [[ "$output" == *"migrated: 3"* ]]
}

@test "encrypt-tokens does nothing when the backup fails" {
  write_key "$K1"
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" encrypt-tokens
  [ "$status" -ne 0 ]
  [ "$(grep -c token_cli "$NG_TEST_CALLS")" -eq 0 ]
}

@test "encrypt-tokens needs a key" {
  run "$SCRIPTS/next-game" encrypt-tokens
  [ "$status" -ne 0 ]
  [[ "$output" == *"No token key"* ]]
  [ "$(grep -c token_cli "$NG_TEST_CALLS")" -eq 0 ]
}

@test "update and rebuild encrypt tokens after the backup and the rebuild" {
  git init -q -b main "$NG_REPO"
  touch "$NG_REPO/unsaved.txt"   # a dirty tree, so update skips the pull
  for command in update rebuild; do
    : > "$NG_TEST_CALLS"
    run "$SCRIPTS/next-game" "$command"
    [ "$status" -eq 0 ]
    dump="$(call_line 'compose exec -T postgres pg_dump')"
    build="$(call_line 'compose up -d --build')"
    enc="$(call_line 'compose exec -T backend python -m services.token_cli encrypt')"
    [ "$dump" -lt "$build" ] && [ "$build" -lt "$enc" ]
  done
}

@test "a failed encryption step is reported but does not undo the rebuild" {
  touch "$NG_TEST_DIR/token-cli-fails"
  make_repo main
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  [[ "$output" == *"Ready:"* && "$output" == *"next-game encrypt-tokens"* ]]
}

@test "a plain up never changes stored data" {
  write_key "$K1"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ "$(grep -c 'token_cli encrypt\|token_cli rotate' "$NG_TEST_CALLS")" -eq 0 ]
}

@test "key rotate backs up, puts a new key first, keeps the old below, and re-encrypts" {
  write_key "$K1"
  printf 'rotated: 2\nunreadable: 0\n' > "$NG_TEST_DIR/token-cli-rotate"
  run "$SCRIPTS/next-game" key rotate
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-rotate.dump ]]
  [ "$(wc -l < "$(KEY_FILE)")" -eq 2 ]
  [[ "$(sed -n 1p "$(KEY_FILE)")" =~ $FERNET_SHAPE ]]
  [ "$(sed -n 2p "$(KEY_FILE)")" = "$K1" ]
  [ "$(sed -n 1p "$(KEY_FILE)")" != "$K1" ]
  [ "$(stat -c %a "$(KEY_FILE)")" = 600 ]
  dump="$(call_line 'compose exec -T postgres pg_dump')"
  rot="$(call_line 'compose exec -T backend python -m services.token_cli rotate')"
  [ "$dump" -lt "$rot" ]
  [[ "$output" == *"rotated: 2"* && "$output" != *"$K1"* ]]
}

@test "key rotate keeps the same file, so containers that mount it see the change" {
  write_key "$K1"
  before="$(stat -c %i "$(KEY_FILE)")"
  run "$SCRIPTS/next-game" key rotate
  [ "$(stat -c %i "$(KEY_FILE)")" = "$before" ]
}

@test "key rotate does nothing without a key or when the backup fails" {
  run "$SCRIPTS/next-game" key rotate
  [ "$status" -ne 0 ]
  write_key "$K1"
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" key rotate
  [ "$status" -ne 0 ]
  [ "$(cat "$(KEY_FILE)")" = "$K1" ]
}

@test "a failed re-encryption leaves both keys in the file" {
  write_key "$K1"
  touch "$NG_TEST_DIR/token-cli-fails"
  run "$SCRIPTS/next-game" key rotate
  [ "$status" -ne 0 ]
  [ "$(wc -l < "$(KEY_FILE)")" -eq 2 ]
}

@test "key prune removes only keys no stored token needs, after confirmation" {
  write_key "$K1" "$K2"
  fingerprint_of "$K1" > "$NG_TEST_DIR/token-cli-in-use"
  answer "prune"
  run "$SCRIPTS/next-game" key prune
  [ "$status" -eq 0 ]
  [ "$(cat "$(KEY_FILE)")" = "$K1" ]
  [[ "$output" == *"older backups"* ]]
}

@test "key prune never removes the newest key, even when no row uses it" {
  write_key "$K1" "$K2"
  : > "$NG_TEST_DIR/token-cli-in-use"
  answer "prune"
  run "$SCRIPTS/next-game" key prune
  [ "$(head -n 1 "$(KEY_FILE)")" = "$K1" ]
}

@test "key prune changes nothing on a wrong answer or without a terminal" {
  write_key "$K1" "$K2"
  answer "yes"
  run "$SCRIPTS/next-game" key prune
  [ "$status" -eq 1 ]
  [ "$(wc -l < "$(KEY_FILE)")" -eq 2 ]
  NG_TTY="$NG_TEST_DIR/no-such-dir/tty" run "$SCRIPTS/next-game" key prune
  [ "$status" -eq 1 ]
  [ "$(wc -l < "$(KEY_FILE)")" -eq 2 ]
}

@test "key with an unknown subcommand shows its usage" {
  run "$SCRIPTS/next-game" key sing
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game key"* ]]
}

@test "help lists the token commands with a warning" {
  [[ "$(help_entry key)" == *"saved:"* && "$(help_entry key)" == *"show --force"* ]]
  [[ "$(help_entry key)" == *"WARNING:"* ]]
  [[ "$(help_entry key)" == *"Example: next-game key"* ]]
  [[ "$(help_entry encrypt-tokens)" == *"Example: next-game encrypt-tokens"* ]]
}

@test "the compose file mounts the key file read-only for the backend and workers" {
  for service in backend celery celery-sync celery-beat; do
    awk -v svc="  $service:" '$0 == svc {p=1; next} p && /^  [a-z-]+:$/ {exit} p' "$SCRIPTS/../docker-compose.yml" \
      | grep -q 'NG_TOKEN_KEY_FILE:-/dev/null}:/run/secrets/token-key:ro' || { echo "no key mount for $service"; return 1; }
  done
  grep -q 'TOKEN_ENCRYPTION_KEY_FILE: /run/secrets/token-key' "$SCRIPTS/../docker-compose.yml"
}
