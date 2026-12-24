# Command reference: the `next-game` command

Everything you need to run, rebuild, back up and restore the app from a terminal.
For first-time setup see the [README](../README.md); if something goes wrong see
[troubleshooting.md](troubleshooting.md). To open the app from a phone or laptop
on your home network, see [lan-access.md](lan-access.md).

## Running the app

`scripts/next-game` wraps Docker Compose so you can run the whole stack from any folder. Install it once:

```bash
<path-to-repo>/scripts/next-game install   # links next-game and next-game-update into ~/.local/bin
```

| Command | What it does |
|---|---|
| `next-game up` | Starts Docker Desktop if needed, starts every service, and waits until the backend is healthy. It also re-reads `.env` and 1Password and recreates the containers whose values changed, so it is the command to run after editing a setting or secret |
| `next-game up --no-llm` | Same, but leaves Ollama stopped to save memory |
| `next-game down` | Stops and removes the containers; database and model volumes are kept |
| `next-game rebuild` | Backs up the database, rebuilds exactly what is checked out (any branch, uncommitted changes included, never pulls), and waits. Use it to make localhost match your code |
| `next-game update` | Same as `rebuild`, but first pulls the latest `main` when you are on a clean `main`. If your secrets come from 1Password and its sign-in has expired, it signs you in itself first (see [Secrets from 1Password](#secrets-from-1password-optional)). Example: `next-game update` |
| `next-game status` | Lists the containers, the backend's health, and which commit the running app was built from (with a warning when that is not the code checked out), and whether the daily backup is on or off |
| `next-game logs [service]` | Follows the logs (default `backend`) |
| `next-game restart [service]` | Restarts one service (default `backend`). It does **not** re-read `.env` or 1Password: Docker keeps the values the container was created with. After changing a setting or secret, run `next-game up` instead. Example: `next-game up` |
| `next-game llm up\|down\|status` | Starts, stops or checks Ollama on its own |
| `next-game ai on\|off\|status` | Turns the AI (chat, mood search, AI explanations, the review writing check) on or off. On by default. See [The AI is optional](#the-ai-is-optional) |
| `next-game chat-data status\|report\|on\|off\|export [folder]\|candidates [folder]\|delete` | The AI chat keeps your questions, its answers and your thumbs on this computer only, so its quality can be measured. `status` shows counts, `report` shows how the chat is doing (figures only, no text), `off`/`on` stop or resume it, `export` saves a review file outside the repository (default `~/next-game-chat-review`), `candidates` saves only the questions that went badly, worst first, `delete` removes everything after you type `delete`. See [Chat learning data](../README.md#chat-learning-data) |
| `next-game chat-data glossary [delete <word>\|clear]` | Lists the words you taught the chat (for example `binned` meaning abandoned games). `delete <word>` removes one, `clear` removes all after you type `clear`. They are also removed by `chat-data delete`, and not used while chat learning is off. Example: `next-game chat-data glossary delete binned` |
| `next-game playtime-history status\|delete` | The app records each game's total playtime once a week, and again after each sync, on this computer only, so a year wrap-up can later show hours per month. Switch games keep only the days they were played, never hours, so the wrap-up calendar can include them. `status` shows how many weekly records and Switch play days exist and which weeks they cover (counts only). `delete` removes the whole history, Switch play days included, after you type `delete`; past weeks cannot be rebuilt, and earlier backups keep their own copy. Example: `next-game playtime-history status` |
| `next-game unlock-dates start [--anytime]\|pause\|resume\|stop\|status` | Steam and PlayStation keep the date of each achievement or trophy only for games you opened or finished, so the year wrap-up calendar and streaks lack dates for older games. This fetches the rest slowly in the background, a few games every ten minutes, only in the quiet hours (01:00 to 06:00 UTC) unless you add `--anytime`. It uses the background share of each platform's request budget, so syncs and opened games are never held up, and it skips PlayStation while that budget is busy or the PlayStation sign-in has expired (the run then just waits, and says so in `status`, until you sign in again). A game whose call failed is retried later and never given up on for that; only three real answers of no achievements do. Nothing runs until you start it. `pause` keeps its place and `resume` continues; `stop` ends the run and keeps the dates already fetched, and `start` later continues with the rest. `status` shows the state and how many games are dated or waiting (counts only). Example: `next-game unlock-dates start` |
| `next-game refresh-achievements <game>` | Asks Steam again about one game's achievements and fixes its numbers. Use it when a game you finished shows below 100%: a sync that Steam rejected or slowed down keeps that game's old numbers until a later sync works. `<game>` is part of its name (in quotes if it has spaces) or its Steam app id. It prints what was stored, what Steam says now, which achievements are still locked (hidden ones are marked), whether Steam's own list for the game differs from your account's, why Steam did not answer when it did not (too many requests, a private profile, no stats), and any other platform copy added to the same total. It also repairs the game's own total when that was out of date. It changes only that game. Nothing secret is printed. Example: `next-game refresh-achievements "Portal 2"` |
| `next-game recs-compare [folder]` | Checks whether a heavier ranking method would pick your games better than the simple one the app uses today, on your own library and history. Read-only: nothing in the database changes. Saves a plain-language report (counts and scores, no game names) in a folder outside the repository, default `~/next-game-recs-reports`. The app must be running. Example: `next-game recs-compare` |
| `next-game secrets on\|off\|status` | Optional: get the secrets from 1Password instead of `.env`. Off by default. See [Secrets from 1Password](#secrets-from-1password-optional) |
| `next-game dev frontend\|backend` | Starts the frontend or backend dev server outside Docker (also `npm run dev:frontend` and `npm run dev:backend`), with secrets from 1Password when that is on |
| `next-game lan on <address>\|off\|status` | Lets another device on your home network open the app (the app only; off by default). See [lan-access.md](lan-access.md) |
| `next-game backup` | Saves a verified copy of the database to `~/next-game-backups` |
| `next-game retention [N]` | Shows how many backups are kept, or saves a new number (1 or more) in `~/.config/next-game/backup-keep`. No shell setup needed. `NG_BACKUP_KEEP`, if set, still wins |
| `next-game prune [--keep N]` | Deletes the oldest backups, keeping the newest N (default 5, or the number saved with `next-game retention N`; `--keep N` overrides it for one run). Runs after every backup too |
| `next-game schedule on\|off\|status` | Backs up automatically once a day through cron |
| `next-game offsite set <folder>\|off\|status\|now` | Also copies every backup to another folder, such as one on Windows |
| `next-game encrypt-tokens` | Backs up, then encrypts any platform sign-in tokens still stored as plain text. Safe to run again; `update` and `rebuild` already do it |
| `next-game key status\|show [--force]\|saved\|new [--force]\|rotate\|prune` | Manages the key that encrypts the stored sign-ins. See [Sign-in tokens and the key](#sign-in-tokens-and-the-key) |
| `next-game restore <file>` | Replaces the database with a backup, after backing up and asking you to type the database name |
| `next-game wipe-db` | Starts over with an empty database, after backing up and asking you to type the database name |
| `next-game scheduled-backup` | What the cron line from `schedule on` runs every hour. You rarely need it yourself |
| `next-game install` | Links `next-game` and `next-game-update` into `~/.local/bin` |
| `next-game help` | Lists every command (also `-h` and `--help`) |

**Reading `next-game help`.** The help starts with the list of services (`restart` and `logs` take one of these names), then groups commands into sections (run the app, rebuild, two backup sections, replace or delete the database, setup). Every command shows an `Example:` line in cyan, section titles are yellow and command names green. A command that deletes or overwrites data (`wipe-db`, `restore`, `prune`, `retention`, which can delete older backups, and `key`, which can replace or remove the token key) has a red `WARNING:` line, which is plain text too, so it still shows without colors. Colors turn off by themselves when the output is not a terminal (a pipe or a file), when `NO_COLOR` is set, or when `TERM=dumb`. Folders in your home directory are shown as `~/...`, so the help reads the same for everyone. When you add a command to `scripts/next-game`, add it to `usage()` with an example in the same change (and a new service in `docker-compose.yml` to `ALL_SERVICES`, which a test compares with the compose file): the test "help lists every command the script accepts" fails otherwise, and a command that deletes data must also carry a `WARNING:` line.

**Health and auto-restart.** The backend's `/health` turns green once the API accepts requests; it never depends on Ollama or on the embedding model, which loads on first use in its own service. If the backend is still not healthy after 3 minutes, the command restarts it, at most twice, then stops and points you to the logs. The limits are environment variables: `NG_HEALTH_TIMEOUT` (seconds, default 180) and `NG_MAX_RESTARTS` (default 2).

**The LLM when idle.** Nothing keeps the model loaded on a schedule. Ollama unloads it after `OLLAMA_KEEP_ALIVE` minutes without use (15 by default), and the app asks it to load again when you open chat or click into Mood Search. To stop the Ollama container altogether for a while, run `next-game llm down`; chat and AI explanations stop working until `next-game llm up`.

### The AI is optional

<a id="the-ai-is-optional"></a>The AI needs a few GB of free memory and a model download of several GB. If your computer cannot spare that, turn it off:

```bash
next-game ai off      # stop using the AI
next-game ai on       # use it again
next-game ai status   # shows "AI: on" or "AI: off"
```

While it is off:

- The Ollama container is stopped and `next-game up`, `rebuild` and `update` never start it, so no model is downloaded, run or kept in memory.
- Chat, Mood Search and the writing check in reviews are paused. The Chat page, and the Mood Search box on Recommendations, say "AI is turned off" instead of failing, and the writing check button is hidden. "Why you'd like this" explanations show their plain fallback text.
- Everything else works the same: syncing, library, stats, backups and recommendations (they rank games with the embedding model that ships inside the app, not with Ollama). `/health` never depends on the AI.
- Nothing is deleted. Your database and the downloaded model stay where they are, so `next-game ai on` brings the AI back with no re-download and no lost data (the first question after a quiet spell takes up to a minute while the model loads).

If the app is running and its secrets come from 1Password (`next-game secrets on`), `ai on` and `ai off` need 1Password to be signed in, because they recreate the app's services. When it is not, the command stops with a message, leaves the setting as it was (so `ai status` stays true) and starts or stops nothing. Sign in to 1Password and run the command again, or switch to the `.env` file with `next-game secrets off`.

The choice is saved on your computer (in `~/.config/next-game`, next to the LAN setting) and survives restarts and updates. The app reads it as `AI_ENABLED`, which `docker-compose.yml` fills from `NG_AI_ENABLED` (the command sets it for you). A plain `docker compose up`, without the `next-game` command, keeps the AI on.

**Which code is running.** `rebuild` and `update` stamp every image with the commit, branch, a hash of the working tree and the build time (image labels set in `docker-compose.yml`). `status` reads those labels back from the running containers and compares them with what is checked out, so it reports what is actually running. When they differ, or the images were built some other way (a plain `docker compose build`), it prints a warning and tells you to run `next-game rebuild`. `up` starts the images it already has and prints the same warning when they are out of date. The backend container mounts `backend/` from disk, so Python edits reach it on a restart, but the frontend is baked into its image and only changes on a rebuild.

`next-game-update` is the same as `next-game update` and is kept for habit.

### Secrets from 1Password (optional)

By default the API keys and secrets sit in the `.env` file, and nothing here changes that. If you use 1Password you can keep them there instead, so no file on disk holds them. Design and reasons: `specs/secrets-1password.md`.

- **What you need.** The [1Password CLI](https://developer.1password.com/docs/cli/) (`op`), signed in on this computer, and an item in your vault with one field per secret. [`.env.tpl`](../.env.tpl) lists the fields and where to get each credential. It contains only references such as `op://NextGame/env/STEAM_API_KEY`, never values, so it is safe in git. Change the vault and item names there if yours differ.
- **Turn it on.** `next-game secrets on`. This only saves the setting (in `~/.config/next-game/secrets`); it reads nothing from 1Password and starts nothing. Then run `next-game up` from a terminal where you are signed in; 1Password may ask you to approve. A sign-in expires after a while; when it has, `up`, `rebuild`, `update`, `restore`, `wipe-db`, `ai on|off`, `lan on|off`, `dev` and the token-key commands that start a stopped app stop before changing anything and tell you to run `eval $(op signin)` (the `eval` is required; with the 1Password app connected to the CLI, unlock the app instead) and try again. Once it works, delete the secret lines from `.env` (`next-game secrets status` lists any that are left, by name only). Turn it off with `next-game secrets off`, which puts you back on `.env`.
- **`update` signs in for you.** With the setting on and your sign-in expired, `next-game update` runs `op signin` itself (it asks for your 1Password password, or the app asks you to approve), then carries on, so updating stays one command. The session exists only while the command runs and is never saved or shown. A command cannot sign in the terminal that started it, which is why the other commands still stop and tell you to run `eval $(op signin)`. It uses whichever 1Password account you set up with `op` (if you have several, `op` asks which one), and does nothing at all unless you turned `secrets on`. If sign-in is cancelled or fails, or `op` is not installed, `update` stops before changing anything and says what to do. Without a terminal to answer in (a scheduled run), it stops the same way.
- **What runs through 1Password.** Only the commands that create the app's containers (`up`, `rebuild`, `update`, `ai on|off`) and `next-game dev`. Each is run as `op run --env-file=.env.tpl -- <command>`, so the values exist only in that command's environment and 1Password hides them in its output. `status`, `logs`, `down`, `restart`, backups and restores never ask 1Password.
- **If 1Password is not ready.** With the setting on and `op` missing, `.env.tpl` missing or the sign-in refused, the command stops. It never starts the app from `.env` instead.
- **Docker keeps the values.** Compose passes the values to the containers when it creates them, and Docker stores them in the container's settings (visible to anyone who can run `docker inspect`) until `next-game down` removes the containers. A restart keeps the same values without asking 1Password. This is the cost of putting secrets in an app's environment, and why only the app's own containers get them.
- **The token key.** `TOKEN_ENCRYPTION_KEY` is in `.env.tpl` as a commented-out line, because the key is optional. Add a `TOKEN_ENCRYPTION_KEY` field to your item (the existing key, or a new Fernet key) and remove the `# ` to keep the key in 1Password. It then wins over the key file and over `.env`. `next-game key status` says "Key source: 1Password" and shows the fingerprint, which it works out inside `op run` without ever printing the key. `key show`, `saved`, `new`, `rotate` and `prune` refuse, because the key is managed in 1Password. To rotate it, put the new key first in the field (keys are separated by commas, newest first) and run `next-game up` to apply it.
- **Without 1Password.** Nothing changes: no `op`, no `.env.tpl`, no setting. A plain `docker compose up` also still works with secrets in `.env`.
- **Tests.** The tests use a fake `op` and check what the script asks it to do. They do not talk to a real 1Password account.

### Sign-in tokens and the key

Xbox, PlayStation and Nintendo Switch need a stored sign-in so a sync can run without asking you to sign in again. Those tokens are encrypted in the database (AES with an integrity check, through the Python `cryptography` library). Steam stores none. The key lives in a file outside the database, the backups and the off-machine copy; design and reasons: `specs/token-encryption.md`.

- **Where the key is.** `~/.config/next-game/token-key` (folder `NG_CONFIG_DIR`), one key per line, newest first, readable only by you. `next-game up`, `update` and `rebuild` create it the first time and never replace it. The app only reads it, through a read-only mount (`NG_TOKEN_KEY_FILE` in `docker-compose.yml`). To manage the key yourself, set `TOKEN_ENCRYPTION_KEY` in `.env` instead (several keys separated by commas, newest first); it wins over the file, and `key rotate`, `key prune` and `key show` leave it to you. A `TOKEN_ENCRYPTION_KEY` that comes from 1Password (see [Secrets from 1Password](#secrets-from-1password-optional)) wins over both.
- **Save a copy, once.** `next-game key show` explains the risk, asks you to type `show`, then prints the key on your terminal only (never into a pipe or a log) so you can put it in a password manager. The key is as sensitive as the tokens: never paste it into a chat, an email, an issue or the repository. Then run **`next-game key saved`** (it asks you to type `saved`). That records the key's short fingerprint, never the key, in `token-key.saved` beside the key file, and from then on `key show` refuses and says the key was marked as saved. A new key from `key new --force` or `key rotate` starts unsaved again, so you save each new key once. `key show` and `key saved` also refuse when the key file can be read by other users (fix with `chmod 600`).
- **Printing it again on purpose.** If every copy is lost, `next-game key show --force` prints the saved key after a second, stronger confirmation. The lock is deliberate friction against casual printing, so keep that option: without any copy of the key, every platform has to be linked again.
- **What this does and does not protect.** The key still sits in `token-key` (or in `.env`), so anyone who can read those files on this machine, or who runs as you, can read it directly, and so can anyone who deletes `token-key.saved` and runs `key show`. The lock protects against showing the key on screen, in shared screens, screen recordings, shell history and chats by accident. It does not protect against someone with full access to your account or machine; for that, keep the machine itself private.
- **Moving to encrypted tokens.** `next-game update` and `rebuild` back up the database, and once the app is up they encrypt any token still stored as plain text. It is safe to run again, and each token is read back and compared before it is kept. `next-game encrypt-tokens` does the same on its own. A plain `docker compose up` never changes data; the backend only logs a warning (and `/health` shows counts) while some tokens are still plain.
- **`next-game key status`** shows the key's fingerprint (a short label, not the key), whether it is marked as saved, a warning if the key file is readable by others, and how many tokens are encrypted, still plain, or unreadable. It never prints the key.
- **`next-game key rotate`** backs up, puts a new key on the first line (the old ones stay below), and re-encrypts every token with it. Nobody has to link an account again. `next-game key prune` then removes keys no stored token needs, after you type `prune`; your older backups may still need a removed key.
- **`next-game key new`** creates a key when there is none. If one exists it refuses unless you add `--force`, which keeps the old file beside the new one (`token-key.replaced-<date>`) and makes every stored sign-in unreadable until the old key is put back or the accounts are linked again. If encrypted tokens exist but the key file is gone, `up` stops and says so rather than creating a fresh key over them.
- **Backups.** Each backup has a small `<dump>.keyid` file next to it holding only the key's fingerprint. `next-game restore` compares it with your key and warns, without failing, when the backup needs a key you do not have. Dumps made before encryption restore fine; run `next-game encrypt-tokens` afterwards.
- **If the key is lost.** The app still starts. Xbox, PlayStation and Switch show "reconnect needed" and you link each again (a few minutes each). Steam, the library, ratings and chats are untouched. If the old key turns up later, add it as a new line at the bottom of the key file and those accounts work again. See [troubleshooting.md](troubleshooting.md#a-platform-says-reconnect-needed-or-the-token-key-is-lost).

### Protecting the database

The database lives in one Docker volume, `next-game_postgres_data`. Five layers keep it safe (design and reasons: `specs/database-protection.md`):

1. **Claude Code hook.** `scripts/db-guard.py` runs before every Bash command a Claude agent runs in this repo and refuses the ones that could delete the data: `docker compose down -v`, `docker volume rm`/`prune`, `docker system prune --volumes`, `DROP`/`TRUNCATE`/`DELETE FROM` without `WHERE` sent to `psql` or Python, `dropdb`, `pg_restore --clean`, `alembic downgrade`, deleting the volume's files, unregistering Docker Desktop's WSL distro, and `next-game wipe-db`/`restore`. It also refuses commands that would print or read the token encryption key (the key file, `next-game key show|new|rotate|prune`, echoing `TOKEN_ENCRYPTION_KEY`). Agents cannot edit `.claude/settings.json`, so they cannot turn it off. A text that only mentions such a command, like a commit message quoting `docker compose down -v`, is refused too; put that text in a file and pass the file.
2. **External volume.** `docker compose down -v` skips external volumes, so typing it in your own terminal no longer deletes the database.
3. **`next-game` commands.** `down` takes no options. `wipe-db` and `restore` are the only ways the command deletes data, and both save a backup first and need you to type `nextgame` at the terminal. `rebuild` and `update` save a backup before they rebuild, because new migrations run when the backend starts.
4. **Backups.** `next-game backup` writes `pg_dump` files to `~/next-game-backups` (change it with `NG_BACKUP_DIR`), readable only by you, and checks each one reads back. Restore one with `next-game restore <file>`.
5. **Housekeeping and copies.** After every backup, `next-game` keeps only the newest 5 (change it with `next-game retention N`). It deletes nothing unless the newest ones read back, keeps any old dump it cannot verify, and never touches the `pre-restore` and `pre-wipe` safety copies. `next-game schedule on` adds one cron line that runs hourly and saves a backup only when none is under 23 hours old; it skips quietly when Docker or the database is stopped, and logs to `~/next-game-backups/schedule.log`. On WSL cron must be running (`sudo service cron start`). `next-game offsite set /mnt/c/Users/<you>/next-game-backups` copies each new backup to a Windows folder, checks the copy matches, and never deletes from it. Those files hold your whole library, so keep that folder private (and do not put it in a shared sync folder you would not trust with the data).

**What is not covered.** The hook is a seatbelt against mistakes, not a sandbox: a command hidden in a script file or an encoded string gets past it, and it does nothing for commands you type yourself. `docker volume rm next-game_postgres_data` typed in your own terminal while the stack is stopped still deletes the data, and so does resetting Docker Desktop. Backups cover those cases, and only if they exist: without `offsite` set they are on the same disk, and even with it the Windows folder is usually the same physical disk, so a disk failure still needs a copy on another drive.

The script is covered by `npm run test:scripts` (bats, with fake `docker` and `sleep` so no daemon is needed) and `npm run lint:scripts` (shellcheck).

## Regenerating the app icons

The favicon, iPhone home screen icon and web app icons in `frontend/public` are generated from one hand-authored SVG in `frontend/scripts/icon-svg.mjs`. To change the artwork or colors, edit that file and run:

```bash
npm run icons --workspace frontend
```

The script renders with the Chromium that Playwright already installs (set `CHROMIUM_PATH` to use another binary). Commit the regenerated files; a unit test checks that `icon.svg` still matches the template.
