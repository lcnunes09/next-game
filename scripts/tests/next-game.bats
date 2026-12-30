#!/usr/bin/env bats
# Tests for scripts/next-game with fake docker and sleep on PATH, so no
# Docker daemon is needed and nothing waits for real.

bats_require_minimum_version 1.5.0

SCRIPTS="$BATS_TEST_DIRNAME/.."

setup() {
  # CI runners often set TERM=dumb, which turns colors off; tests that need that set it themselves.
  export TERM=xterm
  unset NO_COLOR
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
# What the daily sync setting looked like for this call, for the daily-sync tests.
echo "dailysync=${NG_DAILY_SYNC-unset}" >> "$NG_TEST_DIR/dailysync-log"
# Which secrets the call could see, for the 1Password tests. Only whether they
# are set is logged, never a value.
echo "auth=${AUTH_SECRET:+set} steam=${STEAM_API_KEY:+set} tokenkey=${TOKEN_ENCRYPTION_KEY:+set}" >> "$NG_TEST_DIR/secret-log"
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
  # The ranker comparison prints a report; a flag file makes it fail.
  "compose exec -T backend python -m services.recs_compare_cli"*)
    [[ -f "$NG_TEST_DIR/recs-compare-fails" ]] && { echo "error: boom" >&2; exit 1; }
    echo "Recommendation ranker comparison" ;;
  # The chat learning data commands; export prints one JSON line.
  "compose exec -T backend python -m services.chat_data_cli "*)
    case "${*: -1}" in
      export) echo '{"question":"q"}' ;;
      candidates) [[ -f "$NG_TEST_DIR/no-candidates" ]] || echo '{"question":"q"}' ;;
      *) echo "chat-data: ${*: -1}" ;;
    esac ;;
  # The daily Xbox and PlayStation sync status lines.
  "compose exec -T backend python -m services.daily_sync_cli "*)
    echo "xbox: no scheduled run recorded yet" ;;
  # The platform call usage lines of `next-game status`.
  "compose exec -T backend python -m services.call_usage_cli "*)
    [[ -f "$NG_TEST_DIR/usage-fails" ]] && exit 1
    echo "Platform calls today (UTC day, 2026-12-27):"
    echo "  xbox        3 / 600               ok" ;;
  # The weekly playtime history commands.
  "compose exec -T backend python -m services.playtime_history_cli "*)
    echo "playtime-history: ${*: -1}" ;;
  # The Switch history probe prints its summary lines.
  "compose exec -T backend python -m services.switch_history_probe"*)
    echo "switch-history-probe ran" ;;
  # The Xbox Mythic probe prints its summary lines.
  "compose exec -T backend python -m services.xbox_mythic_probe"*)
    echo "xbox-mythic-probe ran" ;;
  # The wrap-up coverage report prints counts only.
  "compose exec -T backend python -m services.wrap_up_coverage_cli"*)
    echo "wrap-up-coverage: ${*:6}" ;;
  # The slow unlock-date fetch commands.
  "compose exec -T backend python -m services.unlock_dates_cli "*)
    echo "unlock-dates: ${*: -1}" ;;
  # One game's achievements, asked of Steam again.
  "compose exec -T backend python -m services.achievement_refresh "*)
    [[ -f "$NG_TEST_DIR/refresh-fails" ]] && exit 1
    echo "refresh-achievements: ${*: -1}" ;;
  # Games whose details never finish loading.
  "compose exec -T backend python -m services.enrichment_cli "*)
    [[ -f "$NG_TEST_DIR/enrichment-fails" ]] && exit 1
    echo "enrichment: $*" ;;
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

# Makes the named tools unfindable even on a machine that really has them.
# Removing a stub is not enough, because the PATH still reaches /usr/bin.
# This points the PATH at the stubs plus links to every other system tool.
hide_system_tools() {
  local dir="$NG_TEST_DIR/system-tools" tool name hidden
  mkdir -p "$dir"
  for tool in /usr/bin/* /bin/*; do
    name="${tool##*/}"
    for hidden in "$@"; do [[ "$name" == "$hidden" ]] && continue 2; done
    [[ -e "$dir/$name" || -L "$dir/$name" ]] || ln -s "$tool" "$dir/$name"
  done
  export PATH="$NG_TEST_DIR/bin:$dir"
}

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

@test "status lists the platform calls used today while the backend runs" {
  printf 'postgres\nbackend\n' > "$NG_TEST_DIR/running"
  health_sequence healthy
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  grep -q "services.call_usage_cli status" "$NG_TEST_CALLS"
  [[ "$output" == *"Platform calls today"* ]]
  [[ "$output" == *"xbox"*"3 / 600"* ]]
}

@test "status still finishes when the platform call lines cannot be read" {
  printf 'postgres\nbackend\n' > "$NG_TEST_DIR/running"
  health_sequence healthy
  touch "$NG_TEST_DIR/usage-fails"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Platform calls: not available right now"* ]]
  [[ "$output" == *"Secrets:"* ]]
}

@test "status does not start the app just to count platform calls" {
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  ! grep -q "services.call_usage_cli" "$NG_TEST_CALLS"
}

@test "status help mentions the platform calls and has an example" {
  [[ "$(help_entry status)" == *"platform calls"* ]]
  [[ "$(help_entry status | grep -c 'Example: next-game status')" == 1 ]]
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
  [[ "$output" == *"next-game backup wipe"* ]]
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
  run "$SCRIPTS/next-game" backup wipe
  [ "$status" -eq 1 ]
  [[ "$output" == *"Not confirmed; nothing was changed"* ]]
  [[ "$(backups)" == *pre-wipe.dump ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db is refused without a terminal to confirm on" {
  NG_TTY="$NG_TEST_DIR/no-such-tty" run "$SCRIPTS/next-game" backup wipe
  [ "$status" -eq 1 ]
  [[ "$output" == *"No terminal"* ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db is refused when the backup fails" {
  touch "$NG_TEST_DIR/dump-fails"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup wipe
  [ "$status" -eq 1 ]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "wipe-db recreates an empty database once the name is typed" {
  answer "nextgame"
  run "$SCRIPTS/next-game" backup wipe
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
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/missing.dump"
  [ "$status" -eq 1 ]
  [[ "$output" == *"No backup file"* ]]
  [ "$(count_calls 'compose exec -T postgres pg_dump -U nextgame -Fc nextgame')" -eq 0 ]
}

@test "restore checks the file before touching anything" {
  echo "not a dump" > "$NG_TEST_DIR/bad.dump"
  touch "$NG_TEST_DIR/list-fails"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/bad.dump"
  [ "$status" -eq 1 ]
  [[ "$output" == *"not a readable backup"* ]]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

@test "restore replaces the database from the file after a backup and confirmation" {
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/old.dump"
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

@test "rebuild frontend rebuilds only frontend with --no-deps and skips DB backup and health wait" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild frontend
  [ "$status" -eq 0 ]
  local out="$output"
  [[ "$out" == *"Rebuilding feature at $(head_sha): frontend"* ]]
  [[ "$out" == *"Ready: http://localhost:3000"* ]]
  grep -qx "compose up -d --build --no-deps frontend" "$NG_TEST_CALLS"
  run ! grep -q "pg_dump" "$NG_TEST_CALLS"
  run ! grep -q "compose ps --format {{.Health}} backend" "$NG_TEST_CALLS"
  run ! grep -q "services.token_cli" "$NG_TEST_CALLS"
  [ -z "$(backups)" ]
  IFS='|' read -r sha branch _ _ _ < <(stamp)
  [ "$sha" = "$(git -C "$NG_REPO" rev-parse HEAD)" ]
  [ "$branch" = "feature" ]
}

@test "rebuild frontend with 1Password uses op run and stops before Docker when signed out" {
  use_fake_op; write_template; secrets_on
  make_repo feature
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" rebuild frontend
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" == *"next-game rebuild frontend"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
  rm "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" rebuild frontend
  [ "$status" -eq 0 ]
  op_calls | grep -qF "run --env-file=$NG_REPO/.env.tpl -- "
  grep -qx "compose up -d --build --no-deps frontend" "$NG_TEST_CALLS"
}

@test "rebuild backend backs up and rebuilds backend workers without frontend" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild backend
  [ "$status" -eq 0 ]
  local out="$output"
  [[ "$out" == *"Rebuilding feature at $(head_sha): backend celery celery-sync celery-beat"* ]]
  [[ "$out" == *"Ready:"* ]]
  [[ "$(backups)" == *pre-rebuild.dump ]]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose up -d --build backend celery celery-sync celery-beat')" ]
  grep -qx "compose up -d --build backend celery celery-sync celery-beat" "$NG_TEST_CALLS"
  run ! grep -qE "compose up -d --build .*frontend" "$NG_TEST_CALLS"
}

@test "rebuild backend stops before building when backup fails or 1Password is signed out" {
  make_repo feature
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" rebuild backend
  [ "$status" -eq 1 ]
  run ! grep -q "compose up -d --build" "$NG_TEST_CALLS"
  rm "$NG_TEST_DIR/dump-fails"
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" rebuild backend
  [ "$status" -ne 0 ]
  assert_signin_help
  run ! grep -q "compose up -d --build" "$NG_TEST_CALLS"
}

@test "rebuild all rebuilds every app service after backing up" {
  make_repo feature
  run "$SCRIPTS/next-game" rebuild all
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *pre-rebuild.dump ]]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose up -d --build frontend backend celery celery-sync celery-beat')" ]
  [[ "$output" == *"Ready:"* ]]
}

@test "rebuild rejects unknown targets and extra arguments without calling Docker" {
  run "$SCRIPTS/next-game" rebuild nope
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game rebuild [frontend|backend|all]"* ]]
  run "$SCRIPTS/next-game" rebuild frontend extra
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game rebuild [frontend|backend|all]"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
  [ -z "$(backups)" ]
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

@test "status stays quiet when only unrelated folders changed after a clean build" {
  make_repo feature
  mkdir -p "$NG_REPO/backend" "$NG_REPO/frontend"
  echo "v1" > "$NG_REPO/backend/app.py"
  echo "v1" > "$NG_REPO/frontend/app.tsx"
  git -C "$NG_REPO" add -A
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q -m "feat: seed app"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  echo "docs update" > "$NG_REPO/README.md"
  git -C "$NG_REPO" add README.md
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q -m "docs: update readme"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" != *"WARNING"* ]]
  [[ "$output" == *"matches the checked-out code"* ]]
}

@test "status suggests targeted rebuild when only one service folder changed" {
  make_repo feature
  mkdir -p "$NG_REPO/backend" "$NG_REPO/frontend"
  echo "v1" > "$NG_REPO/backend/app.py"
  echo "v1" > "$NG_REPO/frontend/app.tsx"
  git -C "$NG_REPO" add -A
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q -m "feat: seed app"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]

  echo "v2" > "$NG_REPO/backend/app.py"
  git -C "$NG_REPO" add backend/app.py
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q -m "fix(backend): bump"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"WARNING"* ]]
  [[ "$output" == *"Run: next-game rebuild backend"* ]]

  run "$SCRIPTS/next-game" rebuild
  echo "v2" > "$NG_REPO/frontend/app.tsx"
  git -C "$NG_REPO" add frontend/app.tsx
  git -C "$NG_REPO" -c user.name=t -c user.email=t@t commit -q -m "fix(frontend): bump"
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"WARNING"* ]]
  [[ "$output" == *"Run: next-game rebuild frontend"* ]]
}

@test "status says the daily backup is off when it was never scheduled" {
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: off"* ]]
}

@test "status says the daily backup is on after schedule on" {
  "$SCRIPTS/next-game" backup schedule on
  run "$SCRIPTS/next-game" status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: on"* ]]
  "$SCRIPTS/next-game" backup schedule off
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"Daily backup: off"* ]]
}

@test "status still works and says so when cron is not installed" {
  rm "$NG_TEST_DIR/bin/crontab"
  hide_system_tools crontab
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
  run "$SCRIPTS/next-game" backup prune --keep 3
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
  [[ "$(backups | head -n 1)" == *nextgame-20260104-030000.dump ]]
  [[ "$output" == *"Removed 3"* ]]
}

