"""
Maintenance commands for stored platform tokens, run by `next-game` inside the
backend container:

    python -m services.token_cli status | encrypt | rotate | in-use

Output is plain ``name: value`` lines the script reads. It holds counts and key
fingerprints only; a key or a token is never printed (specs/token-encryption.md).
"""
from __future__ import annotations

import sys

from sqlalchemy.orm import Session

from services import token_crypto

USAGE = "usage: python -m services.token_cli status|encrypt|rotate|in-use"


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Run one command. Returns the exit code and the lines to print."""
    command = argv[0] if argv else ""
    try:
        if command == "status":
            counts = token_crypto.count_token_states(db)
            return 0, [
                "keys: " + " ".join(token_crypto.fingerprints()),
                *(f"{name}: {counts[name]}" for name in ("encrypted", "plain", "unreadable", "key")),
            ]
        if command == "encrypt":
            result = token_crypto.encrypt_plain_tokens(db)
            return 0, [f"{name}: {value}" for name, value in result.items()]
        if command == "rotate":
            result = token_crypto.rotate_tokens(db)
            return 0, [f"{name}: {value}" for name, value in result.items()]
        if command == "in-use":
            return 0, sorted(token_crypto.keys_in_use(db))
    except (token_crypto.TokenKeyMissing, token_crypto.TokenKeyInvalid, token_crypto.MigrationVerificationError) as exc:
        return 1, [f"error: {exc}"]
    return 2, [USAGE]


def main(argv: list[str]) -> int:
    from database import SessionLocal

    db = SessionLocal()
    try:
        code, lines = run(argv, db)
    finally:
        db.close()
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
