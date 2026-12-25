# Spec: Encrypt stored platform tokens

> **Status**: `done` (Phases 1 to 3 built and merged: #336, with the one-time key display in #337; documentation wording in the same changes)
> **Area**: `full-stack` (backend model layer, `scripts/next-game`, `docker-compose.yml`, docs)
> **Last updated**: 2026-12-23

---

## 1. Problem / motivation

Linking an Xbox, PlayStation or Nintendo Switch account stores a sign-in
credential in the database so a background sync can run without asking the
user to sign in again. Today it is written as plain text. The README says so
openly, and tells the user to protect the machine and the backups, because
anyone who can read the database (a dump, a copied volume, an off-machine
backup folder) can use those credentials as the account owner.

The credentials should be encrypted at rest, with the key kept outside the
database and outside the backups, so that a stolen dump alone is not enough.

### Inventory of sensitive fields (checked against `backend/models.py`)

| Where | What it holds | Sensitive? | Decision |
|---|---|---|---|
| `platform_accounts.oauth_token` (Xbox) | JSON token set with an OAuth refresh token | Yes, grants account access | Encrypt |
| `platform_accounts.oauth_token` (PlayStation) | The `npsso` sign-in cookie value | Yes | Encrypt |
| `platform_accounts.oauth_token` (Nintendo Switch) | A session token | Yes | Encrypt |
| `platform_accounts` (Steam row) | `oauth_token` is empty: Steam uses one server-side API key plus a public SteamID | No secret stored | Nothing to do |
| `platform_accounts.platform_user_id`, names, avatar and profile URLs | Public-ish identifiers | Low | Leave in clear (they are used in lookups and unique constraints) |
| `chat_sessions.messages` | The user's own chat history | Personal, not a credential | Out of scope here, see open question 3 |
| Everything else in the models | Library, ratings, recommendations, cached game metadata | Personal, not credentials | Out of scope |
| `.env` values (`STEAM_API_KEY`, IGDB, `AUTH_SECRET`, ...) | Server secrets, not in the database | Yes, but a different store | Covered by `specs/secrets-1password.md` |

`oauth_token` is the only credential in the database. The design is general
enough to cover a future secret column by changing its column type.

---

## 2. Requirements

### Must-have
- [x] `platform_accounts.oauth_token` is stored as authenticated ciphertext.
      A dump or a raw `SELECT` shows no usable token.
- [x] The key never lives in the database, in `pg_dump` output, in the off-machine
      backup folder, in git, or in logs.
- [x] The key is created automatically on first run, mode `600`, by the tooling
      (not by app containers racing each other).
- [x] Fail closed: with no usable key the app never writes a plain-text token and
      never silently creates a different key over data already encrypted.
- [x] Existing plain-text rows are migrated by an idempotent, verified step that
      takes a backup first.
- [x] A lost or wrong key never loses the library: the affected accounts show a
      "reconnect" state and the rest of the app keeps working.
- [x] `next-game backup`, `restore`, `update` and `rebuild` stay safe: a restore
      warns when the dump was written under a different key.
- [x] Key rotation without downtime or re-linking accounts.
- [x] Tokens never appear in API responses, logs, error messages or Celery task
      arguments. A test proves it.
- [x] README and docs wording is corrected in the implementing change.

### Nice-to-have
- [x] `next-game key status` shows a short key fingerprint and how many rows are
      encrypted, plain, or unreadable, without printing any secret.
- [x] The key can come from the 1Password flow in `specs/secrets-1password.md`
      as an environment variable instead of a file.

### Out of scope
- Encrypting the whole database or the Docker volume (that is disk-level
  encryption, the owner's choice for the machine; the README keeps recommending it).
- Protecting a running process: a person with code execution inside the backend
  container can read the key. This is protection for data at rest and in backups.
- Chat history and other personal, non-credential data (open question 3).
- Encrypting the dump files themselves. Backups contain only ciphertext for the
  credentials, so no extra layer is needed for tokens.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Method | Fernet (`cryptography`): AES-128-CBC + HMAC-SHA256, versioned token, timestamp | AES-256-GCM (`AESGCM`) with our own nonce handling | A | A high-level, widely reviewed recipe that is hard to misuse: no nonce or padding choices to get wrong, tampering is detected, and `MultiFernet` gives rotation for free. These tokens are tiny and rare, so speed and the larger key of AES-256 do not matter. |
| Where encryption runs | In each service that touches `oauth_token` | One SQLAlchemy `TypeDecorator` (`EncryptedText`) on the column | B | One place to get right. Callers keep reading and writing `account.oauth_token` as a string, so none of `sync_tasks.py`, `api/platforms.py`, `xbox.py`, `psn.py` or `nintendo.py` change. No duplicated crypto calls (single responsibility, open for a future secret column). |
| Ciphertext format | Bare Fernet token | `ng1:` marker + Fernet token | `ng1:` + token | The marker tells ciphertext from legacy plain text during migration and leaves room for a future algorithm (`ng2:`). Fernet tokens are URL-safe base64, so the value fits the existing `Text` column unchanged. |
| Key source | A key file next to other local config | An environment variable from `.env` or 1Password | Both, env var wins (owner decision) | A file works with zero setup today; the env var supports `specs/secrets-1password.md`. |
| Key file location | Repo folder | The existing per-user config folder (`~/.config/next-game`, `NG_CONFIG_DIR`) | Config folder | Outside the repo (survives `git clean` and fresh clones, never committed) and outside the backup folder and the off-machine copy folder. |
| Who creates the key | App on first start | `scripts/next-game` (`up`, `update`, `rebuild`) | Script | Several containers (backend, celery workers) start at once and would race. The container mounts the key read-only, so it cannot create it. The script creates it atomically (`umask 077`, create-if-absent) before Compose starts. |
| Key format | Single key | One key per line, newest first | One per line | `MultiFernet` encrypts with the first key and decrypts with any, which is what rotation needs. |
| Migration trigger | Alembic revision | Explicit, idempotent command | Command | Alembic runs on every backend start in every container and must not depend on a key. The command takes a backup first and verifies each row (open question 4). |
| Reading legacy rows | Fail until migrated | Treat values without `ng1:` as plain text | Transparent | The app keeps working during and after an interrupted migration. New writes are always encrypted. |
| Wrong or missing key at read time | Raise and break the sync | Return "unreadable" and mark the account | Mark the account | The type returns a sentinel; the sync tasks and `/api/platforms` treat it as "reconnect needed", the same state an expired token already produces. Nothing is deleted. |

### Design details

**Module.** `backend/services/token_crypto.py` holds `load_keys()`,
`encrypt(plain) -> str`, `decrypt(value) -> str | Unreadable`, `is_encrypted(value)`
and the `EncryptedText` type used by `models.py`. Keys are loaded once per
process and never logged; the module's `repr` of the key set is the short
fingerprint only (first 8 hex characters of SHA-256 of the key).

**Startup check.** On backend start, after Alembic, a read-only check counts
rows as `encrypted-readable`, `encrypted-unreadable`, `plain`. Results go to the
log and `/health` (counts only). `plain > 0` means "run `next-game encrypt-tokens`".
`unreadable > 0` means the key does not match. Neither stops the app.
No key at all while `encrypted > 0` is reported as "key missing", and writes of
new tokens are refused with a clear error instead of being stored as plain text.

**Key file mounting.** `docker-compose.yml` bind-mounts the key file read-only
into the backend and Celery services and sets `TOKEN_ENCRYPTION_KEY_FILE`.
`TOKEN_ENCRYPTION_KEY` (env var) takes precedence when set. Neither value is
ever printed by `next-game` except by the explicit `key show` command below.

**What happens when the key is lost**
1. A new key is created on the next `next-game up` only if no key exists *and* the
   script is told it is a first run, otherwise it stops and explains (so a
   mistakenly deleted file is noticed instead of replaced). `next-game key new --force`
   is the explicit way to start over.
2. With a fresh key, old ciphertext is unreadable. Xbox, PlayStation and Switch
   accounts show "reconnect needed". The user links them again (a few minutes each).
   Steam is unaffected, and the library, ratings, recommendations and chat history
   are untouched.
3. Nothing is deleted automatically. Old unreadable values stay until the user
   relinks (the new token overwrites them). If the old key turns up later, putting
   it back as the *second* line of the key file makes them readable again.
4. The README and `docs/troubleshooting.md` say this plainly: the key file is the one
   thing to copy somewhere safe (a password manager is the natural place).

**Backups, restore and the off-machine copy**
- `pg_dump` output holds ciphertext only. The dump is therefore safe to keep in the
  backup folder and the off-machine folder without the key, and useless for the
  tokens without it.
- The key is *never* copied into either folder. Storing the key beside the dumps
  would undo the protection.
- Each backup gets a small sidecar `<dump>.keyid` holding only the key fingerprint
  that was active, so the tooling can tell which key a dump needs.
- `next-game backup restore <file>` compares the sidecar with the current key, and after
  the restore runs the same startup check. On a mismatch it prints a warning with
  the fingerprint to look for ("these tokens need key `a1b2c3d4`"), never a failure:
  the restore itself is valid and the library is intact.
- `next-game key show` prints the key to the owner's terminal only (`/dev/tty`,
  like the existing destructive-command confirmations), so it can be saved in a
  password manager. It is refused when the output is not a terminal. It first shows
  a warning and asks for the word `show`, and the output says the key must never be
  pasted into a chat, email, issue or the repository. It also refuses when the key
  file is readable by anyone but the owner.
- **One-time show** (follow-up, 2026-12-21): `next-game key saved` asks for the word
  `saved` and writes `<key file>.saved` (mode 600) holding only the newest key's
  fingerprint and the date. While that fingerprint matches the newest key,
  `key show` refuses and says the key was marked as saved. `key new --force`,
  `key rotate` and a hand-replaced key change the newest key, so the state is
  unsaved again and the new key can be saved once; the marker is also removed
  by `new` and `rotate`. `key show --force` is the deliberate way back (every copy
  lost) and needs its own confirmation. `key status` shows the saved state and warns
  about loose file permissions, and never prints the key. A key set in `.env` has
  no marker; the owner manages that copy.
- **Honest limit:** this is friction against casual disclosure (screen shares, shell
  history, chats), not access control. Anyone who can read the key file or `.env`
  as the same user can read the key, and can delete the marker. Protecting the
  machine itself is out of scope. `scripts/db-guard.py` also blocks agents from
  running `key saved`, so an agent cannot mark a key as saved for the owner.
- Restoring a *pre-encryption* dump on a machine that has since been migrated is fine:
  legacy plain-text values are read transparently, and `encrypt-tokens` re-encrypts them.

**Key rotation** (`next-game key rotate`)
1. Back up (`pre-rotate`).
2. Generate a new key and put it on the first line, keeping the old keys below it.
3. Re-encrypt every token with the new key, each row read back and compared before
   commit.
4. Report the result. The old key stays in the file while any backup you might
   restore still needs it; `next-game key prune` removes keys no existing row
   needs and warns that older backups will need the removed key.
Rotation does not require anyone to re-link an account.

**Logging and exposure.** The token column is excluded from every Pydantic response
schema (today `PlatformAccount` is exposed through schemas that omit it; a test
pins that). Exception messages from the crypto module never include the value. The
type's `process_bind_param` and `process_result_value` are the only places that see
plain text, so the plain value lives in memory only for the sync that needs it.

### Security notes
- Authenticated encryption detects tampering: a modified value reads as unreadable
  rather than as garbage.
- Fernet tokens carry a timestamp, which we ignore on decrypt (no TTL), because the
  value is long-lived by design.
- The key is as sensitive as the tokens. File mode `600`, directory mode `700`,
  the config folder is outside the repository, so it cannot be committed, and the
  existing `scripts/db-guard.py` hook gains the key file as a path agents may not read
  or print.
- A new dependency is flagged for sign-off: see open question 2.

---

## 4. Implementation plan

Each phase is shippable on its own and test-first.

### Phase 1: Crypto module and encrypted column

**Goal**: new writes are encrypted; legacy plain text still reads.

**Changes**:
- `backend/requirements.txt`: declare `cryptography` explicitly (already installed
  transitively through `python-jose[cryptography]`; needs owner sign-off to list it).
- `backend/services/token_crypto.py`: as above.
- `backend/models.py`: `oauth_token = Column(EncryptedText, nullable=True)`.
- `backend/config.py`: `TOKEN_ENCRYPTION_KEY`, `TOKEN_ENCRYPTION_KEY_FILE`.
- `.env.example`: document both, empty by default.
- `backend/main.py` and `/health`: startup check and counts.
- `backend/api/platforms.py`, `backend/tasks/sync_tasks.py`: handle `Unreadable`
  as "reconnect needed" (small change where the token is first used).

**Test plan** (written first):
- Unit: round trip; every platform's token shape (Xbox JSON, PSN npsso, Switch session
  token); `ng1:` marker present; same plaintext gives different ciphertext each time;
  tampered value is `Unreadable`; wrong key is `Unreadable`; missing key refuses to
  write; legacy plain value reads as-is; `None` stays `None`; Hypothesis property
  test for round trip over arbitrary text including unicode and empty string.
