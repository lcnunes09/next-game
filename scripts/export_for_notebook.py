#!/usr/bin/env python3
"""
Standalone CLI to export the NextGame profile, library, taste patterns,
recommendation history, and chat conversations as clean Markdown for NotebookLM
(see specs/notebook-export.md).

Usage:
    npm run export:notebook
    PYTHONPATH=backend .venv/bin/python scripts/export_for_notebook.py
    PYTHONPATH=backend .venv/bin/python scripts/export_for_notebook.py --output-dir exports --max-bytes 512000
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"


def _load_dotenv_file(env_path: Path) -> None:
    """Load simple KEY=VALUE lines from .env without overriding existing env vars."""
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


def _render_progress(pct: int, step: str) -> None:
    width = 24
    filled = int(round(width * max(0, min(100, pct)) / 100))
    bar = "#" * filled + "-" * (width - filled)
    sys.stderr.write(f"\r[{bar}] {pct:3d}% — {step:<55}")
    if pct >= 100:
        sys.stderr.write("\n")
    sys.stderr.flush()


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export NextGame data as clean, secret-free Markdown for NotebookLM."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=REPO_ROOT / "exports",
        help="Directory where next-game-notebook-export*.md will be written (default: ./exports).",
    )
    parser.add_argument(
        "--max-bytes",
        type=int,
        default=500 * 1024,
        help="Split into part1.md, part2.md, ... when output exceeds this size in bytes (default: 512000).",
    )
    parser.add_argument(
        "--user-id",
        type=int,
        default=None,
        help="Export a specific user ID (defaults to the first account in the database).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    # Ensure backend imports and .env resolution work regardless of cwd.
    if str(BACKEND_DIR) not in sys.path:
        sys.path.insert(0, str(BACKEND_DIR))
    _load_dotenv_file(REPO_ROOT / ".env")

    try:
        from database import SessionLocal
        from models import User
        from services.notebook_export import BASE_FILENAME, build_notebook_export
    except Exception as exc:
        print(f"Error: could not initialize backend modules ({exc.__class__.__name__}).", file=sys.stderr)
        print("Run inside the project Python environment or backend container.", file=sys.stderr)
        return 1

    db = SessionLocal()
    try:
        if args.user_id is not None:
            user = db.query(User).filter(User.id == args.user_id).first()
        else:
            user = db.query(User).order_by(User.id.asc()).first()

        if user is None:
            print("Error: no user account found in the database.", file=sys.stderr)
            return 1

        result = build_notebook_export(
            user=user,
            db=db,
            progress_cb=_render_progress,
            max_part_bytes=max(4096, int(args.max_bytes)),
            repo_root=REPO_ROOT,
        )
    except Exception as exc:
        print(f"\nError: export failed ({exc.__class__.__name__}).", file=sys.stderr)
        print("Make sure PostgreSQL is running and DATABASE_URL is reachable.", file=sys.stderr)
        return 1
    finally:
        db.close()

    output_dir: Path = args.output_dir
    output_dir.mkdir(parents=True, exist_ok=True)

    # Clear stale export files so single<->multi-part transitions stay clean.
    for old_file in output_dir.glob(f"{BASE_FILENAME}*.md"):
        try:
            old_file.unlink()
        except OSError:
            pass

    for exp_file in result.files:
        out_path = output_dir / exp_file.filename
        out_path.write_text(exp_file.content, encoding="utf-8")

    print("NotebookLM export complete:")
    for exp_file in result.files:
        size_kb = exp_file.size_bytes / 1024.0
        print(f"  - {output_dir / exp_file.filename} ({size_kb:.1f} KB)")
    s = result.stats
    print(
        f"Stats: {s.game_count} games, {s.wishlist_count} wishlisted, "
        f"{s.review_count} reviews, {s.note_count} notes, "
        f"{s.recommendation_count} saved recs, {s.feedback_count} feedback entries, "
        f"{s.chat_session_count} chat threads ({s.chat_message_count} messages)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