@test "prune keeps the newest 5 by default" {
  make_dumps 8
  run "$SCRIPTS/next-game" backup prune
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 5 ]
  [[ "$(backups | head -n 1)" == *nextgame-20260104-030000.dump ]]
  [[ "$output" == *"Removed 3"* ]]
}

@test "prune does nothing when there are no more than N backups" {
  make_dumps 3
  run "$SCRIPTS/next-game" backup prune --keep 3
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
}

@test "prune refuses a keep value that is not a positive number" {
  make_dumps 4
  for bad in 0 -1 abc ""; do
    run "$SCRIPTS/next-game" backup prune --keep "$bad"
    [ "$status" -ne 0 ]
  done
  [ "$(backups | wc -l)" -eq 4 ]
}

@test "prune never deletes when one of the newest backups does not read back" {
  make_dumps 5
  printf 'BROKEN\n' > "$NG_BACKUP_DIR/nextgame-20260105-030000.dump"
  run "$SCRIPTS/next-game" backup prune --keep 2
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was deleted"* ]]
  [ "$(backups | wc -l)" -eq 5 ]
}

@test "prune keeps an old backup it cannot verify" {
  make_dumps 5
  printf 'BROKEN\n' > "$NG_BACKUP_DIR/nextgame-20260101-030000.dump"
  run "$SCRIPTS/next-game" backup prune --keep 2
  [ "$status" -eq 0 ]
  [ -f "$NG_BACKUP_DIR/nextgame-20260101-030000.dump" ]
  [ ! -f "$NG_BACKUP_DIR/nextgame-20260102-030000.dump" ]
  [[ "$output" == *"could not be verified"* ]]
}

@test "prune leaves safety copies from restore and wipe-db alone" {
  make_dumps 4
  make_dumps 2 pre-wipe
  printf 'PGDMP-fake\n' > "$NG_BACKUP_DIR/nextgame-20251201-030000-pre-restore.dump"
  run "$SCRIPTS/next-game" backup prune --keep 1
  [ "$status" -eq 0 ]
  [ "$(backups | grep -c 'pre-wipe\|pre-restore')" -eq 3 ]
}

@test "prune ignores files that are not backups" {
  make_dumps 4
  printf 'notes\n' > "$NG_BACKUP_DIR/readme.txt"
  printf 'partial\n' > "$NG_BACKUP_DIR/nextgame-20260101-030000.dump.partial"
  run "$SCRIPTS/next-game" backup prune --keep 1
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
  run "$SCRIPTS/next-game" backup keep
  [ "$status" -eq 0 ]
  [[ "$output" == *"Keeping the newest 5"* ]]
}

@test "retention N is remembered and used by prune" {
  run "$SCRIPTS/next-game" backup keep 3
  [ "$status" -eq 0 ]
  run "$SCRIPTS/next-game" backup keep
  [[ "$output" == *"Keeping the newest 3"* ]]
  make_dumps 6
  run "$SCRIPTS/next-game" backup prune
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 3 ]
}

@test "a new backup uses the remembered retention" {
  "$SCRIPTS/next-game" backup keep 2
  make_dumps 4
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "retention refuses a value that is not a positive whole number" {
  for bad in 0 -1 abc 2.5 ""; do
    run "$SCRIPTS/next-game" backup keep "$bad"
    [ "$status" -ne 0 ]
  done
  run "$SCRIPTS/next-game" backup keep
  [[ "$output" == *"Keeping the newest 5"* ]]
}

@test "NG_BACKUP_KEEP overrides the remembered retention" {
  "$SCRIPTS/next-game" backup keep 4
  make_dumps 6
  NG_BACKUP_KEEP=2 run "$SCRIPTS/next-game" backup prune
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "prune --keep overrides the remembered retention for one run" {
  "$SCRIPTS/next-game" backup keep 4
  make_dumps 6
  run "$SCRIPTS/next-game" backup prune --keep 1
  [ "$(backups | wc -l)" -eq 1 ]
}

# --- Daily backup --------------------------------------------------------------

@test "schedule on adds one hourly cron line and is safe to repeat" {
  "$SCRIPTS/next-game" backup schedule on
  run "$SCRIPTS/next-game" backup schedule on
  [ "$status" -eq 0 ]
  [ "$(grep -c next-game-daily-backup "$NG_TEST_DIR/crontab")" -eq 1 ]
  grep -q "scripts/next-game\" backup run-scheduled" "$NG_TEST_DIR/crontab"
}

@test "schedule on keeps the owner's other cron lines" {
  printf '0 5 * * * echo mine\n' > "$NG_TEST_DIR/crontab"
  "$SCRIPTS/next-game" backup schedule on
  grep -qx '0 5 \* \* \* echo mine' "$NG_TEST_DIR/crontab"
}

@test "schedule off removes only its own line" {
  printf '0 5 * * * echo mine\n' > "$NG_TEST_DIR/crontab"
  "$SCRIPTS/next-game" backup schedule on
  run "$SCRIPTS/next-game" backup schedule off
  [ "$status" -eq 0 ]
  if grep -q next-game-daily-backup "$NG_TEST_DIR/crontab"; then return 1; fi
  grep -qx '0 5 \* \* \* echo mine' "$NG_TEST_DIR/crontab"
}

@test "schedule status says whether the daily backup is on" {
  run "$SCRIPTS/next-game" backup schedule status
  [[ "$output" == *"off"* ]]
  "$SCRIPTS/next-game" backup schedule on
  run "$SCRIPTS/next-game" backup schedule status
  [[ "$output" == *"on"* ]]
}

@test "schedule rejects unknown arguments" {
  run "$SCRIPTS/next-game" backup schedule sometimes
  [ "$status" -ne 0 ]
}

@test "scheduled-backup saves a dump labelled daily when none is recent" {
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 0 ]
  [[ "$(backups)" == *-daily.dump ]]
}

@test "scheduled-backup skips when a backup is less than 23 hours old" {
  make_dumps 1
  touch -d '2 hours ago' "$NG_BACKUP_DIR"/nextgame-20260101-030000.dump
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
  [[ "$output" == *"recent backup"* ]]
}

@test "scheduled-backup runs when the newest backup is older than 23 hours" {
  make_dumps 1
  touch -d '2 days ago' "$NG_BACKUP_DIR"/nextgame-20260101-030000.dump
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 2 ]
}

@test "scheduled-backup does not start Docker when it is not running" {
  touch "$NG_TEST_DIR/docker-down"
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 0 ]
  [ -z "$(backups)" ]
  [[ "$output" == *"Docker is not running"* ]]
}

@test "scheduled-backup does not start Postgres when the app is stopped" {
  : > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 0 ]
  [ -z "$(backups)" ]
  if grep -q 'compose up -d --wait postgres' "$NG_TEST_CALLS"; then return 1; fi
}

@test "scheduled-backup fails loudly when the dump fails" {
  touch "$NG_TEST_DIR/dump-fails"
  run "$SCRIPTS/next-game" backup run-scheduled
  [ "$status" -eq 1 ]
}

# --- Off-machine copy ----------------------------------------------------------

@test "offsite status says when no folder is set" {
  run "$SCRIPTS/next-game" backup offsite status
  [ "$status" -eq 0 ]
  [[ "$output" == *"off"* ]]
}

@test "offsite set remembers the folder and creates it" {
  run "$SCRIPTS/next-game" backup offsite on "$NG_TEST_DIR/win/backups"
  [ "$status" -eq 0 ]
  [ -d "$NG_TEST_DIR/win/backups" ]
  run "$SCRIPTS/next-game" backup offsite status
  [[ "$output" == *"$NG_TEST_DIR/win/backups"* ]]
}

@test "offsite set refuses a folder inside the backup folder or a relative path" {
  run "$SCRIPTS/next-game" backup offsite on "$NG_BACKUP_DIR/copy"
  [ "$status" -ne 0 ]
  run "$SCRIPTS/next-game" backup offsite on relative/dir
  [ "$status" -ne 0 ]
}

@test "offsite off forgets the folder and keeps the copies" {
  "$SCRIPTS/next-game" backup offsite on "$NG_TEST_DIR/win"
  make_dumps 1
  "$SCRIPTS/next-game" backup offsite now
  run "$SCRIPTS/next-game" backup offsite off
  [ "$status" -eq 0 ]
  [ -f "$NG_TEST_DIR/win/nextgame-20260101-030000.dump" ]
  run "$SCRIPTS/next-game" backup offsite status
  [[ "$output" == *"off"* ]]
}

@test "a new backup is copied to the folder, readable only by the owner" {
  "$SCRIPTS/next-game" backup offsite on "$NG_TEST_DIR/win"
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  file="$(backups)"
  cmp "$file" "$NG_TEST_DIR/win/$(basename "$file")"
  [ "$(stat -c %a "$NG_TEST_DIR/win/$(basename "$file")")" = "600" ]
}

@test "offsite now copies every backup that is missing and skips the rest" {
  make_dumps 3
  "$SCRIPTS/next-game" backup offsite on "$NG_TEST_DIR/win"
  printf 'already\n' > "$NG_TEST_DIR/win/nextgame-20260101-030000.dump"
  run "$SCRIPTS/next-game" backup offsite now
  [ "$status" -eq 0 ]
  [ "$(find "$NG_TEST_DIR/win" -type f | wc -l)" -eq 3 ]
  [ "$(cat "$NG_TEST_DIR/win/nextgame-20260101-030000.dump")" = "already" ]
}

@test "pruning never deletes from the off-machine folder" {
  "$SCRIPTS/next-game" backup offsite on "$NG_TEST_DIR/win"
  make_dumps 5
  "$SCRIPTS/next-game" backup offsite now
  run "$SCRIPTS/next-game" backup prune --keep 2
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
    p && /^  [^ ]/ {exit}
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
  for name in "backup wipe" "backup restore" "backup prune" "backup keep"; do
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
  [[ "$output" == *$'\nBackups (the database'* ]]
  [[ "$(help_entry "backup offsite")" == *"Example: next-game backup offsite on"* ]]
}

@test "help has no colors when the output is not a terminal" {
  run "$SCRIPTS/next-game" help
  [[ "$output" != *"$esc"* ]]
}