- Unit: multi-key file decrypts values written under an older key.
- Integration: link an account through the API with the test client, then read the raw
  column with a plain SQL query and assert it is not the token and starts with `ng1:`;
  assert the API response and captured logs contain no token substring.
- Integration: an account whose value was written under another key shows
  "reconnect needed" in `/api/platforms` and does not break the other accounts.

### Phase 2: Key file, tooling and migration

**Goal**: the key is created safely and existing rows are encrypted.

**Changes**:
- `scripts/next-game`: key creation in `up`/`update`/`rebuild` (atomic, `umask 077`);
  `key status|show|rotate|prune|new`; `encrypt-tokens`; sidecar `.keyid` written by
  `backup_db`; restore warning; help text with `Example:` and `WARNING:` lines as
  the existing help test requires.
- `docker-compose.yml`: read-only key mount and `TOKEN_ENCRYPTION_KEY_FILE`; included
  in the "every service" list the existing test compares.
- `backend/services/token_crypto.py` migration function (called by the command through
  `docker compose exec`): per-row transaction, read back and compare, counts reported,
  second run does nothing.
- `scripts/db-guard.py`: key file protected from agents.

**Test plan**:
- bats (the existing script test setup): key created once with mode 600 and never
  overwritten; refuses to create a new key over existing ciphertext without `--force`;
  `key show` refuses when not a terminal; backup writes the sidecar; restore warns on a
  mismatching fingerprint; help lists every new command.
