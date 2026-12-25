# Spec: next-game command groups

> **Status**: `in-progress`: debug group, backup group, data group, the merged achievements command and the Settings chat learning switch built
> **Area**: `tooling` (`scripts/next-game`, `docs/commands.md`, Settings page)
> **Last updated**: 2026-12-25

---

## 1. Problem / motivation

`next-game` grew to about 30 top-level commands in one flat list. Backups,
data upkeep, feature switches and throwaway diagnostics all sit side by side,
the same idea is spelled three ways (`schedule on`, `offsite set`, `chat-data on`)
and one-off checks that answered their question long ago stay in the help, the
docs and the tests. The command quality is good (help with examples, typed
confirmations, backups before destructive steps); the shape is the problem.

---

## 2. Requirements

### Must-have
- [x] Temporary diagnostics live under `next-game debug <name>`, labelled
      temporary in the help and the docs. A new diagnostic says when it goes.
- [x] A command that moved keeps working under its old name for one release,
      prints one short note on stderr naming the new command, and is left out
      of the help.
- [x] `next-game backup ...` holds backup, prune, keep (was retention),
      schedule, offsite, restore and wipe (was wipe-db). *(PR 2: backup group)*
- [x] `next-game data ...` holds the data upkeep commands (chat, playtime,
      unlock-dates, recs-compare, achievements). *(PR 3: data group)*
- [x] Every on/off switch is spelled `on|off|status` (`offsite set` becomes
      `offsite on`). *(PR 2: backup group)*
- [x] `refresh-achievements` and `recompute-achievements` become one
      `data achievements` command: a dry run first, `--apply` to write, with a
      backup before anything is written. *(PR 3, together with the data group)*
- [x] Settings page: the chat learning switch (`GET`/`PUT /api/llm/chat/learning`, counts only, no delete endpoint).
      *(PR 4: Settings switches)*

PR 1 (this change) is the `debug` group and the old-name mechanism.

### Out of scope
- Moving anything that controls Docker, secrets, backups, restore or wipe into
  the backend. These stay on the host, and the backend gets no admin endpoint
  for destructive actions.
- Rewriting the host script in another language.

---

## 3. Architectural considerations

| Decision | Chosen | Reason |
|---|---|---|
| Where old names are handled | One table (`old_name_target`) read before the dispatcher | The dispatcher and the "help lists every command" test only see new names; removing an alias is deleting one line |
| Where the old-name note goes | stderr | Output a script reads stays the same |
| How long aliases last | One release: no release has been tagged yet, so the old names are removed in the release after v0.1.0 | Long enough to notice, short enough not to become the new sprawl |
| Removing a probe | Delete its command, backend module, tests and docs in one change once its question is answered | Dead diagnostics cost review and test time |

### Removing the old names
Every old name is one line in `old_name_target` in `scripts/next-game`. The
Release keeper deletes those lines (and the matching old-name tests) in the
change that prepares the release after v0.1.0; the release notes for v0.1.0
say the old names are on their way out.

### Temporary checks and when they go
- `debug switch-history`: the first run was inconclusive. Run it again after a
  Switch game has been played, then remove it once the answer is recorded in
  `docs/platforms.md`.
- `debug xbox-mythic`: the Mythic Achievements work may extend it. Remove it
  when that work has merged and its answer is recorded.
