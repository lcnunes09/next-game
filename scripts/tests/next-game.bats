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
    cat > /dev/null
    [[ ! -f "$NG_TEST_DIR/list-fails" ]] ;;
  "compose exec -T postgres pg_restore "*) cat > /dev/null ;;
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
  chmod +x "$NG_TEST_DIR/bin/docker" "$NG_TEST_DIR/bin/sleep"

  export PATH="$NG_TEST_DIR/bin:/usr/bin:/bin"
  export NG_REPO="$NG_TEST_DIR/repo"
  export NG_HEALTH_TIMEOUT=3 NG_POLL_SECONDS=1 NG_MAX_RESTARTS=2 NG_DOCKER_TIMEOUT=30
  export NG_DOCKER_DESKTOP=""
  export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
  export NG_BACKUP_DIR="$NG_TEST_DIR/backups"
  # Stands in for the terminal the owner types the confirmation into.
  export NG_TTY="$NG_TEST_DIR/tty"
  : > "$NG_TTY"
}

health_sequence() { printf '%s\n' "$@" > "$NG_TEST_DIR/health"; }
calls() { cat "$NG_TEST_CALLS"; }
count_calls() { grep -cx "$1" "$NG_TEST_CALLS" || true; }
# Line number of the first call that starts with the given text.
call_line() { grep -nF -m 1 -- "$1" "$NG_TEST_CALLS" | cut -d: -f1; }
backups() { find "$NG_BACKUP_DIR" -type f 2>/dev/null | sort; }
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
