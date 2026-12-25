# Spec: Database protection

> **Status**: `done` — hook, backups, restore, wipe, external volume and guarded `down` shipped (#306, #307, #309); pruning (newest 5, changeable with `next-game backup keep`), daily backup and the off-machine copy shipped
> **Area**: `tooling` (Claude Code hook, `scripts/next-game`, `docker-compose.yml`)
> **Last updated**: 2026-12-23

---

## 1. Problem / motivation

The PostgreSQL data (the Steam library, ratings, chat history, enrichment)
lives in one Docker named volume, `next-game_postgres_data`. A single command
deletes it for good: `docker compose down -v`, `docker volume rm` or
`prune`, `DROP DATABASE`, `TRUNCATE`, `alembic downgrade base`, or wiping
Docker Desktop's WSL distro. Nothing in the repo runs any of these today,
but nothing stops a Claude agent, or the owner by a slip of the fingers,
from running one either, and there is no backup to go back to.

The owner wants a blocker so that does not happen.

---

## 2. Requirements

### Must-have
- [x] A Claude Code `PreToolUse` hook refuses Bash commands that would delete
      or wipe the database, and tells the agent why and what to do instead.
- [x] `next-game backup` writes a verified `pg_dump` to a folder outside the
      repo.
- [x] `next-game backup restore <file>` and `next-game backup wipe` are the only
      sanctioned destructive paths. Each takes a fresh backup first, and only
      goes on after the owner types the database name at the terminal.
- [x] `next-game update` and `next-game rebuild` take a backup before
      rebuilding, because new migrations run when the backend starts.
- [x] `next-game down` refuses extra arguments, so `next-game down -v` cannot
      be passed through to Compose.
- [x] The Postgres volume is `external` in `docker-compose.yml`, so
      `docker compose down -v` typed in any terminal leaves it alone.
- [x] The docs say plainly what each layer covers and what it does not.

### Nice-to-have
- [x] Prune old backups (keep the newest N).
- [x] A scheduled daily backup.
- [x] A copy of backups off the machine (a Windows folder; the owner chose it 2026-12-20).

### Out of scope
- Stopping a person who means to delete the data. Every guard here is a
  seatbelt against mistakes, not a sandbox against a determined user.
- Redis, Ollama and model volumes. They hold caches and downloads that
  rebuild themselves.

---

## 3. Architectural considerations

| Decision | Options | Chosen | Reason |
|---|---|---|---|
| Where to stop agents | Permission `deny` patterns; `PreToolUse` hook | Hook | Deny patterns match the start of a command only, so `cd x && docker volume rm y` or `bash -c "…"` slips past. A hook sees the whole command string and can explain itself. |
| How the hook blocks | Exit code 2; JSON `permissionDecision: "deny"` on exit 0 | Exit code 2 | Claude Code blocks the call on exit 2 in every permission mode, including bypass, and shows stderr to the agent. Any other non-zero exit is a *non-blocking* error, so a crash would let the command through: the script maps every internal error to 2, and the settings command adds `|| exit 2` so a missing `python3` also fails closed. |
| Hook language | bash + jq; Python 3 stdlib | Python 3 | No jq on this machine; Python reads the JSON and handles the regexes without extra installs. Tested from bats, like the other scripts. |
| How the hook matches | Tokenise with `shlex`; regex over the raw string | Regex over the whole string, lower-cased | A command nested in `bash -c "…"`, `ssh … '…'` or after `&&` is still found. A segment boundary is `;`, `&`, `|` or a newline, so a flag from a later command is not credited to an earlier one. |
| SQL rules | Match anywhere; match only next to a database client | Only when the command also names `psql`, `pgcli`, `python`, `sqlalchemy` or `exec` | Otherwise `grep -rn "DROP TABLE" backend/alembic` would be blocked. |
| Volume rules | Block only Postgres volumes; block every `volume rm`/`prune` | Every one | Volume names vary with the Compose project name. An agent has no need to delete volumes; the owner can. |
| Escape hatch for agents | Env var or flag; none | None | Anything an agent may set, an agent may set by mistake. The owner runs the command in their own terminal. |
| Human-side confirmation | `--yes` flag; type the DB name at `/dev/tty` | `/dev/tty` | A flag or piped `echo` can be automated by accident. `/dev/tty` needs a real terminal. Tests point `NG_TTY` at a file. |
| Backup format and place | Plain SQL in the repo; custom format outside the repo | `pg_dump -Fc` in `~/next-game-backups` (`NG_BACKUP_DIR`) | Custom format restores with `pg_restore --clean --single-transaction`. A folder inside the repo is lost to `git clean -fdx` or a fresh clone. Files are written with `umask 077`. |
| Backup verification | Trust exit code; `pg_restore --list` | Both, plus non-empty | A truncated dump is useless; listing its table of contents proves it is readable. |
| Compose-level guard | None; `external: true` volume | `external: true`, `name: next-game_postgres_data` | Compose never removes an external volume on `down -v` (checked with a throwaway project). The cost: a fresh machine must create it once; `next-game up` does that. |

| Pruning | Delete by age; keep the newest N | Newest N (default 5; saved with `next-game backup keep N`; `NG_BACKUP_KEEP` overrides) | Count is predictable however often backups run. Prune runs after every backup and by hand (`next-game backup prune --keep N`). |
| What pruning may delete | Any dump; only verified, non-safety dumps | Only older `nextgame-*.dump` files that read back with `pg_restore --list` | If any of the newest N does not read back, nothing is deleted. An older dump that does not read back is kept and reported. `-pre-restore` and `-pre-wipe` copies are never pruned. A prune failure never fails the backup. |
| Daily backup | systemd timer; cron; Docker Desktop task | Hourly cron job (`next-game backup schedule on`) running `backup run-scheduled` (older installs call it `scheduled-backup`; the old name still works) | WSL may be off at any fixed hour, so cron checks hourly and saves one only when none is under 23 hours old. It never starts Docker or Postgres. Needs cron running in WSL. |
| Off-machine copy | Cloud sync; external disk; a Windows folder | A folder on the Windows side (`next-game backup offsite on /mnt/c/...`) | No new dependency; survives a WSL reset. Each dump is copied after backup, checked with `cmp`, mode 600. Pruning never deletes from it. A cloud or disk copy can be added by pointing the folder at a synced or mounted path. |

### What each layer covers

| Threat | Hook | `next-game` | External volume | Backups |
|---|---|---|---|---|
| A Claude agent runs `docker compose down -v` | ✅ | — | ✅ | ✅ |
| A Claude agent runs `docker volume rm`/`prune`, SQL drop, `alembic downgrade` | ✅ | — | — | ✅ |
| The owner types `docker compose down -v` | — | — | ✅ | ✅ |
| The owner types `docker volume rm next-game_postgres_data` while the stack is stopped | — | — | — | ✅ |
| A migration or update goes wrong | — | ✅ (auto backup) | — | ✅ |
| An agent hides the command (base64, a script file it wrote) | — | — | partly | ✅ |
| The WSL distro is reset | — | — | — | ✅ with `offsite` set |
| The whole disk dies | — | — | — | only if the offsite folder is on another disk |

Backups are the only layer that covers everything, which is why every
destructive `next-game` command takes one first.

---

## 4. Implementation plan

One PR: the parts are small and only make sense together.

### Phase 1 — Guards and backups

**Changes**:
- `scripts/db-guard.py` — the hook.
- `.claude/settings.json` — register the hook. Agents are denied edits to
  this file, so the owner applies this one change (see the PR).
- `scripts/next-game` — `backup`, `backup restore`, `backup wipe`; backup before
  `update`; `down` rejects arguments; `up` creates the external volume.
- `docker-compose.yml` — `postgres_data` becomes external.
- `docs/commands.md` — commands and limits.

**Test plan** (written first, red before green):
- `scripts/tests/db-guard.bats`: each destructive form is blocked with exit 2
  and a reason; safe look-alikes (`docker compose down`, `grep "DROP TABLE"`,
  `docker volume ls`, `alembic upgrade head`) pass; malformed input fails
  closed.
- `scripts/tests/next-game.bats`: backup writes and verifies a dump; a failed
  dump leaves no file and fails; `backup wipe`/`backup restore` abort on a wrong answer
  or no terminal, and take a backup before touching anything; `update` stops
  when the backup fails; `down -v` is refused.
- Manual: real backup and `pg_restore --list` against the running stack.

### Phase 2 — A help screen that stays complete

`next-game help` lists every command in sections (the backup commands in two
of their own), shows an example for each, and carries a `WARNING:` line on each
command that deletes or overwrites data (`backup wipe`, `backup restore`, `backup prune`,
`backup keep`). The service names come first, and folders in the home directory
are written as `~/...` so nothing personal is printed. `status` also reports
whether the daily backup is on or off (it describes a state, so it fits there
rather than in the static help). Colors are off for non-terminals, `NO_COLOR`
and `TERM=dumb`; the help does not say so.

**Test plan** (written first): in `next-game.bats`, help lists every label of
the `case` in `main()` (so a new command without help fails); every command has
an `Example:`; the four destructive commands have a `WARNING:` and the safe ones
do not; no escape codes without a terminal, with `NO_COLOR`, or on a dumb
terminal; colors appear when forced with `NG_COLOR=always`; the service list
matches `docker-compose.yml`; the home folder never appears in help; `status`
shows the schedule as on, off, or unknown without `crontab`.

---

Backups hold the platform sign-in tokens as ciphertext only; the key is kept
outside the backup folder and the off-machine copy, and each dump has a
`.keyid` sidecar with the key's fingerprint (see `specs/token-encryption.md`).

## 5. Open questions

- [x] Prune old backups, or let them grow? Prune, keeping the newest 5 (lowered from 30; that many were not needed).
- [x] Copy backups to a Windows folder so they survive a WSL reset? Yes.
- [ ] Should the Windows folder itself sync to a cloud drive or sit on another disk? Left to the owner; no code needed.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-17 | Initial spec | Claude |
| 2026-12-17 | `next-game rebuild` (rebuild what is checked out, no pull) takes the same backup as `update` | Claude |
| 2026-12-20 | Built pruning, hourly-checked daily backup and the Windows-folder copy; tests in `next-game.bats` | Claude |
| 2026-12-20 | Reorganized `next-game help` into sections with examples, warnings and colors; a test keeps it complete | Claude |
| 2026-12-20 | Help lists services first and shows home folders as `~`; `status` shows the daily backup schedule | Claude |
| 2026-12-23 | Must-have boxes ticked after checking main: hook in `.claude/settings.json`, external volume in `docker-compose.yml`, commands and tests in `next-game.bats` | Claude |