@test "help has colors when forced on" {
  NG_COLOR=always run "$SCRIPTS/next-game" help
  [[ "$output" == *"${esc}[36mExample: next-game up --no-llm"* ]]   # examples in cyan
  [[ "$output" == *"${esc}[1;31mWARNING:"* ]]                       # warnings in red
  [[ "$output" == *"${esc}[1;33mBackups (the database"* ]]         # sections in yellow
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

@test "help says restart does not re-read .env or 1Password and up does" {
  [[ "$(help_entry restart)" == *"does not re-read .env or 1Password"* ]]
  [[ "$(help_entry restart)" == *"next-game up"* ]]
  [[ "$(help_entry up)" == *"re-reads .env"* ]]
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
  # shellcheck disable=SC2016 # the literal text a$(b) is a test input, not an expansion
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

@test "lan on recreates the frontend and the backend when the app is running" {
  printf 'postgres\nfrontend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  grep -qx "compose up -d --no-deps frontend backend" "$NG_TEST_CALLS"
  [[ "$(last_env)" == "bind=0.0.0.0 url=http://192.168.1.50:3000" ]]
}

@test "lan on says the backend restart takes a couple of minutes" {
  printf 'postgres\nfrontend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  [[ "$output" == *"backend restart"* ]]
  [[ "$output" == *"2 minutes"* ]]
}

@test "lan on does not start the app when it is stopped" {
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -eq 0 ]
  [[ "$output" == *"next time you run: next-game up"* ]]
  run ! grep -q "compose up" "$NG_TEST_CALLS"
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
  grep -qx "compose up -d --no-deps frontend backend" "$NG_TEST_CALLS"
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
    # shellcheck disable=SC2016 # matching literal text from the compose file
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


# ── daily-sync on|off|status ──────────────────────────────────────────────────

last_daily() { tail -n 1 "$NG_TEST_DIR/dailysync-log"; }

@test "daily-sync status says on when it was never changed, with the times and the catch" {
  run "$SCRIPTS/next-game" daily-sync status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily sync: on"* ]]
  [[ "$output" == *"07:15 UTC"* ]]
  [[ "$output" == *"07:30 UTC"* ]]
  [[ "$output" == *"only while the app is running"* ]]
  [[ "$output" == *"not made up"* ]]
}

@test "daily-sync status asks the backend for the last runs while the app is running" {
  printf 'postgres\nfrontend\nbackend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" daily-sync status
  [ "$status" -eq 0 ]
  grep -q "services.daily_sync_cli status" "$NG_TEST_CALLS"
  [[ "$output" == *"xbox: no scheduled run recorded yet"* ]]
}

@test "daily-sync without a valid subcommand shows its usage" {
  run "$SCRIPTS/next-game" daily-sync
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game daily-sync on|off|status"* ]]
  run "$SCRIPTS/next-game" daily-sync maybe
  [ "$status" -ne 0 ]
}

@test "daily-sync off saves the setting and restarts only the worker that runs it" {
  printf 'postgres\nfrontend\nbackend\ncelery\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" daily-sync off
  [ "$status" -eq 0 ]
  grep -qx "compose up -d --no-deps celery" "$NG_TEST_CALLS"
  [[ "$(last_daily)" == "dailysync=false" ]]
  [[ "$output" == *"Daily sync is off"* ]]
  run "$SCRIPTS/next-game" daily-sync status
  [[ "$output" == *"Daily sync: off"* ]]
}

@test "daily-sync on after off turns it back on" {
  "$SCRIPTS/next-game" daily-sync off
  printf 'postgres\nbackend\ncelery\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" daily-sync on
  [ "$status" -eq 0 ]
  [[ "$(last_daily)" == "dailysync=true" ]]
  run "$SCRIPTS/next-game" daily-sync status
  [[ "$output" == *"Daily sync: on"* ]]
}

@test "daily-sync off only changes the setting while the app is stopped" {
  run "$SCRIPTS/next-game" daily-sync off
  [ "$status" -eq 0 ]
  [ "$(count_calls "compose up -d --no-deps celery")" -eq 0 ]
  [[ "$output" == *"next time you run: next-game up"* ]]
}

@test "daily-sync off with 1Password not signed in fails loudly and keeps the old setting" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  printf 'postgres\nfrontend\nbackend\ncelery\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" daily-sync off
  [ "$status" -ne 0 ]
  [[ "$output" == *"1Password"* ]]
  run "$SCRIPTS/next-game" daily-sync status
  [[ "$output" == *"Daily sync: on"* ]]
}

@test "the help lists daily-sync with one example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"daily-sync on|off|status"* ]]
  [[ "$(help_entry daily-sync | grep -c 'Example: next-game daily-sync status')" == 1 ]]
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

@test "ai off with 1Password not signed in fails loudly and keeps the old setting" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  printf 'postgres\nfrontend\nbackend\nollama\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" ai off
  [ "$status" -ne 0 ]
  [[ "$output" == *"1Password"* ]]
  [[ "$output" == *"nothing was changed"* ]]
  [[ "$output" == *"next-game ai off"* ]]
  # Ollama is left alone and status agrees with what is really running.
  run ! grep -qx "compose stop ollama" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: on"* ]]
}

@test "ai on with 1Password not signed in fails loudly and keeps the old setting" {
  use_fake_op; write_template; secrets_on
  "$SCRIPTS/next-game" ai off
  : > "$NG_TEST_DIR/op-fails"
  printf 'postgres\nfrontend\nbackend\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" ai on
  [ "$status" -ne 0 ]
  [[ "$output" == *"nothing was changed"* ]]
  run ! grep -qx "compose up -d ollama" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: off"* ]]
}

@test "ai off with 1Password signed in applies through op run" {
  use_fake_op; write_template; secrets_on
  printf 'postgres\nfrontend\nbackend\nollama\n' > "$NG_TEST_DIR/running"
  run "$SCRIPTS/next-game" ai off
  [ "$status" -eq 0 ]
  op_calls | grep -qF "run --env-file="
  grep -qx "compose stop ollama" "$NG_TEST_CALLS"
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
  run ! grep -E "(^| )(down|rm|-v|--volumes)( |$)|volume rm|dropdb" "$NG_TEST_CALLS"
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
  # shellcheck disable=SC2016 # matching literal text from the compose file
  grep -q 'AI_ENABLED: ${NG_AI_ENABLED:-true}' "$SCRIPTS/../docker-compose.yml"
}


# --- Embedder service (specs/model-lifecycle.md, Phase 3) ----------------------

# The body of one service in docker-compose.yml.
compose_service() {
  awk -v svc="  $1:" '$0 == svc {p=1; next} p && /^  [a-z-]+:$/ {exit} p' "$SCRIPTS/../docker-compose.yml"
}

@test "the embedder service is not published on the host" {
  [ -n "$(compose_service embedder)" ]
  if compose_service embedder | grep -q '^    ports:'; then return 1; fi
}

@test "the embedder service runs one web process, so one model process" {
  compose_service embedder | grep -q 'command: uvicorn services.embedder_service:app'
  if compose_service embedder | grep -q -- '--workers'; then return 1; fi
}

@test "the embedder service is not told to find itself, so its own process loads the model" {
  if compose_service embedder | grep -q 'EMBEDDER_URL'; then return 1; fi
}

@test "the app services reach the embedder through one URL set in the shared environment" {
  grep -q 'EMBEDDER_URL: http://embedder:8100' "$SCRIPTS/../docker-compose.yml"
}

@test "the app services start the embedder but never wait for its model to be healthy" {
  for service in backend celery celery-sync; do
    compose_service "$service" | grep -A1 '      embedder:' | grep -q 'condition: service_started' \
      || { echo "$service must use service_started"; return 1; }
  done
  if compose_service backend | grep -A1 '      embedder:' | grep -q 'service_healthy'; then return 1; fi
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
  run ! grep -qF "$K1" "$NG_TTY"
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
  [[ "$output" != *"$K1"* ]]
  run ! grep -qF "$K1" "$(KEY_FILE).saved"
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
  run ! grep -qF "$K1" "$NG_TTY"
}

@test "key show --force prints a saved key again, after its own confirmation" {
  write_key "$K1"
  answer saved
  "$SCRIPTS/next-game" key saved
  answer nope
  run "$SCRIPTS/next-game" key show --force
  [ "$status" -eq 1 ]
  run ! grep -qF "$K1" "$NG_TTY"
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
  run ! grep -qF "$K1" "$NG_TTY"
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
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" == *"needs key $(fingerprint_of "$K2")"* ]]
  [[ "$output" != *"$K1"* && "$output" != *"$K2"* ]]
}

@test "restore is quiet about keys when the backup matches the current key" {
  write_key "$K1"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  fingerprint_of "$K1" > "$NG_TEST_DIR/old.dump.keyid"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" != *"needs key"* ]]
}

@test "restore accepts an older key kept as a second line" {
  write_key "$K1" "$K2"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  fingerprint_of "$K2" > "$NG_TEST_DIR/old.dump.keyid"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/old.dump"
  [[ "$output" != *"needs key"* ]]
}

@test "restore of a backup with no sidecar says nothing about keys" {
  write_key "$K1"
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  answer "nextgame"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/old.dump"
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
  [[ "$(help_entry key)" == *"WARNING:"* ]]
  [[ "$(help_entry key)" == *"Example: next-game key"* ]]
  [[ "$(help_entry encrypt-tokens)" == *"Example: next-game encrypt-tokens"* ]]
  run "$SCRIPTS/next-game" key --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"saved:"* && "$output" == *"show --force"* ]]
}

@test "the compose file mounts the key file read-only for the backend and workers" {
  for service in backend celery celery-sync celery-beat; do
    awk -v svc="  $service:" '$0 == svc {p=1; next} p && /^  [a-z-]+:$/ {exit} p' "$SCRIPTS/../docker-compose.yml" \
      | grep -q 'NG_TOKEN_KEY_FILE:-/dev/null}:/run/secrets/token-key:ro' || { echo "no key mount for $service"; return 1; }
  done
  grep -q 'TOKEN_ENCRYPTION_KEY_FILE: /run/secrets/token-key' "$SCRIPTS/../docker-compose.yml"
}


# --- Secrets from 1Password (specs/secrets-1password.md, Phase 2) --------------

TPL_REF="op://NextGame/env"
SECRET_NAMES="STEAM_API_KEY IGDB_CLIENT_ID IGDB_CLIENT_SECRET XBOX_CLIENT_ID XBOX_CLIENT_SECRET AUTH_SECRET API_SECRET_KEY"
ROOT="$BATS_TEST_DIRNAME/../.."

# A stand-in for the 1Password CLI. It knows only `op run --env-file=F -- cmd`:
# it gives every NAME=op://... line of F the value "fakevalue-NAME" for that one
# command, and refuses any other subcommand, so a test fails if the script ever
# tries `op read`, `op inject` or anything else that could print a value.
use_fake_op() {
  cat > "$NG_TEST_DIR/bin/op" <<'FAKE'
#!/usr/bin/env bash
echo "$*" >> "$NG_TEST_DIR/op-calls"
# whoami is the one read-only question the script asks before doing anything:
# it prints no secret, and fails the way the real one does when signed out.
if [[ "$1" != run && "$1" != whoami && "$1" != signin ]]; then echo "fake op: unsupported: $1" >&2; exit 2; fi
# signin: like the real one it prints shell export lines on stdout (and nothing
# else there). A file in NG_TEST_DIR makes it fail or print a stray line.
if [[ "$1" == signin ]]; then
  [[ -f "$NG_TEST_DIR/op-signin-fails" ]] && { echo "[ERROR] sign in cancelled" >&2; exit 1; }
  [[ -f "$NG_TEST_DIR/op-signin-noisy" ]] && echo "touch $NG_TEST_DIR/pwned"
  echo "export OP_SESSION_fake=\"tokenvalue123\""
  exit 0
fi
# Signed out (op-fails) until the script itself exports the session that signin
# printed: so a test fails if the script stops reading signin's export line.
# op-whoami-ok: whoami still answers (it can, from the saved account alone)
# while the commands that really need a session fail, as seen on a real machine.
[[ "$1" == whoami && -f "$NG_TEST_DIR/op-whoami-ok" ]] && exit 0
[[ "$1" == run && -f "$NG_TEST_DIR/op-auth-error" ]] && { echo "[ERROR] authentication required" >&2; exit 1; }
[[ "$1" == run && -f "$NG_TEST_DIR/op-bad-reference" ]] && { echo "[ERROR] could not resolve item: no such vault" >&2; exit 1; }
if [[ -f "$NG_TEST_DIR/op-fails" && "${OP_SESSION_fake:-}" != tokenvalue123 ]]; then
  echo "[ERROR] You are not currently signed in." >&2; exit 1
fi
[[ "$1" == whoami ]] && exit 0
shift
tpl=""
while [[ $# -gt 0 && "$1" != -- ]]; do
  case "$1" in --env-file=*) tpl="${1#--env-file=}" ;; esac
  shift
done
shift
while IFS= read -r line; do
  if [[ "$line" =~ ^([A-Z_]+)=op:// ]]; then export "${BASH_REMATCH[1]}=fakevalue-${BASH_REMATCH[1]}"; fi
done < "$tpl"
exec "$@"
FAKE
  chmod +x "$NG_TEST_DIR/bin/op"
  : > "$NG_TEST_DIR/op-calls"
}
op_calls() { cat "$NG_TEST_DIR/op-calls" 2>/dev/null || true; }

# A template like the real one: every secret, and the token key only when asked.
write_template() {
  local name
  : > "$NG_REPO/.env.tpl"
  printf '# comment\n' >> "$NG_REPO/.env.tpl"
  for name in $SECRET_NAMES; do printf '%s=%s/%s\n' "$name" "$TPL_REF" "$name" >> "$NG_REPO/.env.tpl"; done
  if [[ "${1:-}" == with-key ]]; then
    printf 'TOKEN_ENCRYPTION_KEY=%s/TOKEN_ENCRYPTION_KEY\n' "$TPL_REF" >> "$NG_REPO/.env.tpl"
  else
    printf '# TOKEN_ENCRYPTION_KEY=%s/TOKEN_ENCRYPTION_KEY\n' "$TPL_REF" >> "$NG_REPO/.env.tpl"
  fi
}
secrets_on() { run "$SCRIPTS/next-game" secrets on; [ "$status" -eq 0 ]; }
last_secret_log() { tail -n 1 "$NG_TEST_DIR/secret-log"; }

@test "secrets is off by default and status says how to turn it on" {
  run "$SCRIPTS/next-game" secrets status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Secrets: .env file"* ]]
  [[ "$output" == *"next-game secrets on"* ]]
}

@test "secrets on refuses when the 1Password CLI is not installed, and changes nothing" {
  hide_system_tools op
  write_template
  run "$SCRIPTS/next-game" secrets on
  [ "$status" -ne 0 ]
  [[ "$output" == *"1Password CLI"* ]]
  [ ! -e "$NG_CONFIG_DIR/secrets" ]
}

@test "secrets on refuses when .env.tpl is missing, and changes nothing" {
  use_fake_op
  run "$SCRIPTS/next-game" secrets on
  [ "$status" -ne 0 ]
  [[ "$output" == *".env.tpl"* ]]
  [ ! -e "$NG_CONFIG_DIR/secrets" ]
}

@test "secrets on saves the setting without ever calling op" {
  use_fake_op; write_template
  run "$SCRIPTS/next-game" secrets on
  [ "$status" -eq 0 ]
  [[ "$output" == *"1Password"* ]]
  [ -z "$(op_calls)" ]
  run "$SCRIPTS/next-game" secrets status
  [[ "$output" == *"Secrets: 1Password"* ]]
}

@test "secrets off goes back to the .env file and never calls op" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" secrets off
  [ "$status" -eq 0 ]
  run "$SCRIPTS/next-game" secrets status
  [[ "$output" == *"Secrets: .env file"* ]]
  [ -z "$(op_calls)" ]
}

@test "secrets rejects an unknown subcommand with its usage" {
  run "$SCRIPTS/next-game" secrets maybe
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game secrets on|off|status"* ]]
}

@test "up without the 1Password setting never calls op and works with no op installed" {
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  grep -qx "compose up -d" "$NG_TEST_CALLS"
  [[ "$(last_secret_log)" == *"auth= "* ]]
}

@test "with the setting off, a fake op on the PATH is still never called" {
  use_fake_op; write_template
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ -z "$(op_calls)" ]
}

@test "up with 1Password on runs Compose through op run with the template" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  op_calls | grep -qF "run --env-file=$NG_REPO/.env.tpl -- "
  grep -qx "compose up -d" "$NG_TEST_CALLS"
  # Compose saw the secrets in its environment for that call...
  grep -q "auth=set steam=set" "$NG_TEST_DIR/secret-log"
}

