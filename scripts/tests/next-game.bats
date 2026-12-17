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
}

health_sequence() { printf '%s\n' "$@" > "$NG_TEST_DIR/health"; }
calls() { cat "$NG_TEST_CALLS"; }
count_calls() { grep -cx "$1" "$NG_TEST_CALLS" || true; }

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
