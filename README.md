# NextGame

A personal gaming companion that connects to your game libraries and helps you
decide what to play next, starting with the games you already own but have not
played. It runs on your own computer, for one person, and keeps your data there.

## What it does today

- **Library.** Imports your Steam library with playtime and achievements, and
  optionally your Xbox, PlayStation and Nintendo Switch games. Games are
  grouped as Backlog, Playing, Played, Paused or Abandoned. You can search,
  star favorites, hide games and rate them.
- **Recommendations.** Picks from your own backlog based on what you have
  enjoyed, with a match score, estimated time to beat (from HowLongToBeat) and
  a short explanation of why a game fits. A separate **Discover** view suggests
  games you do not own, and a wishlist keeps the ones you want.
- **Mood search.** Describe what you feel like playing ("a short story-driven
  game") and get matches from your library.
- **Chat assistant.** Ask questions about your library and taste. The answers
  come from a language model that runs on your own machine, and conversations
  are saved locally.
- **Feedback and insights.** Like or dislike a recommendation and see what the
  app has learned about your taste.
- **Stats.** Total games and playtime, most played games, favorite genres and
  achievement progress.
- **Subscription catalogs.** Shows which games are in Xbox Game Pass or
  PlayStation Plus.

It is built for a single user: one Steam account is allowed to sign in, and
there are no accounts for other people.

## Quick start

You need Docker with Docker Compose v2, a Steam account, and about 15 minutes.
Docker will download several gigabytes the first time (the app, a database and
the language model).

1. **Get your keys.** A Steam Web API key and free IGDB (Twitch) credentials.
   Step by step: [docs/platforms.md](docs/platforms.md).
2. **Configure.**
   ```bash
   git clone https://github.com/lcnunes09/next-game.git
   cd next-game
   cp .env.example .env
   ```
   Fill in `.env`: your Steam and IGDB keys, your 17-digit SteamID64 as
   `ALLOWED_STEAM_ID`, and two random secrets for `AUTH_SECRET` and
   `API_SECRET_KEY` (run `openssl rand -hex 32` twice). Keep the `.env` file
   private and never commit it.
3. **Start.**
   ```bash
   docker volume create next-game_postgres_data   # once; the database lives here
   docker compose up -d
   docker compose exec ollama ollama pull openhermes   # the local AI model
   ```
   The AI is optional. If your computer cannot spare the memory for it, skip the
   `ollama pull` line and run `next-game ai off` after installing the command
   (see [docs/commands.md](docs/commands.md#the-ai-is-optional)). Everything
   except chat, Mood Search and the AI writing aids works without it.
   The backend takes about two minutes to become healthy the first time.
4. **Open** [http://localhost:3000](http://localhost:3000) and sign in with
   Steam. Your library syncs automatically (1 to 2 minutes for 100 games).
5. **Optional extras.** Link Xbox, PlayStation or Nintendo Switch in
   **Settings → Platforms**. To get recommendations for games you do not own, build the Discover catalog:
   `docker compose exec celery celery -A tasks.celery_app call tasks.sync_tasks.ingest_catalog_task`.
   For AI explanations, open **Settings → AI Dataset**, press **Pull Library**,
   then **Generate Embeddings**.

After the first run, the `next-game` command is the easier way to start, update,
back up and restore the app. See [docs/commands.md](docs/commands.md).

## Privacy and data

NextGame is designed so your library and your activity stay on your own
machine. Here is exactly what is stored, where, and what leaves it.

### What is stored, and where

Everything lives on the computer that runs the app, in Docker volumes:

- **Database (PostgreSQL).** Your library, playtime and achievements, ratings,
  likes and dislikes, recommendation history, chat conversations, and your
  settings. Platform sign-in tokens for Xbox, PlayStation and Nintendo are kept
  here too, but **encrypted**: the key is a file outside the database and
  outside your backups (`~/.config/next-game/token-key`, created for you on
  first run, readable only by you), so a copy of the database or a backup alone
  does not give anyone your sign-ins. Steam needs no stored token. The library
  itself, your ratings and your chat history are **not** encrypted, so protect
  the machine and your backups. Save a copy of the key in a password manager
  (`next-game key show`, then `next-game key saved`, after which the command stops printing it); if it is lost, those accounts only need to be linked
  again. See [docs/commands.md](docs/commands.md#sign-in-tokens-and-the-key).
- **Redis.** A cache, job queue and request counters. It holds no library data of its own.
- **Language model and embedding model.** Downloaded once and run locally.
- **`.env` file.** Your API keys and secrets. It is ignored by git. If you use
  1Password, you can keep the secrets there instead and leave them out of the
  file: see [docs/commands.md](docs/commands.md#secrets-from-1password-optional).
- **Sign-in cookie.** A signed, HTTP-only cookie that lasts seven days.

All of the services listen only on `127.0.0.1` (the computer itself). The one
exception is **LAN access**, which is off by default: when you switch it on,
only the web page is opened to your home network, and only the Steam account in
`ALLOWED_STEAM_ID` can sign in. See [docs/lan-access.md](docs/lan-access.md).

### Backups and copies on other disks

The `next-game backup` command writes database dumps to a folder in your home
directory, readable only by you. Two options copy them elsewhere, and both are
off until you turn them on:

- `next-game backup schedule on` runs a backup about once a day.
- `next-game backup offsite on <folder>` also copies each backup to another folder,
  for example on another drive.

These files contain your whole library (the platform tokens inside them are
encrypted, and the key is never copied there), so keep those folders private and
do not put them in a shared or cloud-synced folder you would not trust with that
data. Details: [docs/commands.md](docs/commands.md).

### What is sent to outside services

The app contacts these services, and nothing else, while it runs:

| Service | Why | What it receives |
|---|---|---|
| Steam | Sign-in and library sync | Your SteamID and your API key. Sign-in happens on Steam's own page. Library sync runs daily and when you press Sync. |
| Steam store and SteamSpy | Game tags, store details and public reviews | Game ids or titles, one at a time |
| IGDB (Twitch) | Descriptions, genres, artwork, release data | Your IGDB client id and secret, and game titles or ids |
| HowLongToBeat | Time-to-beat estimates | Game titles |
| Steam and IGDB image servers | Cover art | Image requests from your computer, so they can see your IP address |
| Xbox, if linked | Library, playtime, achievements | Your Microsoft sign-in token. Syncs once a day while the app is running (turn off with `next-game daily-sync off`) and when you press Sync. |
| PlayStation, if linked | Library, playtime, trophies, PlayStation Plus catalog | Your PlayStation sign-in token. Syncs once a day while the app is running and the sign-in is valid (turn off with `next-game daily-sync off`), and when you press Sync. |
| Nintendo, if linked | Playtime | Your Nintendo sign-in token. Only when you press Sync. |
| Xbox Game Pass catalog | Which games are in Game Pass | A public, anonymous request with no account information. Runs weekly. |

Setup downloads, which happen at install or build time rather than while you
use the app, come from Docker Hub, the Python and Node package registries, the
Hugging Face model hub (the embedding model) and the Ollama model library. The
web fonts are fetched when the frontend is built and served from your own
machine afterwards.

The Xbox, PlayStation and Nintendo links are made over unofficial or
semi-official interfaces. See [docs/platforms.md](docs/platforms.md) for the risks the
platforms impose.

### AI and language model calls

Chat, mood search and recommendation explanations use **Ollama running in a
container on your computer**. Your questions, library and chat history are
never sent to any cloud AI service, and the app has no code path that sends
them to one. The embedding model also runs locally and is set to refuse network
access once installed.

The AI is optional. `next-game ai off` stops the Ollama container so no model is
downloaded, run or kept in memory; chat, Mood Search and the AI explanations
pause, and the rest of the app works as before. `next-game ai on` brings it
back with nothing lost. See [docs/commands.md](docs/commands.md#the-ai-is-optional).

### Chat learning data

To measure and improve the chat, the app keeps each chat question, the answer,
how it was made, and any thumbs or "this is wrong" note you give, **in your own
database on your computer**. Nothing is sent anywhere, and the app never reads
these notes back into an answer, so they cannot change a figure the app
computes. It is on by default, and old entries are removed after 12 months
(`CHAT_LEARNING_RETENTION_MONTHS` changes that). Deleting a saved chat also
deletes its entries.

- `next-game data chat status` shows whether it is on and how many entries exist.
- `next-game data chat report` shows how the chat is doing as figures only: answers by kind, how many had a sentence removed or fell back to plain facts, thumbs, and the slowest answers. It shows no question or answer text.
- `next-game data chat off` stops keeping new ones; `on` resumes it.
- `next-game data chat candidates` saves only the questions that went badly (a note, a thumbs down, or a fallback to plain facts), worst first and without the answers, to the same kind of folder, so they can be reviewed and turned into test cases.
- `next-game data chat delete` removes everything after you type `delete` (including the records of games the chat suggested, which are used to see whether suggestions worked), including the exported files in the default folder (exports you saved in another folder are yours to remove). Backups made earlier keep their own copy.
- `next-game data chat glossary` lists the words you taught the chat; `glossary delete <word>` removes one and `glossary clear` removes all of them (after you type `clear`).
- `next-game data chat export` saves the entries to a file in a folder outside
  the repository (`~/next-game-chat-review`), with no names, ids or paths, for
  you to review. Your regular backups include this data, like the rest of the
  database.

### What is never sent

- Your database contents: your ratings, likes, chat messages, notes and
  recommendation history.
- Your library as a list. Outside services only see individual game titles or ids,
  looked up one at a time.
- Your backups.
- Any analytics or usage data. The app has no analytics or tracking, and the
  frontend framework's own telemetry is switched off.
- Your sign-in tokens, to anyone other than the platform they belong to.

## Unofficial platform routes

Xbox, PlayStation, Nintendo Switch and HowLongToBeat have no public API for this
use, so the app reads them through unofficial routes that can change or be
restricted at any time. Using them is your responsibility, and a fork's is its
own. The app keeps its calls light: a pause between calls, a cap per sync and
per day, and a rest when a service asks it to slow down. See
[Unofficial routes and call limits](docs/platforms.md#unofficial-routes-and-call-limits);
`next-game status` shows today's calls per service.

## More documentation

- [Command reference](docs/commands.md): the `next-game` command, backups and restore.
- [Connecting other platforms](docs/platforms.md): Steam, IGDB, Xbox, PlayStation and Nintendo Switch.
- [Troubleshooting](docs/troubleshooting.md)
- [LAN access](docs/lan-access.md): open the app from another device at home.
- For contributors: [Development guide](docs/development.md), [Architecture](docs/architecture.md), [Testing](docs/testing.md), [Project structure](docs/project-structure.md), and the feature specs in [specs/](specs/).

## Tech stack

- **Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS
- **Backend:** FastAPI (Python 3.12), PostgreSQL, Redis, Celery
- **AI:** Ollama (local language model), sentence-transformers, scikit-learn
- **Infrastructure:** Docker Compose

## License

NextGame is released under the [Apache License 2.0](LICENSE). You may use, change and share it, including commercially, as long as you keep the license and the copyright notices (see [NOTICE](NOTICE)) and state your changes. The license also includes a patent grant and comes with no warranty.

## Credits

- Game metadata from [IGDB](https://www.igdb.com/)
- Time-to-beat estimates from [HowLongToBeat](https://howlongtobeat.com/)
- Local AI by [Ollama](https://ollama.com/)