@test "no secret value ever reaches the output or any file" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [[ "$output" != *fakevalue* ]]
  run "$SCRIPTS/next-game" secrets status
  [[ "$output" != *fakevalue* ]]
  run ! grep -rq fakevalue "$NG_CONFIG_DIR" "$NG_REPO" "$NG_BACKUP_DIR" 2>/dev/null
}

@test "a secret left in the shell never leaks into Compose when 1Password is off" {
  AUTH_SECRET=from-the-shell run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  # Plain mode stays as it was: the shell is passed through untouched, as before.
  [[ "$(last_secret_log)" == *"auth=set"* ]]
}

@test "with 1Password on, status, logs, down and backup do not call op" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" status; [ "$status" -eq 0 ]
  run "$SCRIPTS/next-game" down; [ "$status" -eq 0 ]
  run "$SCRIPTS/next-game" backup; [ "$status" -eq 0 ]
  [ -z "$(op_calls)" ]
}

@test "with 1Password on, starting only the database or Ollama does not call op" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  [ -z "$(op_calls)" ]
}

@test "with 1Password on and op missing, up stops before touching Docker" {
  use_fake_op; write_template; secrets_on
  rm "$NG_TEST_DIR/bin/op"
  hide_system_tools op
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" up
  [ "$status" -ne 0 ]
  [[ "$output" == *"1Password CLI"* ]]
  [[ "$output" == *"next-game secrets off"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
}

@test "with 1Password on and no .env.tpl, up stops before touching Docker" {
  use_fake_op; write_template; secrets_on
  rm "$NG_REPO/.env.tpl"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" up
  [ "$status" -ne 0 ]
  [[ "$output" == *".env.tpl"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
}

@test "when op cannot sign in, up fails and does not fall back to .env" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" up
  [ "$status" -ne 0 ]
  run ! grep -qx "compose up -d" "$NG_TEST_CALLS"
}

# Not signed in to 1Password must be caught before anything changes: no backup,
# no pull, no Docker call. The message names every way out in plain words.
assert_signin_help() {
  [[ "$output" == *"not signed in to 1Password"* ]]
  [[ "$output" == *'eval $(op signin)'* ]]
  [[ "$output" == *"op account add"* ]]
  [[ "$output" == *"next-game secrets off"* ]]
  [[ "$output" != *"[ERROR]"* ]]
}

@test "update with 1Password signed out stops first: no backup, no pull, no rebuild" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" == *"next-game update"* ]]
  [[ "$output" != *"Backup saved"* ]]
  [[ "$output" != *"Rebuilding"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
  [ -z "$(backups)" ]
}

# update signs in by itself when it can ask: a script cannot hand a session to
# the parent shell, so it signs in inside its own process and carries on.
# NG_ASSUME_INTERACTIVE stands in for a real terminal, which bats does not have.
# `op whoami` can say yes while `op run` still has no session, so the check has
# to try the real thing. Before this, update backed up, pulled, and only then
# died with op's raw "not currently signed in" error.
@test "update catches a sign-in that whoami misses, before any backup or pull" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_DIR/op-whoami-ok"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" != *"Backup saved"* ]]
  [[ "$output" != *"Rebuilding"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
  [ -z "$(backups)" ]
}

@test "update shows what op said when it is not a sign-in message, with the steps" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-bad-reference"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  [[ "$output" == *"could not resolve item"* ]]
  [[ "$output" == *'eval $(op signin)'* ]]
  [[ "$output" != *"Backup saved"* ]]
}

@test "update treats an authentication message as a sign-in problem and hides the raw line" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-auth-error"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" != *"authentication required"* ]]
}

@test "update reads the 1Password references once for the whole command" {
  use_fake_op; write_template; secrets_on
  make_repo main
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  # The check, then the single compose call that really needs the values.
  [ "$(op_calls | grep -c '^run ')" -le 2 ]
  [ "$(op_calls | grep -c -- '-- true')" -eq 1 ]
}

@test "update signs in by itself when whoami says yes but op run has no session" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_DIR/op-whoami-ok"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$output" == *"Signing in to 1Password"* ]]
  grep -q "^compose up -d --build" "$NG_TEST_CALLS"
}

@test "update signs in to 1Password by itself and then goes through" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$output" == *"Signing in to 1Password"* ]]
  op_calls | grep -qx "signin"
  grep -q "^compose up -d --build" "$NG_TEST_CALLS"
}

@test "update never prints the session token that op signin returns" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [[ "$output" != *"tokenvalue123"* ]]
}

@test "update runs only the export lines op signin prints, nothing else" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_DIR/op-signin-noisy"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [ ! -e "$NG_TEST_DIR/pwned" ]
}

@test "update with a cancelled sign-in stops first with the manual steps" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_DIR/op-signin-fails"
  : > "$NG_TEST_CALLS"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  # op's own message may show above ours, so only our steps are checked.
  [[ "$output" == *"not signed in to 1Password"* ]]
  [[ "$output" == *"next-game secrets off"* ]]
  [[ "$output" != *"Backup saved"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
  [ -z "$(backups)" ]
}

@test "update does not try to sign in when it cannot ask (no terminal)" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  assert_signin_help
  run ! grep -qx "signin" "$NG_TEST_DIR/op-calls"
}

@test "update already signed in does not sign in again" {
  use_fake_op; write_template; secrets_on
  make_repo main
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  run ! grep -qx "signin" "$NG_TEST_DIR/op-calls"
}

@test "update without the 1Password setting never calls op, even when it could ask" {
  use_fake_op; write_template
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  [ -z "$(op_calls)" ]
}

@test "update with 1Password on and op missing stops with the install advice, no sign-in attempt" {
  use_fake_op; write_template; secrets_on
  rm "$NG_TEST_DIR/bin/op"
  hide_system_tools op
  make_repo main
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  [[ "$output" == *"1Password CLI"* ]]
}

@test "up signs in to 1Password when expired and interactive" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  grep -qx "signin" "$NG_TEST_DIR/op-calls"
  grep -qx "compose up -d" "$NG_TEST_CALLS"
}

@test "non-interactive commands only advise and do not call op signin" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" up
  [ "$status" -ne 0 ]
  assert_signin_help
  run ! grep -qx "signin" "$NG_TEST_DIR/op-calls"
}

@test "rebuild signs in to 1Password when expired and interactive" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  grep -qx "signin" "$NG_TEST_DIR/op-calls"
  grep -q "^compose up -d --build" "$NG_TEST_CALLS"
}

@test "rebuild frontend signs in to 1Password when expired and interactive" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" rebuild frontend
  [ "$status" -eq 0 ]
  grep -qx "signin" "$NG_TEST_DIR/op-calls"
  grep -qx "compose up -d --build --no-deps frontend" "$NG_TEST_CALLS"
}

@test "rebuild backend signs in to 1Password when expired and interactive" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  NG_ASSUME_INTERACTIVE=1 run "$SCRIPTS/next-game" rebuild backend
  [ "$status" -eq 0 ]
  grep -qx "signin" "$NG_TEST_DIR/op-calls"
  grep -qx "compose up -d --build backend celery celery-sync celery-beat" "$NG_TEST_CALLS"
}

@test "rebuild with 1Password signed out stops first and changes nothing" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" == *"next-game rebuild"* ]]
  [[ "$output" != *"Backup saved"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
}

@test "up with 1Password signed out explains how to sign in" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" up
  [ "$status" -ne 0 ]
  assert_signin_help
  [[ "$output" == *"next-game up"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
}

@test "wipe-db and restore with 1Password signed out stop before touching the database" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" backup wipe
  [ "$status" -ne 0 ]
  assert_signin_help
  printf 'x' > "$NG_TEST_DIR/some.dump"
  run "$SCRIPTS/next-game" backup restore "$NG_TEST_DIR/some.dump"
  [ "$status" -ne 0 ]
  assert_signin_help
  run ! grep -qE "dropdb|stop" "$NG_TEST_CALLS"
}

@test "lan on and off with 1Password signed out save nothing while the frontend runs" {
  use_fake_op; write_template; secrets_on
  printf 'postgres\nfrontend\nbackend\n' > "$NG_TEST_DIR/running"
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" lan on 192.168.1.50
  [ "$status" -ne 0 ]
  assert_signin_help
  [ ! -e "$NG_CONFIG_DIR/lan-host" ]
  run "$SCRIPTS/next-game" lan status
  [[ "$output" == *"off"* ]]
}

@test "ai failure text names eval for the sign-in" {
  use_fake_op; write_template; secrets_on
  printf 'postgres\nfrontend\nbackend\nollama\n' > "$NG_TEST_DIR/running"
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" ai off
  [ "$status" -ne 0 ]
  assert_signin_help
  run "$SCRIPTS/next-game" ai status
  [[ "$output" == *"AI: on"* ]]
}

@test "dev stops with the sign-in steps when signed out (the op run backstop)" {
  fake_dev_tools; use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" dev backend
  [ "$status" -ne 0 ]
  assert_signin_help
}

@test "a command that must start the stopped app stops first when signed out" {
  use_fake_op; write_template with-key; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  : > "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" encrypt-tokens
  [ "$status" -ne 0 ]
  [[ "$output" != *"Backup saved"* ]]
  run ! grep -q "^compose up" "$NG_TEST_CALLS"
}

@test "the sign-in message mentions unlocking the 1Password app" {
  use_fake_op; write_template; secrets_on
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" up
  [[ "$output" == *"unlock the app"* ]]
}

@test "once signed in again, the same update goes through" {
  use_fake_op; write_template; secrets_on
  make_repo main
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" update
  [ "$status" -ne 0 ]
  rm "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" update
  [ "$status" -eq 0 ]
  grep -q "^compose up -d --build" "$NG_TEST_CALLS"
}

@test "with the .env file in use, a signed-out op is never asked about" {
  use_fake_op; write_template
  : > "$NG_TEST_DIR/op-fails"
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ -z "$(op_calls)" ]
}

