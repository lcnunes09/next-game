"""Commands for the chat-learning data, run by `next-game chat-data` inside the
backend container:

    python -m services.chat_data_cli status | report | on | off | delete --yes | export
    python -m services.chat_data_cli glossary [delete <word> | clear --yes]

Output is plain lines. `status` prints counts only. `export` prints one JSON
object per line and nothing else, so `next-game chat-data export` can save it
to a folder on the computer, outside the repository
(specs/chat-visible-grounding.md, L1).
"""
from __future__ import annotations

import json
import sys

from sqlalchemy.orm import Session

from models import User
from services import chat_learning

USAGE = "usage: python -m services.chat_data_cli status|report|on|off|delete --yes|export|candidates|glossary"


def run(argv: list[str], db: Session) -> tuple[int, list[str]]:
    """Run one command for every account on this machine. Returns the exit
    code and the lines to print."""
    command = argv[0] if argv else ""
    users = db.query(User).order_by(User.id).all()
    if command == "status":
        states = {chat_learning.is_on(u) for u in users} or {True}
        label = "on" if states == {True} else "off" if states == {False} else "mixed"
        turns = sum(chat_learning.status(db, u)["turns"] for u in users)
        feedback = sum(chat_learning.status(db, u)["feedback"] for u in users)
        glossary = sum(chat_learning.status(db, u)["glossary"] for u in users)
        return 0, [f"learning: {label}", f"turns: {turns}", f"feedback: {feedback}", f"glossary entries: {glossary}",
                   f"retention_months: {chat_learning.RETENTION_MONTHS}"]
    if command == "report":
        lines: list[str] = []
        for number, user in enumerate(users, start=1):
            report = chat_learning.quality_report(db, user)
            if len(users) > 1:
                lines.append(f"account {number} of {len(users)}")
            lines += [
                f"learning: {'on' if report['enabled'] else 'off'}",
                f"turns: {report['turns']}",
                "by source: " + (", ".join(f"{k} {v}" for k, v in report["by_source"].items()) or "none"),
                f"answers with a sentence removed (including fallbacks): {report['corrected_rate']:.1%}",
                f"answers that fell back to facts: {report['facts_only_rate']:.1%}",
                f"thumbs up {report['thumbs_up']}, thumbs down {report['thumbs_down']}, notes {report['notes']}",
                "slowest (ms): " + (", ".join(map(str, report["slowest_ms"])) or "none"),
                "fact selectors used: " + (", ".join(f"{k} {v}" for k, v in report["selectors"].items()) or "none"),
            ]
        return 0, lines or ["turns: 0"]
    if command in ("on", "off"):
        for user in users:
            chat_learning.set_enabled(db, user, command == "on")
        return 0, [f"learning: {command}"]
    if command == "delete":
        if "--yes" not in argv[1:]:
            return 2, ["This deletes every saved chat question, answer, note and the records of picks the chat suggested. Run again with --yes to confirm."]
        turns = feedback = glossary = deliveries = 0
        for user in users:
            removed = chat_learning.delete_all(db, user)
            turns += removed["turns"]
            feedback += removed["feedback"]
            glossary += removed["glossary"]
            deliveries += removed["deliveries"]
        return 0, [f"deleted turns: {turns}", f"deleted feedback: {feedback}", f"deleted glossary entries: {glossary}",
                     f"deleted chat pick records: {deliveries}"]
    if command == "glossary":
        return _glossary(argv[1:], db, users)
    if command == "export":
        rows = [row for user in users for row in chat_learning.export_rows(db, user)]
        return 0, [json.dumps(row, ensure_ascii=False) for row in rows]
    if command == "candidates":
        rows = [row for user in users for row in chat_learning.golden_candidates(db, user)]
        return 0, [json.dumps(row, ensure_ascii=False) for row in rows]
    return 2, [USAGE]


def _glossary(args: list[str], db: Session, users: list[User]) -> tuple[int, list[str]]:
    """`glossary` lists the saved words, `glossary delete <word>` removes one,
    `glossary clear --yes` removes them all."""
    from services import chat_glossary

    if not args:
        lines = [f"{e['phrase']} -> {e['kind']}: {e['target_label']}" + ("  (no longer matches)" if e["state"] != "ok" else "")
                 for user in users for e in chat_glossary.list_entries(db, user)]
        return 0, lines or ["No saved words."]
    if args[0] == "delete":
        word = " ".join(args[1:]).strip()
        if not word:
            return 2, ["usage: glossary delete <word>"]
        removed = [chat_glossary.normalise_phrase(word) for user in users if chat_glossary.delete_entry(db, user, word)]
        return (0, [f"Removed: {removed[0]}"]) if removed else (1, [f"No saved word '{word}'. List them with: glossary"])
    if args[0] == "clear":
        if "--yes" not in args[1:]:
            return 2, ["This removes every saved word. Run again with --yes to confirm."]
        return 0, [f"Removed {sum(chat_glossary.clear(db, user) for user in users)} saved word(s)."]
    return 2, ["usage: glossary | glossary delete <word> | glossary clear --yes"]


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