- Integration: migration on a seeded database with plain rows: all become `ng1:`,
  a second run changes nothing, an interrupted run (simulated failure on the second
  row) leaves every row either plain or readable ciphertext, never lost.
- Integration: key rotation re-encrypts and old backups' values stay readable while the
  old key is kept.

### Phase 3: Docs and wording

**Goal**: the written promises match the behaviour.

**Changes** (same pull request as the code that makes them true, or after it):
- `README.md` privacy section (the "**unencrypted**" bullet): say platform sign-in
  tokens are encrypted with a key kept outside the database and backups, that Steam
  needs no stored token, and that the key file is the one thing to back up separately.
  The warning about library data and shared or cloud-synced folders stays for the rest
  of the data, but its mention of "the platform tokens above" changes to say tokens are
  encrypted and the library itself is not.
- `docs/commands.md`: new `key` and `encrypt-tokens` commands; backup and restore
  sections explain the key and the sidecar.
- `docs/platforms.md`: how tokens are stored, and what "reconnect needed" means.
- `docs/troubleshooting.md`: "I lost my key" and "restore says it needs a different key".
- `specs/security-hardening.md` and `specs/database-protection.md`: cross-reference.
- `.env.example`: key variables.

**Test plan**: the existing docs checks (links, no personal paths); a grep test that the
word "unencrypted" no longer describes tokens.