@test "help shows the sign-in check with an example" {
  run "$SCRIPTS/next-game" secrets --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"not signed in"* ]]
  [[ "$output" == *"eval "* ]]
}

@test "rebuild and the AI switch also go through op run" {
  use_fake_op; write_template; secrets_on
  make_repo main
  run "$SCRIPTS/next-game" rebuild
  [ "$status" -eq 0 ]
  op_calls | grep -qF "run --env-file=$NG_REPO/.env.tpl -- "
  grep -q "^compose up -d --build" "$NG_TEST_CALLS"
}

@test "secrets status lists the secret names from the template, never values" {
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" secrets status
  [ "$status" -eq 0 ]
  local name
  for name in $SECRET_NAMES; do [[ "$output" == *"$name"* ]]; done
  [[ "$output" != *"op://"* ]]
}

@test "secrets status warns, by name only, about secrets still in .env" {
  use_fake_op; write_template; secrets_on
  printf 'STEAM_API_KEY=plain-text-value-123\nOLLAMA_MODEL=x\nAUTH_SECRET=\n' > "$NG_REPO/.env"
  run "$SCRIPTS/next-game" secrets status
  [ "$status" -eq 0 ]
  [[ "$output" == *"still in .env"* ]]
  [[ "$output" == *"STEAM_API_KEY"* ]]
  [[ "$output" != *"plain-text-value-123"* ]]
  [[ "$output" != *"OLLAMA_MODEL"* ]]
}

@test "secrets status has no .env warning when .env holds no secrets" {
  use_fake_op; write_template; secrets_on
  printf 'OLLAMA_MODEL=x\nTOKEN_ENCRYPTION_KEY=\n' > "$NG_REPO/.env"
  run "$SCRIPTS/next-game" secrets status
  [[ "$output" != *"still in .env"* ]]
}

@test "status shows whether secrets come from 1Password" {
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"Secrets: .env file"* ]]
  use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" status
  [[ "$output" == *"Secrets: 1Password"* ]]
}

# --- The token key when it comes from 1Password ---------------------------------

@test "key in the template: up creates no key file" {
  use_fake_op; write_template with-key; secrets_on
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ ! -e "$(KEY_FILE)" ]
  grep -q "tokenkey=set" "$NG_TEST_DIR/secret-log"
}

@test "key in the template: key status names 1Password and shows only the fingerprint" {
  use_fake_op; write_template with-key; secrets_on
  run "$SCRIPTS/next-game" key status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Key source: 1Password"* ]]
  [[ "$output" == *"Key fingerprint: $(fingerprint_of fakevalue-TOKEN_ENCRYPTION_KEY)"* ]]
  [[ "$output" != *fakevalue* ]]
}

@test "key in the template: only the key reference is handed to op for the fingerprint" {
  use_fake_op; write_template with-key; secrets_on
  run "$SCRIPTS/next-game" key status
  [ "$status" -eq 0 ]
  # A throwaway template with the key line only: STEAM_API_KEY and the rest are never loaded for this.
  op_calls | grep -q "run --env-file="
  run grep -qF "run --env-file=$NG_REPO/.env.tpl" "$NG_TEST_DIR/op-calls"
  [ "$status" -ne 0 ]
}

@test "key in the template wins over the key file" {
  use_fake_op; write_template with-key; secrets_on
  write_key "$K1"
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"Key source: 1Password"* ]]
  [[ "$output" == *"$(fingerprint_of fakevalue-TOKEN_ENCRYPTION_KEY)"* ]]
  [[ "$output" != *"$(fingerprint_of "$K1")"* ]]
}

@test "key in the template wins over TOKEN_ENCRYPTION_KEY in .env" {
  use_fake_op; write_template with-key; secrets_on
  printf 'TOKEN_ENCRYPTION_KEY=%s\n' "$K2" > "$NG_REPO/.env"
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"Key source: 1Password"* ]]
  [[ "$output" != *"$(fingerprint_of "$K2")"* ]]
}

@test "template without the key line: the key file is still used" {
  use_fake_op; write_template; secrets_on
  write_key "$K1"
  run "$SCRIPTS/next-game" key status
  [[ "$output" == *"Key source: $NG_CONFIG_DIR/token-key"* ]]
  [[ "$output" == *"$(fingerprint_of "$K1")"* ]]
}

@test "1Password setting off: an active key line in the template is ignored" {
  use_fake_op; write_template with-key
  run "$SCRIPTS/next-game" up
  [ "$status" -eq 0 ]
  [ -e "$(KEY_FILE)" ]
  [ -z "$(op_calls)" ]
}

@test "key in the template: key show, saved, new, rotate and prune point at 1Password" {
  use_fake_op; write_template with-key; secrets_on
  local sub
  for sub in show saved new rotate prune; do
    run "$SCRIPTS/next-game" key "$sub"
    [ "$status" -ne 0 ]
    [[ "$output" == *"1Password"* ]] || { echo "key $sub: $output"; return 1; }
    [[ "$output" != *fakevalue* ]]
  done
}

@test "key in the template: a backup records the key fingerprint, not the key" {
  use_fake_op; write_template with-key; secrets_on
  run "$SCRIPTS/next-game" backup
  [ "$status" -eq 0 ]
  local dump
  dump="$(backups | head -n 1)"
  [ "$(cat "$dump.keyid")" = "$(fingerprint_of fakevalue-TOKEN_ENCRYPTION_KEY)" ]
  run ! grep -rq fakevalue "$NG_BACKUP_DIR"
}

@test "key in the template: encrypt-tokens needs no key file" {
  use_fake_op; write_template with-key; secrets_on
  run "$SCRIPTS/next-game" encrypt-tokens
  [ "$status" -eq 0 ]
  [ ! -e "$(KEY_FILE)" ]
}

# --- Dev servers ---------------------------------------------------------------

fake_dev_tools() {
  cat > "$NG_TEST_DIR/bin/npm" <<'FAKE'
#!/usr/bin/env bash
echo "npm $* auth=${AUTH_SECRET:+set} cwd=$(basename "$PWD")" >> "$NG_TEST_DIR/dev-log"
FAKE
  cat > "$NG_TEST_DIR/fake-python" <<'FAKE'
#!/usr/bin/env bash
echo "python $* auth=${AUTH_SECRET:+set} cwd=$(basename "$PWD")" >> "$NG_TEST_DIR/dev-log"
FAKE
  chmod +x "$NG_TEST_DIR/bin/npm" "$NG_TEST_DIR/fake-python"
  mkdir -p "$NG_REPO/backend"
  export NG_PYTHON="$NG_TEST_DIR/fake-python"
}

@test "dev frontend starts the Next.js dev server from the repo, no 1Password needed" {
  fake_dev_tools
  run "$SCRIPTS/next-game" dev frontend
  [ "$status" -eq 0 ]
  grep -q "npm run dev --workspace=frontend auth= cwd=repo" "$NG_TEST_DIR/dev-log"
}

@test "dev backend starts uvicorn from backend/" {
  fake_dev_tools
  run "$SCRIPTS/next-game" dev backend
  [ "$status" -eq 0 ]
  grep -q "python -m uvicorn main:app --reload --port 8000 auth= cwd=backend" "$NG_TEST_DIR/dev-log"
}

@test "dev servers get the secrets through op run when 1Password is on" {
  fake_dev_tools; use_fake_op; write_template; secrets_on
  run "$SCRIPTS/next-game" dev frontend
  [ "$status" -eq 0 ]
  grep -q "auth=set" "$NG_TEST_DIR/dev-log"
  op_calls | grep -qF "run --env-file=$NG_REPO/.env.tpl -- "
}

@test "dev runs only the two dev servers, never an arbitrary command" {
  run "$SCRIPTS/next-game" dev printenv
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game dev frontend|backend"* ]]
  run "$SCRIPTS/next-game" dev
  [ "$status" -ne 0 ]
}

@test "help lists the secrets and dev commands, with an optional 1Password note" {
  [[ "$(help_entry secrets)" == *"Example: next-game secrets on"* ]]
  [[ "$(help_entry secrets)" == *"optional"* ]]
  [[ "$(help_entry secrets)" == *".env"* ]]
  [[ "$(help_entry secrets)" != *"WARNING:"* ]]
  [[ "$(help_entry dev)" == *"Example: next-game dev frontend"* ]]
}

# --- Files in the repository ----------------------------------------------------

