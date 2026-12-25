#!/usr/bin/env python3
"""Claude Code PreToolUse hook: refuse Bash commands that would delete or
wipe the NextGame database.

Claude Code sends the tool call as JSON on stdin. Exit 0 lets the call run;
exit 2 blocks it and shows stderr to the agent. Any other exit code is a
non-blocking error that lets the call run, so every failure inside this
script exits 2 (fail closed). See specs/database-protection.md.

This is a seatbelt against mistakes, not a sandbox: a command hidden in a
script file or an encoded string gets past it. Backups cover the rest.
"""

import json
import re
import sys

BLOCKED = 2

# One shell command: a run of text up to the next ; & | or newline, so a
# flag in a later command is not credited to an earlier one.
SEG = r"[^;&|\n]*"

# A short-flag cluster containing the letter, such as -v, -fv or -sfv.
def _short_flag(letter: str) -> str:
    return rf"\s-[a-z]*{letter}[a-z]*(?=[\s'\"=]|$)"


DOCKER_COMPOSE = r"\bdocker(?:-compose|\s+compose)\b"
VOLUME_FLAG = rf"(?:{_short_flag('v')}|\s--volumes\b)"
DB_CLIENT = r"\b(?:psql|pgcli|python3?|sqlalchemy|exec)\b"

RULES: list[tuple[str, str]] = [
    (
        rf"{DOCKER_COMPOSE}{SEG}\bdown\b{SEG}{VOLUME_FLAG}",
        "`docker compose down -v` deletes the stack's volumes, including the database",
    ),
    (
        rf"\bdocker\s+volume\s+(?:rm|remove|prune)\b",
        "it deletes Docker volumes, and the database lives in one",
    ),
    (
        rf"\bdocker\s+system\s+prune\b{SEG}\s--volumes\b",
        "`docker system prune --volumes` deletes every unused volume, including the database's when the stack is stopped",
    ),
    (
        rf"\bdocker\s+(?:container\s+|compose\s+)?rm\b{SEG}{VOLUME_FLAG}{SEG}postgres"
        rf"|\bdocker\s+(?:container\s+|compose\s+)?rm\b{SEG}postgres{SEG}{VOLUME_FLAG}",
        "it removes the Postgres container together with its volumes",
    ),
    (r"\bdropdb\b", "`dropdb` deletes the database"),
    (
        rf"\bpg_restore\b{SEG}(?:{_short_flag('c')}|\s--clean\b)",
        "`pg_restore --clean` drops the existing tables before restoring",
    ),
    (r"\balembic\s+downgrade\b", "`alembic downgrade` drops tables and columns, and their data"),
    (
        r"/var/lib/docker/volumes|/var/lib/postgresql|postgres_data/_data",
        "it touches the database's files on disk",
    ),
    (
        r"\bwsl(?:\.exe)?\b" + SEG + r"--unregister\b" + SEG + r"docker-desktop",
        "unregistering Docker Desktop's WSL distro deletes every Docker volume",
    ),
    (
        r"\bnext-game\s+(?:wipe-db|restore|backup\s+(?:wipe|restore))\b",
        "`next-game backup wipe` and `backup restore` (and their old names `wipe-db` and `restore`) replace the database and are for the owner to run in their own terminal",
    ),
    (
        r"(?:\.config/next-game|\$\{?ng_config_dir\}?|\$\{?key_file\}?|/run/secrets)/[^\s'\"]*token-key",
        "it reads or changes the token encryption key file, which is the secret that protects the stored platform sign-ins",
    ),
    (
        r"\b(?:printenv|echo|env)\b[^;&\n]*token_encryption_key\b",
        "it would print the token encryption key",
    ),
    (
        r"\bnext-game\s+key\s+(?:show|saved|new|rotate|prune)\b",
        "`next-game key show|saved|new|rotate|prune` show or change the token encryption key and are for the owner to run in their own terminal",
    ),
]

SQL_RULES: list[tuple[str, str]] = [
    (r"\bdrop\s+(?:database|schema|table)\b", "it drops a database, schema or table"),
    (r"\btruncate\b", "`TRUNCATE` empties tables"),
    (
        r"\bdelete\s+from\s+[\w.\"]+\s*(?:;|'|\"|\)|$)",
        "`DELETE FROM` without `WHERE` empties a table",
    ),
]


def reason_to_block(command: str) -> str | None:
    """Return why the command is refused, or None when it may run."""
    text = command.lower()
    for pattern, reason in RULES:
        if re.search(pattern, text):
            return reason
    if re.search(DB_CLIENT, text):
        for pattern, reason in SQL_RULES:
            if re.search(pattern, text):
                return reason
    return None


def block(message: str) -> None:
    print(f"db-guard: blocked. {message}", file=sys.stderr)
    sys.exit(BLOCKED)


def main() -> None:
    try:
        event = json.load(sys.stdin)
        if event.get("tool_name") != "Bash":
            return
        command = event.get("tool_input", {}).get("command") or ""
        reason = reason_to_block(command)
    except Exception as exc:  # noqa: BLE001 - fail closed on anything unexpected
        block(f"could not read the tool call ({exc}), so it was refused to be safe.")
        return
    if reason:
        block(
            f"This command could delete the NextGame database: {reason}. "
            "Do not try another way to run it. Ask the owner to run it in their own "
            "terminal if it is really needed; `next-game backup` takes a backup first, "
            "and `next-game backup wipe` is the guarded way to start over."
        )


if __name__ == "__main__":
    main()