---

## 5. Open questions

- [x] **1. Where does the key live?** Decided 2026-12-20: both. The script creates a key file in the per-user config folder, and `TOKEN_ENCRYPTION_KEY` (env var, for example from 1Password) takes precedence when set.
- [x] **2. Dependency sign-off.** Decided 2026-12-20: recommended option. `cryptography` is already installed in the image
      through `python-jose[cryptography]`. Declaring it directly in `requirements.txt`
      adds no new package, but it is a dependency line the owner must approve.
- [x] **3. Chat history.** Decided 2026-12-20: recommended option. Chats can contain personal detail but are not credentials.
      Recommended: leave them in clear for now (they are searched and shown on every
      load, and the cost of a key mix-up is losing a whole history, not a reconnect).
      Revisit if the app ever leaves a single local machine.
- [x] **4. Migration trigger.** Decided 2026-12-20: recommended option. Recommended: `next-game update` and `rebuild` run
      `encrypt-tokens` automatically after their backup; a plain `docker compose up`
      never changes data, it only warns.
- [x] **5. Key lost on a machine with encrypted rows.** Decided 2026-12-20: recommended option. Recommended: the app starts and
      shows "reconnect needed" for those accounts (library stays usable). Alternative:
      refuse to start until the key is restored.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-20 | Initial draft | Claude |
| 2026-12-20 | Key source decided: file plus env var override | Claude |
| 2026-12-20 | Built: `services/token_crypto.py`, `services/token_cli.py`, the `EncryptedText` column, `next-game key` and `encrypt-tokens`, backup sidecars, restore warning, db-guard rules, docs. Decisions made while building: the key file is mounted read-only from `NG_TOKEN_KEY_FILE` (`/dev/null` when absent, so a plain `docker compose up` still starts); the file is rewritten in place on rotation so containers see it; database engines hide bound parameters so a failed write never puts a token in an error; `/health` carries the counts; a link request is refused up front (503) when no key is usable because its one-time code would otherwise be spent for nothing; `key rotate`, `prune` and `show` leave a key set in `.env` to the owner | Claude |
| 2026-12-20 | Questions 2 to 5 decided as recommended (direct `cryptography` dependency, chat history left in clear, automatic migration on update/rebuild after a backup, start in "reconnect needed" if the key is lost) | Claude |
| 2026-12-23 | Status set to done and requirement boxes ticked after checking main (#336, #337); a real-stack key rotation run is not recorded | Claude |