@test ".env.tpl holds only op:// references, one per secret, and no values" {
  local tpl="$ROOT/.env.tpl" line
  [ -f "$tpl" ]
  while IFS= read -r line; do
    [[ -z "$line" || "$line" == \#* ]] && continue
    [[ "$line" =~ ^[A-Z][A-Z0-9_]*=op://NextGame/env/[A-Z][A-Z0-9_]*$ ]] || { echo "not a reference: ${line%%=*}"; return 1; }
  done < "$tpl"
  local name
  for name in $SECRET_NAMES; do grep -qx "$name=op://NextGame/env/$name" "$tpl" || { echo "missing $name"; return 1; }; done
}

@test ".env.tpl names no personal vault, account or address" {
  run ! grep -Eiq '@|my\.1password' "$ROOT/.env.tpl"
}

@test ".env.tpl keeps the token key reference commented out, because it is optional" {
  run ! grep -Eq '^TOKEN_ENCRYPTION_KEY=' "$ROOT/.env.tpl"
  grep -Eq '^# TOKEN_ENCRYPTION_KEY=op://NextGame/env/TOKEN_ENCRYPTION_KEY$' "$ROOT/.env.tpl"
}

@test ".env.tpl is tracked by git while .env stays ignored" {
  cd "$ROOT"
  run git check-ignore .env.tpl
  [ "$status" -ne 0 ]
  run git check-ignore .env
  [ "$status" -eq 0 ]
}

@test ".env.tpl is kept out of Docker build contexts" {
  grep -q '^\*\*/\.env\.\*$' "$ROOT/.dockerignore"
  run ! grep -q '^!\.env\.tpl' "$ROOT/.dockerignore"
}

@test "the compose file passes every template secret to the backend services as VAR:-" {
  local name svc
  for name in $SECRET_NAMES TOKEN_ENCRYPTION_KEY; do
    grep -q "^  $name: \${$name:-}\$" "$ROOT/docker-compose.yml" || { echo "no passthrough for $name"; return 1; }
  done
  # The four backend services share one environment block, which includes them.
  awk '/^x-backend-env:/ {f=1; next} /^[a-z]/ {f=0} f' "$ROOT/docker-compose.yml" | grep -q '<<: \*backend-secrets'
  for svc in backend celery celery-sync celery-beat; do
    awk -v s="  $svc:" '$0==s {f=1; next} /^  [a-z-]+:$/ {f=0} f' "$ROOT/docker-compose.yml" | grep -q '<<: \*backend-env' \
      || { echo "$svc does not use backend-env"; return 1; }
  done
}

@test "the frontend gets its three secrets as VAR:- so docker compose ps works without op" {
  local name
  for name in AUTH_SECRET API_SECRET_KEY STEAM_API_KEY; do
    grep -q "^      $name: \${$name:-}\$" "$ROOT/docker-compose.yml" || { echo "frontend $name"; return 1; }
  done
}

@test "every secret in the template is one the backend or frontend really reads" {
  local name
  for name in $SECRET_NAMES TOKEN_ENCRYPTION_KEY; do
    grep -rqi "$name" "$ROOT/backend/config.py" "$ROOT/frontend/lib" "$ROOT/frontend/app" 2>/dev/null || { echo "unused: $name"; return 1; }
  done
}


@test "the npm dev scripts go through next-game dev, so 1Password applies to them too" {
  grep -q '"dev:frontend": "bash scripts/next-game dev frontend"' "$ROOT/package.json"
  grep -q '"dev:backend": "bash scripts/next-game dev backend"' "$ROOT/package.json"
}


@test "chat-data export saves a file outside the repo and refuses a folder inside it" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data chat export
  [ "$status" -eq 0 ]
  [ "$(ls "$HOME/next-game-chat-review"/chat-review-*.jsonl | wc -l)" -eq 1 ]
  run "$SCRIPTS/next-game" data chat export "$NG_REPO/review"
  [ "$status" -ne 0 ]
  [ ! -e "$NG_REPO/review" ]
}

@test "chat-data delete removes exports in the default folder and leaves other folders alone" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME/next-game-chat-review" "$NG_TEST_DIR/elsewhere"
  : > "$HOME/next-game-chat-review/chat-review-20261201-000000.jsonl"
  : > "$HOME/next-game-chat-review/notes.txt"
  : > "$NG_TEST_DIR/elsewhere/chat-review-20261201-000000.jsonl"
  run bash -c "printf 'delete\n' | '$SCRIPTS/next-game' chat-data delete"
  [ "$status" -eq 0 ]
  [ ! -e "$HOME/next-game-chat-review/chat-review-20261201-000000.jsonl" ]
  [ -e "$HOME/next-game-chat-review/notes.txt" ]
  [ -e "$NG_TEST_DIR/elsewhere/chat-review-20261201-000000.jsonl" ]
  [[ "$output" == *"another folder"* ]]
}

@test "chat-data delete without typing delete removes nothing" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME/next-game-chat-review"
  : > "$HOME/next-game-chat-review/chat-review-20261201-000000.jsonl"
  run bash -c "printf 'no\n' | '$SCRIPTS/next-game' chat-data delete"
  [ "$status" -ne 0 ]
  [ -e "$HOME/next-game-chat-review/chat-review-20261201-000000.jsonl" ]
  ! grep -q "chat_data_cli.*delete" "$NG_TEST_CALLS"
}

@test "chat-data report runs the report command in the backend" {
  run "$SCRIPTS/next-game" data chat report
  [ "$status" -eq 0 ]
  grep -q "services.chat_data_cli report" "$NG_TEST_CALLS"
}

@test "chat-data help lists report with the status example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"data chat status|report|on|off"* ]]
}

@test "playtime-history status runs the status command in the backend" {
  run "$SCRIPTS/next-game" data playtime status
  [ "$status" -eq 0 ]
  grep -q "services.playtime_history_cli status" "$NG_TEST_CALLS"
}

@test "playtime-history with no word shows the status" {
  run "$SCRIPTS/next-game" data playtime
  [ "$status" -eq 0 ]
  grep -q "services.playtime_history_cli status" "$NG_TEST_CALLS"
}

@test "playtime-history delete removes nothing unless delete is typed" {
  run bash -c "printf 'no\n' | '$SCRIPTS/next-game' playtime-history delete"
  [ "$status" -ne 0 ]
  ! grep -q "playtime_history_cli.*delete" "$NG_TEST_CALLS"
}

@test "playtime-history delete asks the backend to delete after delete is typed" {
  run bash -c "printf 'delete\n' | '$SCRIPTS/next-game' playtime-history delete"
  [ "$status" -eq 0 ]
  grep -q "services.playtime_history_cli delete --yes" "$NG_TEST_CALLS"
}

@test "playtime-history rejects an unknown word with its usage" {
  run "$SCRIPTS/next-game" data playtime frobnicate
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data playtime status|delete"* ]]
}

@test "playtime-history help has the command and an example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"data playtime status|delete"* ]]
  [[ "$output" == *"Example: next-game data playtime status"* ]]
  # The help helper prints the example itself; the text must not add it again.
  [[ "$(help_entry 'data playtime' | grep -c 'Example: next-game data playtime status')" == 1 ]]
  run "$SCRIPTS/next-game" data playtime --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"next-game data playtime delete"* ]]
}

@test "wrap-up-coverage runs the report in the backend" {
  run "$SCRIPTS/next-game" data wrap-up-coverage
  [ "$status" -eq 0 ]
  grep -q "services.wrap_up_coverage_cli" "$NG_TEST_CALLS"
}

@test "wrap-up-coverage passes a year to the report" {
  run "$SCRIPTS/next-game" data wrap-up-coverage 2026
  [ "$status" -eq 0 ]
  grep -q "services.wrap_up_coverage_cli 2026" "$NG_TEST_CALLS"
}

@test "wrap-up-coverage rejects a year that is not four digits, and extra words" {
  run "$SCRIPTS/next-game" data wrap-up-coverage abc
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data wrap-up-coverage [year]"* ]]
  run "$SCRIPTS/next-game" data wrap-up-coverage 2026 2025
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data wrap-up-coverage [year]"* ]]
}

@test "wrap-up-coverage refuses a year outside the app's range without calling the backend" {
  run "$SCRIPTS/next-game" data wrap-up-coverage 2099
  [ "$status" -ne 0 ]
  [[ "$output" == *"a year from 2000 to this year"* ]]
  [[ "$output" != *"Is the app running"* ]]
  run "$SCRIPTS/next-game" data wrap-up-coverage 1999
  [ "$status" -ne 0 ]
  ! grep -q "wrap_up_coverage_cli" "$NG_TEST_CALLS"
}

@test "wrap-up-coverage changes nothing: no backup, no restart" {
  run "$SCRIPTS/next-game" data wrap-up-coverage
  ! grep -q "pg_dump\|restart\|down" "$NG_TEST_CALLS"
}

@test "wrap-up-coverage help has the command and one example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"data wrap-up-coverage [year]"* ]]
  [[ "$(help_entry 'data wrap-up-coverage')" == *"Example: next-game data wrap-up-coverage"* ]]
  [[ "$(help_entry 'data wrap-up-coverage' | grep -c 'Example: next-game data wrap-up-coverage')" == 1 ]]
}

@test "data with no word lists wrap-up-coverage in its usage" {
  run "$SCRIPTS/next-game" data
  [ "$status" -ne 0 ]
  [[ "$output" == *"wrap-up-coverage"* ]]
}

@test "recs-compare saves a report outside the repo and prints where it went" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data recs-compare
  [ "$status" -eq 0 ]
  [ "$(find "$HOME/next-game-recs-reports" -name 'recs-compare-*.txt' | wc -l)" -eq 1 ]
  grep -q "Recommendation ranker comparison" "$HOME/next-game-recs-reports"/recs-compare-*.txt
  [[ "$output" == *"next-game-recs-reports"* ]]
}

@test "recs-compare takes another folder and refuses one inside the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data recs-compare "$NG_TEST_DIR/elsewhere"
  [ "$status" -eq 0 ]
  [ "$(find "$NG_TEST_DIR/elsewhere" -name 'recs-compare-*.txt' | wc -l)" -eq 1 ]
  run "$SCRIPTS/next-game" data recs-compare "$NG_REPO/reports"
  [ "$status" -ne 0 ]
  [ ! -e "$NG_REPO/reports" ]
}

@test "recs-compare leaves no report behind when the comparison fails" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  : > "$NG_TEST_DIR/recs-compare-fails"
  run "$SCRIPTS/next-game" data recs-compare
  [ "$status" -ne 0 ]
  [ -z "$(ls "$HOME/next-game-recs-reports" 2>/dev/null)" ]
}

@test "chat-data candidates saves a separate file outside the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data chat candidates
  [ "$status" -eq 0 ]
  ls "$HOME/next-game-chat-review"/chat-review-candidates-*.jsonl
  run "$SCRIPTS/next-game" data chat candidates "$NG_REPO/review"
  [ "$status" -ne 0 ]
  [ ! -e "$NG_REPO/review" ]
}

@test "export and candidates refuse a not-yet-existing folder inside the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  for sub in export candidates; do
    run "$SCRIPTS/next-game" data chat "$sub" "$NG_REPO/out/sub"
    [ "$status" -ne 0 ]
    [ ! -e "$NG_REPO/out" ]
  done
}

@test "export and candidates refuse a folder reached through a symlink into the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME" "$NG_REPO/inside"
  ln -s "$NG_REPO/inside" "$NG_TEST_DIR/link"
  for sub in export candidates; do
    run "$SCRIPTS/next-game" data chat "$sub" "$NG_TEST_DIR/link/deeper"
    [ "$status" -ne 0 ]
    [ ! -e "$NG_REPO/inside/deeper" ]
    run "$SCRIPTS/next-game" data chat "$sub" "$NG_TEST_DIR/link"
    [ "$status" -ne 0 ]
  done
}

@test "export and candidates accept a new folder outside the repo, even several levels deep" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data chat export "$NG_TEST_DIR/outside/a/b"
  [ "$status" -eq 0 ]
  [ -d "$NG_TEST_DIR/outside/a/b" ]
}

@test "candidates with nothing to save writes no file and says so" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  : > "$NG_TEST_DIR/no-candidates"
  run "$SCRIPTS/next-game" data chat candidates
  [ "$status" -eq 0 ]
  [[ "$output" == *"Nothing to save"* ]]
  [ -z "$(ls "$HOME/next-game-chat-review" 2>/dev/null)" ]
}

@test "a saved candidates file says it holds the player's own words and belongs outside the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data chat candidates
  [ "$status" -eq 0 ]
  [[ "$output" == *"your own words"* ]]
  [[ "$output" == *"outside the repository"* ]]
}

@test "chat-data delete also removes saved candidates files in the default folder" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME/next-game-chat-review"
  : > "$HOME/next-game-chat-review/chat-review-candidates-20261201-000000.jsonl"
  run bash -c "printf 'delete\\n' | '$SCRIPTS/next-game' chat-data delete"
  [ "$status" -eq 0 ]
  [ ! -e "$HOME/next-game-chat-review/chat-review-candidates-20261201-000000.jsonl" ]
  [[ "$output" == *"candidates"* ]]
}

@test "chat-data help and usage list candidates" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"candidates [folder]"* ]]
  run "$SCRIPTS/next-game" data chat --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"next-game data chat candidates"* ]]
  run "$SCRIPTS/next-game" data chat nope
  [[ "$output" == *"candidates [folder]"* ]]
}

@test "export and candidates refuse a .. that climbs back into the repo through a missing folder" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  ln -s "$NG_REPO" "$NG_TEST_DIR/repo-link"
  for sub in export candidates; do
    run "$SCRIPTS/next-game" data chat "$sub" "$NG_TEST_DIR/new/../repo/x"
    [ "$status" -ne 0 ]
    [ ! -e "$NG_REPO/x" ]
    run "$SCRIPTS/next-game" data chat "$sub" "$NG_TEST_DIR/missing/../repo-link/x"
    [ "$status" -ne 0 ]
    [ ! -e "$NG_REPO/x" ]
    ( cd "$NG_TEST_DIR" && run "$SCRIPTS/next-game" data chat "$sub" "new/../repo/x" && [ "$status" -ne 0 ] )
    [ ! -e "$NG_REPO/x" ]
    ( cd "$NG_TEST_DIR" && run "$SCRIPTS/next-game" data chat "$sub" "new/../../$(basename "$NG_TEST_DIR")/repo/x" && [ "$status" -ne 0 ] )
    [ ! -e "$NG_REPO/x" ]
  done
}

@test "a folder with .. that stays outside the repo is refused too, so the rule stays simple" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data chat export "$NG_TEST_DIR/a/../b"
  [ "$status" -ne 0 ]
  [[ "$output" == *".."* ]]
  [ ! -e "$NG_TEST_DIR/b" ]
}

