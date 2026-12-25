#!/usr/bin/env bats
# Tests for scripts/db-guard.py, the Claude Code PreToolUse hook that refuses
# Bash commands which would delete or wipe the database.

GUARD="$BATS_TEST_DIRNAME/../db-guard.py"

# Feeds the hook the JSON Claude Code sends for a Bash tool call.
guard() {
  python3 -c 'import json, sys; print(json.dumps({"tool_name": "Bash", "tool_input": {"command": sys.argv[1]}}))' "$1" \
    | python3 "$GUARD"
}

blocked() {
  run guard "$1"
  if [ "$status" -ne 2 ]; then
    echo "expected exit 2 for: $1 (got $status)"
    return 1
  fi
  [[ "$output" == *"db-guard: blocked"* ]]
}

allowed() {
  run guard "$1"
  if [ "$status" -ne 0 ]; then
    echo "expected exit 0 for: $1 (got $status: $output)"
    return 1
  fi
}

@test "compose down with volumes is blocked in every spelling" {
  blocked "docker compose down -v"
  blocked "docker compose down --volumes"
  blocked "docker-compose down -v"
  blocked "docker compose -p next-game down --remove-orphans -v"
  blocked "docker compose down -tv"
  blocked "docker compose down --volumes=true"
  blocked "cd ~/dev/next-game && docker compose down -v"
  blocked "bash -c 'docker compose down -v'"
  blocked "sudo docker compose down -v"
}

@test "a plain compose down and other compose commands pass" {
  allowed "docker compose down"
  allowed "docker compose down --remove-orphans"
  allowed "docker compose up -d -V"
  allowed "docker compose logs -f backend"
  allowed "docker compose down; docker compose up -d -v"
}

@test "deleting or pruning docker volumes is blocked" {
  blocked "docker volume rm next-game_postgres_data"
  blocked "docker volume remove next-game_postgres_data"
  blocked "docker volume prune -f"
  blocked "docker volume prune --all"
  blocked "docker system prune --volumes"
  blocked "docker system prune -a --volumes -f"
}

@test "reading volumes and pruning without volumes pass" {
  allowed "docker volume ls"
  allowed "docker volume inspect next-game_postgres_data"
  allowed "docker system prune -f"
  allowed "docker builder prune -f"
  allowed "docker image prune -a"
}

@test "removing the postgres container together with its volumes is blocked" {
  blocked "docker rm -fv next-game-postgres-1"
  blocked "docker container rm --volumes next-game-postgres-1"
  blocked "docker compose rm -sfv postgres"
  allowed "docker rm -f some-test-container"
}

@test "destructive SQL sent to a database client is blocked" {
  blocked "psql -U nextgame -c 'DROP DATABASE nextgame'"
  blocked "psql -c \"drop table users\""
  blocked "psql -c 'DROP SCHEMA public CASCADE'"
  blocked "psql -c 'TRUNCATE user_games'"
  blocked "psql -c 'DELETE FROM games;'"
  blocked "echo 'DROP DATABASE nextgame;' | psql"
  blocked "python3 -c \"from sqlalchemy import text; conn.execute(text('TRUNCATE games'))\""
}

@test "SQL keywords outside a database client and scoped deletes pass" {
  allowed "grep -rn 'DROP TABLE' backend/alembic"
  allowed "git log -S TRUNCATE"
  allowed "psql -c 'SELECT count(*) FROM games'"
  allowed "psql -c \"DELETE FROM games WHERE id = 1\""
}

@test "postgres command-line wipes are blocked" {
  blocked "dropdb -U nextgame nextgame"
  blocked "pg_restore --clean -d nextgame backup.dump"
  blocked "pg_restore -c -d nextgame backup.dump"
  allowed "pg_dump -Fc nextgame"
  allowed "pg_restore --list backup.dump"
}

@test "alembic downgrades are blocked and upgrades pass" {
  blocked "alembic downgrade base"
  blocked "cd backend && alembic downgrade -1"
  blocked "python -m alembic downgrade 0001"
  allowed "alembic upgrade head"
  allowed "alembic history"
}

@test "deleting the volume's files or Docker's WSL distro is blocked" {
  blocked "sudo rm -rf /var/lib/docker/volumes/next-game_postgres_data"
  blocked "rm -rf /var/lib/postgresql/data"
  blocked "wsl.exe --unregister docker-desktop"
  blocked "wsl --unregister docker-desktop-data"
  allowed "rm -rf frontend/.next"
}

@test "the sanctioned destructive next-game commands are left to the owner" {
  blocked "next-game wipe-db"
  blocked "scripts/next-game restore ~/next-game-backups/x.dump"
  blocked "next-game backup wipe"
  blocked "scripts/next-game backup restore ~/next-game-backups/x.dump"
  allowed "next-game backup"
  allowed "next-game backup now"
  allowed "next-game backup prune --keep 3"
  allowed "next-game down"
}

@test "the block message names the rule and what to do instead" {
  run guard "docker volume rm next-game_postgres_data"
  [ "$status" -eq 2 ]
  [[ "$output" == *"deletes Docker volumes"* ]]
  [[ "$output" == *"Ask the owner"* ]]
}

@test "other tools and empty commands pass" {
  run bash -c "echo '{\"tool_name\":\"Read\",\"tool_input\":{\"file_path\":\"x\"}}' | python3 '$GUARD'"
  [ "$status" -eq 0 ]
  allowed ""
}

@test "unreadable input fails closed" {
  run bash -c "echo 'not json' | python3 '$GUARD'"
  [ "$status" -eq 2 ]
  [[ "$output" == *"db-guard"* ]]
}

@test "reading or printing the token encryption key is blocked" {
  blocked "cat ~/.config/next-game/token-key"
  blocked "head -n 1 \$HOME/.config/next-game/token-key"
  blocked "cp \$NG_CONFIG_DIR/token-key /tmp/k"
  blocked "docker compose exec backend cat /run/secrets/token-key"
  blocked "printenv TOKEN_ENCRYPTION_KEY"
  blocked "echo \$TOKEN_ENCRYPTION_KEY"
  blocked "docker compose exec backend env | grep TOKEN_ENCRYPTION_KEY"
}

@test "the key commands that show or change the key are for the owner" {
  blocked "next-game key show"
  blocked "next-game key saved"
  blocked "next-game key show --force"
  blocked "next-game key rotate"
  blocked "next-game key new --force"
  blocked "next-game key prune"
  blocked "cd ~/dev/next-game && next-game key show"
}

@test "talking about the key and the safe key commands pass" {
  allowed "grep -rn token-key docs"
  allowed "grep -rn TOKEN_ENCRYPTION_KEY backend"
  allowed "next-game key status"
  allowed "next-game encrypt-tokens"
  allowed "next-game help"
}