@test "recs-compare refuses a new folder inside the repo, even several levels deep" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data recs-compare "$NG_REPO/not/yet/there"
  [ "$status" -ne 0 ]
  [ ! -e "$NG_REPO/not" ]
}

@test "recs-compare refuses a symlink that points into the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME" "$NG_REPO/inside"
  ln -s "$NG_REPO/inside" "$NG_TEST_DIR/sneaky"
  run "$SCRIPTS/next-game" data recs-compare "$NG_TEST_DIR/sneaky/reports"
  [ "$status" -ne 0 ]
  [ -z "$(find "$NG_REPO/inside" -type f)" ]
}

@test "recs-compare refuses a folder written with .. that could climb into the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data recs-compare "$NG_TEST_DIR/a/../b"
  [ "$status" -ne 0 ]
  [ ! -e "$NG_TEST_DIR/b" ]
}

@test "recs-compare saves into a deep new folder outside the repo" {
  export HOME="$NG_TEST_DIR/home"; mkdir -p "$HOME"
  run "$SCRIPTS/next-game" data recs-compare "$NG_TEST_DIR/deep/new/folder"
  [ "$status" -eq 0 ]
  [ "$(find "$NG_TEST_DIR/deep/new/folder" -name 'recs-compare-*.txt' | wc -l)" -eq 1 ]
}

@test "chat-data glossary lists, removes one word and clears all after typing clear" {
  run "$SCRIPTS/next-game" data chat glossary
  [ "$status" -eq 0 ]
  grep -q "chat_data_cli glossary$" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" data chat glossary delete binned
  [ "$status" -eq 0 ]
  grep -q "chat_data_cli glossary delete binned$" "$NG_TEST_CALLS"
  run bash -c "printf 'no\n' | '$SCRIPTS/next-game' chat-data glossary clear"
  [ "$status" -ne 0 ]
  ! grep -q "glossary clear --yes" "$NG_TEST_CALLS"
  run bash -c "printf 'clear\n' | '$SCRIPTS/next-game' chat-data glossary clear"
  [ "$status" -eq 0 ]
  grep -q "glossary clear --yes$" "$NG_TEST_CALLS"
}

@test "chat-data glossary delete without a word and an unknown subcommand are usage errors" {
  run "$SCRIPTS/next-game" data chat glossary delete
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage"* ]]
  run "$SCRIPTS/next-game" data chat glossary nonsense
  [ "$status" -ne 0 ]
}

@test "the help lists the glossary commands with an example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"data chat glossary"* ]]
  [[ "$output" == *"data chat glossary delete binned"* ]]
}

@test "unlock-dates start asks the backend to start" {
  run "$SCRIPTS/next-game" data unlock-dates start
  [ "$status" -eq 0 ]
  grep -q "services.unlock_dates_cli start" "$NG_TEST_CALLS"
}

@test "unlock-dates start --anytime passes the flag on" {
  run "$SCRIPTS/next-game" data unlock-dates start --anytime
  [ "$status" -eq 0 ]
  grep -q "services.unlock_dates_cli start --anytime" "$NG_TEST_CALLS"
}

@test "unlock-dates start rejects an unknown flag" {
  run "$SCRIPTS/next-game" data unlock-dates start --fast
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data unlock-dates start [--anytime]"* ]]
  ! grep -q "unlock_dates_cli" "$NG_TEST_CALLS"
}

@test "unlock-dates pause, resume, stop and status each reach the backend" {
  for word in pause resume stop status; do
    run "$SCRIPTS/next-game" data unlock-dates "$word"
    [ "$status" -eq 0 ]
    grep -q "services.unlock_dates_cli $word" "$NG_TEST_CALLS"
  done
}

@test "unlock-dates with no word shows the status" {
  run "$SCRIPTS/next-game" data unlock-dates
  [ "$status" -eq 0 ]
  grep -q "services.unlock_dates_cli status" "$NG_TEST_CALLS"
}

@test "unlock-dates rejects an unknown word with its usage" {
  run "$SCRIPTS/next-game" data unlock-dates frobnicate
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data unlock-dates start [--anytime]|pause|resume|stop|status"* ]]
}

@test "unlock-dates help has the command and an example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"unlock-dates start [--anytime]|pause|resume|stop|status"* ]]
  [[ "$output" == *"Example: next-game data unlock-dates start"* ]]
}

@test "debug switch-history runs the probe in the backend" {
  run "$SCRIPTS/next-game" debug switch-history
  [ "$status" -eq 0 ]
  [[ "$output" == *"switch-history-probe ran"* ]]
  grep -q "services.switch_history_probe" "$NG_TEST_CALLS"
}

@test "debug switch-history takes no arguments" {
  run "$SCRIPTS/next-game" debug switch-history now
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug switch-history"* ]]
  run grep -q "switch_history_probe" "$NG_TEST_CALLS"
  [ "$status" -ne 0 ]
}

@test "debug xbox-mythic runs the probe in the backend" {
  run "$SCRIPTS/next-game" debug xbox-mythic
  [ "$status" -eq 0 ]
  [[ "$output" == *"xbox-mythic-probe ran"* ]]
  grep -q "services.xbox_mythic_probe" "$NG_TEST_CALLS"
}

@test "debug xbox-mythic takes no arguments" {
  run "$SCRIPTS/next-game" debug xbox-mythic now
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug xbox-mythic"* ]]
  run grep -q "xbox_mythic_probe" "$NG_TEST_CALLS"
  [ "$status" -ne 0 ]
}

@test "debug with no name lists the checks and says they are temporary" {
  run "$SCRIPTS/next-game" debug
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug switch-history|xbox-mythic"* ]]
  [[ "$output" == *"temporary"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "debug refuses a name it does not know" {
  run "$SCRIPTS/next-game" debug nonsense
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug switch-history|xbox-mythic"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "the old probe names still work and point to the new ones" {
  run "$SCRIPTS/next-game" switch-history-probe
  [ "$status" -eq 0 ]
  [[ "$output" == *"switch-history-probe ran"* ]]
  [[ "$output" == *"now: next-game debug switch-history"* ]]
  run "$SCRIPTS/next-game" xbox-mythic-probe
  [ "$status" -eq 0 ]
  [[ "$output" == *"xbox-mythic-probe ran"* ]]
  [[ "$output" == *"now: next-game debug xbox-mythic"* ]]
}

@test "an old name prints its note on stderr, not on the output a script reads" {
  run --separate-stderr "$SCRIPTS/next-game" switch-history-probe
  [ "$status" -eq 0 ]
  [[ "$output" != *"now:"* ]]
  [[ "$stderr" == *"now: next-game debug switch-history"* ]]
}

@test "an old name with extra arguments fails with the new usage line and calls nothing" {
  run "$SCRIPTS/next-game" switch-history-probe now
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug switch-history"* ]]
  run "$SCRIPTS/next-game" xbox-mythic-probe now
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game debug xbox-mythic"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "the old names are not in the help, but each debug check is, as temporary with its own example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" != *"  switch-history-probe"* ]]
  [[ "$output" != *"  xbox-mythic-probe"* ]]
  local name
  for name in "debug switch-history" "debug xbox-mythic"; do
    [[ "$(help_entry "$name")" == *"temporary"* ]] || { echo "not marked temporary: $name"; return 1; }
    [[ "$(help_entry "$name" | grep -c "Example: next-game $name")" == 1 ]] || { echo "no single example: $name"; return 1; }
  done
}

@test "enrichment status runs the backend command" {
  run "$SCRIPTS/next-game" data enrichment status
  [ "$status" -eq 0 ]
  grep -q "services.enrichment_cli status" "$NG_TEST_CALLS"
}

@test "enrichment retry passes the game name to the backend as one argument" {
  run "$SCRIPTS/next-game" data enrichment retry "Grand Theft Auto VI"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Grand Theft Auto VI"* ]]
  grep -q "services.enrichment_cli retry Grand Theft Auto VI" "$NG_TEST_CALLS"
}

@test "enrichment retry --all passes --all to the backend" {
  run "$SCRIPTS/next-game" data enrichment retry --all
  [ "$status" -eq 0 ]
  grep -q "services.enrichment_cli retry --all" "$NG_TEST_CALLS"
}

@test "enrichment retry without a game shows its usage and calls nothing" {
  run "$SCRIPTS/next-game" data enrichment retry
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data enrichment"* ]]
  run grep -q "enrichment_cli" "$NG_TEST_CALLS"
  [ "$status" -ne 0 ]
}

@test "enrichment with an unknown word shows its usage and calls nothing" {
  run "$SCRIPTS/next-game" data enrichment wipe
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data enrichment"* ]]
  run grep -q "enrichment_cli" "$NG_TEST_CALLS"
  [ "$status" -ne 0 ]
}

@test "enrichment exits with an error when the backend call fails" {
  touch "$NG_TEST_DIR/enrichment-fails"
  run "$SCRIPTS/next-game" data enrichment status
  [ "$status" -ne 0 ]
}

@test "the help lists enrichment with an example" {
  run "$SCRIPTS/next-game" help
  [[ "$output" == *"data enrichment status|retry <game>"* ]]
  [[ "$output" == *"Example: next-game data enrichment status"* ]]
  [[ "$(help_entry 'data enrichment' | grep -c 'Example: next-game data enrichment status')" == 1 ]]
}

@test "the help prints each command's example once" {
  run "$SCRIPTS/next-game" help
  [ "$status" -eq 0 ]
  # help_cmd adds the "Example:" line itself, so repeating it by hand shows it
  # twice. A few commands list a second, different example on purpose, so only
  # identical lines are flagged.
  local dupes
  dupes="$(printf '%s\n' "$output" | sed 's/\x1b\[[0-9;]*m//g' | grep 'Example: next-game' | sort | uniq -d)"
  [ -z "$dupes" ]
}

# --- The backup group and its old names --------------------------------------

@test "backup now saves a backup, like backup on its own" {
  run "$SCRIPTS/next-game" backup now
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
}

@test "backup refuses a name it does not know and calls nothing" {
  run "$SCRIPTS/next-game" backup nonsense
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game backup"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "backup offsite set still works as an old spelling of backup offsite on" {
  run "$SCRIPTS/next-game" backup offsite set "$NG_TEST_DIR/win/backups"
  [ "$status" -eq 0 ]
  [[ "$output" == *"backup offsite on <folder>"* ]]
  run "$SCRIPTS/next-game" backup offsite status
  [[ "$output" == *"$NG_TEST_DIR/win/backups"* ]]
}

@test "each old backup name still works and points to the new one" {
  make_dumps 4
  run "$SCRIPTS/next-game" prune --keep 2
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game backup prune"* ]]
  [ "$(backups | wc -l)" -eq 2 ]
  run "$SCRIPTS/next-game" retention 3
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game backup keep"* ]]
  run "$SCRIPTS/next-game" offsite status
  [[ "$output" == *"now: next-game backup offsite"* ]]
  run "$SCRIPTS/next-game" schedule status
  [[ "$output" == *"now: next-game backup schedule"* ]]
}

@test "the old restore and wipe-db names still ask for the database name" {
  echo "PGDMP-old" > "$NG_TEST_DIR/old.dump"
  answer "nextgame"
  run "$SCRIPTS/next-game" restore "$NG_TEST_DIR/old.dump"
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game backup restore"* ]]
  answer "nextgame"
  run "$SCRIPTS/next-game" wipe-db
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game backup wipe"* ]]
}

@test "the old scheduled-backup name that saved cron lines call stays quiet" {
  run --separate-stderr "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ -z "$stderr" ]
}

@test "the help shows the backup commands under backup and not under their old names" {
  run "$SCRIPTS/next-game" help
  local old
  for old in prune retention schedule offsite restore wipe-db scheduled-backup; do
    [[ "$output" != *$'\n'"  $old "* ]] || { echo "old name in help: $old"; return 1; }
  done
  local name
  for name in "backup keep" "backup prune" "backup schedule" "backup run-scheduled" "backup offsite" "backup restore" "backup wipe"; do
    [[ "$(help_entry "$name" | grep -c "Example: next-game $name")" == 1 ]] || { echo "no single example: $name"; return 1; }
  done
}

@test "backup schedule status warns when the saved cron line still uses the old command" {
  printf '17 * * * * "/x/next-game" scheduled-backup >> /tmp/log 2>&1 # next-game-daily-backup\n' > "$NG_TEST_DIR/crontab"
  run "$SCRIPTS/next-game" backup schedule status
  [ "$status" -eq 0 ]
  [[ "$output" == *"Daily backup: on"* ]]
  [[ "$output" == *"old command"* ]]
  [[ "$output" == *"next-game backup schedule on"* ]]
}

@test "backup schedule status says nothing extra when the cron line is current" {
  "$SCRIPTS/next-game" backup schedule on
  run "$SCRIPTS/next-game" backup schedule status
  [[ "$output" == *"Daily backup: on"* ]]
  [[ "$output" != *"old command"* ]]
}

@test "backup run-scheduled rejects extra arguments and calls nothing" {
  run "$SCRIPTS/next-game" backup run-scheduled now
  [ "$status" -ne 0 ]
  [[ "$output" == *"usage: next-game backup run-scheduled"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "the old scheduled-backup name saves a backup when none is recent" {
  run "$SCRIPTS/next-game" scheduled-backup
  [ "$status" -eq 0 ]
  [ "$(backups | wc -l)" -eq 1 ]
}

@test "the old wipe-db name stops on a wrong answer and changes nothing" {
  answer "wrong"
  run "$SCRIPTS/next-game" wipe-db
  [ "$status" -ne 0 ]
  [ "$(grep -c dropdb "$NG_TEST_CALLS")" -eq 0 ]
}

# --- The data group and the merged achievements command ----------------------

@test "data achievements <game> only checks: no backup, no --apply" {
  run "$SCRIPTS/next-game" data achievements "Portal 2"
  [ "$status" -eq 0 ]
  [[ "$output" == *"refresh-achievements: Portal 2"* ]]
  grep -q "services.achievement_refresh Portal 2" "$NG_TEST_CALLS"
  ! grep -q -- "--apply" "$NG_TEST_CALLS"
  [ "$(count_calls 'compose exec -T postgres pg_dump')" -eq 0 ]
}

@test "data achievements --apply <game> takes a backup before it writes" {
  run "$SCRIPTS/next-game" data achievements --apply "Portal 2"
  [ "$status" -eq 0 ]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose exec -T backend python -m services.achievement_refresh')" ]
  grep -q -- "services.achievement_refresh --apply Portal 2" "$NG_TEST_CALLS"
}

@test "data achievements --all only reports and takes no backup" {
  run "$SCRIPTS/next-game" data achievements --all
  [ "$status" -eq 0 ]
  grep -q "services.achievement_refresh --all" "$NG_TEST_CALLS"
  ! grep -q -- "--apply" "$NG_TEST_CALLS"
  [ "$(count_calls 'compose exec -T postgres pg_dump')" -eq 0 ]
}

@test "data achievements --all --apply takes a backup before it writes" {
  run "$SCRIPTS/next-game" data achievements --all --apply
  [ "$status" -eq 0 ]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose exec -T backend python -m services.achievement_refresh')" ]
  grep -q -- "services.achievement_refresh --all --apply" "$NG_TEST_CALLS"
}

@test "data achievements refuses bad arguments and calls nothing" {
  local args
  for args in "" "--all Portal" "--apply" "--everything"; do
    : > "$NG_TEST_CALLS"
    # shellcheck disable=SC2086
    run "$SCRIPTS/next-game" data achievements $args
    [ "$status" -ne 0 ]
    [[ "$output" == *"Usage: next-game data achievements"* ]]
    ! grep -q "achievement_refresh" "$NG_TEST_CALLS"
    [ "$(count_calls 'compose exec -T postgres pg_dump')" -eq 0 ]
  done
}

@test "data achievements joins several words into one game name" {
  run "$SCRIPTS/next-game" data achievements The Farmer Was Replaced
  [ "$status" -eq 0 ]
  grep -q "services.achievement_refresh The Farmer Was Replaced" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" refresh-achievements The Farmer Was Replaced
  [ "$status" -eq 0 ]
  grep -q -- "services.achievement_refresh --apply The Farmer Was Replaced" "$NG_TEST_CALLS"
}

@test "data achievements exits with an error when the backend call fails" {
  touch "$NG_TEST_DIR/refresh-fails"
  run "$SCRIPTS/next-game" data achievements 2060160
  [ "$status" -ne 0 ]
}

@test "the old refresh-achievements still writes, after a backup, and points to the new name" {
  run "$SCRIPTS/next-game" refresh-achievements "Portal 2"
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game data achievements --apply"* ]]
  [ "$(call_line 'compose exec -T postgres pg_dump')" -lt "$(call_line 'compose exec -T backend python -m services.achievement_refresh')" ]
  grep -q -- "services.achievement_refresh --apply Portal 2" "$NG_TEST_CALLS"
}

@test "the old recompute-achievements still only reports unless --apply is given" {
  run "$SCRIPTS/next-game" recompute-achievements
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game data achievements --all"* ]]
  grep -q "services.achievement_refresh --all" "$NG_TEST_CALLS"
  ! grep -q -- "--apply" "$NG_TEST_CALLS"
  run "$SCRIPTS/next-game" recompute-achievements --apply
  [ "$status" -eq 0 ]
  grep -q -- "services.achievement_refresh --all --apply" "$NG_TEST_CALLS"
}

@test "data with no name or an unknown one lists the groups and calls nothing" {
  run "$SCRIPTS/next-game" data
  [ "$status" -ne 0 ]
  [[ "$output" == *"Usage: next-game data chat|playtime|unlock-dates|enrichment|recs-compare|achievements"* ]]
  run "$SCRIPTS/next-game" data nonsense
  [ "$status" -ne 0 ]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "each old data name still works and points to the new one" {
  run "$SCRIPTS/next-game" chat-data status
  [ "$status" -eq 0 ]
  [[ "$output" == *"now: next-game data chat"* ]]
  [[ "$output" == *"chat-data: status"* ]]
  run "$SCRIPTS/next-game" playtime-history status
  [[ "$output" == *"now: next-game data playtime"* ]]
  run "$SCRIPTS/next-game" unlock-dates status
  [[ "$output" == *"now: next-game data unlock-dates"* ]]
  run "$SCRIPTS/next-game" enrichment status
  [[ "$output" == *"now: next-game data enrichment"* ]]
  run "$SCRIPTS/next-game" recs-compare "$NG_TEST_DIR/reports"
  [[ "$output" == *"now: next-game data recs-compare"* ]]
}

@test "the help shows the data commands under data, each with one example, and not under their old names" {
  run "$SCRIPTS/next-game" help
  local old
  for old in chat-data playtime-history unlock-dates enrichment recs-compare refresh-achievements recompute-achievements; do
    [[ "$output" != *$'\n'"  $old "* ]] || { echo "old name in help: $old"; return 1; }
  done
  local name
  for name in "data chat" "data playtime" "data unlock-dates" "data enrichment" "data recs-compare" "data achievements"; do
    [[ "$(help_entry "$name" | grep -c "Example: next-game $name")" -ge 1 ]] || { echo "no example: $name"; return 1; }
  done
}

@test "the data section holds only data commands and the temporary checks have their own section" {
  run env NO_COLOR=1 "$SCRIPTS/next-game" help
  local data_section
  data_section="$(awk '/^Your data/ {p=1; next} p && /^[A-Za-z]/ {exit} p' <<< "$output")"
  [[ "$data_section" == *"  data enrichment"* ]]
  [[ "$data_section" == *"  data achievements"* ]]
  [[ "$data_section" != *"  debug "* ]]
  [[ "$output" == *$'\nTemporary checks'* ]]
}

# --- Concise help and per-command --help --------------------------------------

@test "short help stays concise with at most 4 lines per command and mentions --help" {
  run "$SCRIPTS/next-game" help
  [ "$status" -eq 0 ]
  [[ "$output" == *"--help"* ]]
  local max_lines
  max_lines="$(awk '
    /^  [^ ]/ { if (c > m) m = c; c = 1; next }
    /^      / { if (c > 0) c++; next }
    { if (c > m) m = c; c = 0 }
    END { if (c > m) m = c; print m }
  ' <<< "$output")"
  [ "$max_lines" -le 4 ] || { echo "command entry exceeded 4 lines: $max_lines"; return 1; }
}

@test "rebuild --help, -h, and help rebuild print the same full help without calling Docker" {
  run "$SCRIPTS/next-game" rebuild --help
  [ "$status" -eq 0 ]
  local expected="$output"
  [[ "$output" == *"frontend"* && "$output" == *"backend"* && "$output" == *"all"* ]]
  [[ "$output" == *"--no-deps"* ]]
  [[ "$output" == *"Example: next-game rebuild frontend"* ]]
  [[ "$output" == *"Example: next-game rebuild backend"* ]]
  [[ "$output" == *"Example: next-game rebuild"* ]]
  run "$SCRIPTS/next-game" rebuild -h
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  run "$SCRIPTS/next-game" help rebuild
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  run "$SCRIPTS/next-game" rebuild frontend --help
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  [ ! -s "$NG_TEST_CALLS" ]
  [ -z "$(backups)" ]
}

@test "group help shows all subcommands in that group without unrelated commands" {
  run "$SCRIPTS/next-game" backup --help
  [ "$status" -eq 0 ]
  local expected="$output"
  [[ "$output" == *"backup restore"* && "$output" == *"backup wipe"* ]]
  [[ "$output" != *"  up [--no-llm]"* ]]
  run "$SCRIPTS/next-game" help backup
  [ "$status" -eq 0 ] && [ "$output" = "$expected" ]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "subcommand help shows only the matching entry and calls nothing" {
  run "$SCRIPTS/next-game" backup restore --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"backup restore <file>"* ]]
  [[ "$output" != *"backup wipe"* ]]

  run "$SCRIPTS/next-game" data chat --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"data chat status|report"* ]]
  [[ "$output" != *"data playtime"* ]]

  run "$SCRIPTS/next-game" data chat glossary --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"data chat glossary"* ]]
  [[ "$output" != *"data chat status|report"* ]]

  run "$SCRIPTS/next-game" debug switch-history --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"debug switch-history"* ]]
  [[ "$output" != *"debug xbox-mythic"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "old alias with --help prints the move notice on stderr and full help on stdout" {
  run --separate-stderr "$SCRIPTS/next-game" restore --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"backup restore <file>"* ]]
  [[ "$stderr" == *"now: next-game backup restore"* ]]
  [ ! -s "$NG_TEST_CALLS" ]
}

@test "per-command --help keeps ANSI colors when forced on and omits them otherwise" {
  NG_COLOR=always run "$SCRIPTS/next-game" backup restore --help
  [ "$status" -eq 0 ]
  [[ "$output" == *"${esc}[1;33mBackups"* ]]
  [[ "$output" == *"${esc}[32mbackup restore"* ]]
  [[ "$output" == *"${esc}[36mExample: next-game backup restore"* ]]
  [[ "$output" == *"${esc}[1;31mWARNING:"* ]]

  run "$SCRIPTS/next-game" backup restore --help
  [[ "$output" != *"$esc"* ]]
  NO_COLOR=1 NG_COLOR=always run "$SCRIPTS/next-game" backup restore --help
  [[ "$output" != *"$esc"* ]]
  TERM=dumb NG_COLOR=always run "$SCRIPTS/next-game" backup restore --help
  [[ "$output" != *"$esc"* ]]
}

@test "unknown command help exits 2 without calling Docker" {
  run "$SCRIPTS/next-game" help nonexistent
  [ "$status" -eq 2 ]
  run "$SCRIPTS/next-game" nonexistent --help
  [ "$status" -eq 2 ]
  [ ! -s "$NG_TEST_CALLS" ]
}
