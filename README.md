# NextGame

Your personal gaming companion that connects to your Steam library and helps you discover what to play next from your own backlog.

**What it does:**
- Syncs your Steam library automatically
- Recommends games you already own but haven't played yet
- Shows you how long each game takes to beat
- Explains why you might like each recommendation using AI
- Discovers new games outside your library that match your taste
- Tracks your gaming stats and achievements

---

## Features

### 🎮 Smart Library Management
- **Automatic Steam sync** — imports your games, playtime, and achievements
- **Smart organization** — games are tagged as Backlog, Playing, Played, Paused, or Abandoned
- **Quick search** — find any game instantly
- **Favorites** — star your best games
- **Hide games** — remove clutter from your view

### 🎯 Personalized Recommendations
- **From Your Backlog** — suggests unplayed games you already own based on what you've enjoyed
- **Discover New Games** — finds games outside your library that match your taste
- **Match Scores** — shows how well each game fits your preferences
- **Time Estimates** — displays how long it takes to beat (Story / Extras / 100%)
- **AI Explanations** — tells you why you'd like each game, powered by real player reviews

### 🤖 AI Gaming Assistant
- **Natural Language Search** — ask "show me short story-driven games" and get results
- **Gaming Chat** — talk to an AI that knows your library and gaming preferences
- **Persistent History** — all your conversations are saved

### 📊 Statistics Dashboard
- Total games, playtime, and achievement progress
- Top played games (all-time and this year)
- Favorite genres breakdown
- Perfect completion tracking

---

## Quick Start

### Prerequisites
- **Docker** and **Docker Compose** (v2+)
- A **Steam account** with a public profile
- **15 minutes** for initial setup

### 1. Get Your API Keys

You'll need two free API keys:

**Steam Web API Key**
1. Visit [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey)
2. Sign in with Steam
3. Enter any domain name (e.g., `localhost`)
4. Copy your API key

**IGDB API Credentials** (for game metadata)
1. Visit [dev.twitch.tv/console](https://dev.twitch.tv/console/apps)
2. Click "Register Your Application"
3. Name: `NextGame` (or anything)
4. OAuth Redirect URL: `http://localhost:3000`
5. Category: `Application Integration`
6. Copy your **Client ID** and **Client Secret**

### 2. Install and Configure

```bash
# Clone the repository
git clone <repo-url> next-game
cd next-game

# Create your configuration file
cp .env.example .env
```

Edit `.env` and fill in your API keys:

```bash
# Your Steam credentials
STEAM_API_KEY=your_steam_api_key_here

# IGDB credentials (from Twitch)
IGDB_CLIENT_ID=your_twitch_client_id_here
IGDB_CLIENT_SECRET=your_twitch_client_secret_here

# Security (generate random secrets)
AUTH_SECRET=run_openssl_rand_hex_32
API_SECRET_KEY=run_openssl_rand_hex_32

# URLs (leave as-is for local setup)
NEXTAUTH_URL=http://localhost:3000
BACKEND_URL=http://backend:8000
```

To generate the security secrets, run:
```bash
openssl rand -hex 32
```
Run it twice and paste the outputs into `AUTH_SECRET` and `API_SECRET_KEY`.

### 3. Start the Application

```bash
# Create the database volume once (it is external so `down -v` cannot delete it)
docker volume create next-game_postgres_data

# Start all services (first time takes 2-3 minutes to download)
docker compose up -d

# Pull the AI model (required for recommendations)
docker compose exec ollama ollama pull openhermes
```

### 4. Open and Sign In

1. Visit [http://localhost:3000](http://localhost:3000)
2. Click **Sign in with Steam**
3. Your library will sync automatically (takes 1-2 minutes for 100 games)

### 5. Connect Your Xbox Account (Optional)

NextGame runs fully on Steam alone. Linking Xbox brings in the games you've
played there, with playtime and achievements, alongside your Steam library.

It needs a Microsoft app registration, which is why it's optional:

1. Go to [Azure → App registrations](https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade) → **New registration**
2. **Supported account types**: *Personal Microsoft accounts only*
3. **Redirect URI**: platform **Web**, exactly `http://localhost:8000/api/platforms/xbox/callback`
4. **Certificates & secrets → New client secret**, then copy the **Value** column

   > The table shows two columns and it catches almost everyone: the **Value**
   > (~40 chars, usually contains `~`) is what you need. The **Secret ID** is a
   > GUID and will not work. The Value is only shown once.

Add both to `.env`, then recreate the services so they pick them up:

```bash
XBOX_CLIENT_ID=your_application_client_id
XBOX_CLIENT_SECRET=your_client_secret_value
```

```bash
docker compose up -d --force-recreate backend celery celery-beat
```

Then go to **Settings → Platforms → Link**, sign in with the Microsoft account
your Xbox uses, and press **Sync**.

**What comes across:** Xbox reports playtime for most titles and achievements
for nearly all of them. Games the Xbox app merely detected running on Windows
are skipped — those are usually Steam games you already own, and Xbox has no
playtime for them.

---

### 6. Connect Your PlayStation Account (Optional)

NextGame runs fully on Steam alone. Linking PlayStation brings in the games
you've played there, with playtime and trophies, alongside your other
libraries.

Sony offers no app registration for this — unlike Xbox, there's nothing to add
to `.env`. The credential is an **npsso** value: a session cookie your browser
already holds once you're signed in to PSN.

1. Sign in at [playstation.com](https://www.playstation.com/) in a browser
2. Visit [`https://ca.account.sony.com/api/v1/ssocookie`](https://ca.account.sony.com/api/v1/ssocookie)
   — the page shows raw JSON like `{"npsso":"<64 characters>"}`; copy the value
3. Go to **Settings → Platforms**, paste it into the PlayStation field, and
   press **Link**

Then press **Sync** to import your library. Sync is manual only — nothing
runs on a schedule for PlayStation, so it never touches Sony's servers unless
you press the button.

**The code expires in about 10 days.** This isn't a bug to work around; PSN
simply doesn't offer anything longer-lived (confirmed against a real account —
the ~60 days some library documentation claims did not hold up). When it does,
sync will fail with a clear message and the same paste field reappears right
there to reconnect — no need to unlink first.

> This uses an unofficial API — there's no Sony-sanctioned way to do this at
> all. The library it's built on warns that heavy use carries a real, if
> unquantified, risk of PSN account restrictions, and recommends a secondary
> account rather than your primary one. NextGame respects a self-imposed
> request budget well under what the library itself allows, but the
> underlying risk is Sony's to decide, not something this app can eliminate.

**What comes across:** playtime and trophies for everything PSNAWP can see.
Sony's own catalog occasionally lists one game under two separate PSN
listings — a demo alongside the full release, or a bundle SKU next to the
game's real trophy list — which can briefly show as two library entries
before they're recognised as one and folded together.

---

### 7. Connect Your Nintendo Switch Account (Optional)

NextGame runs fully on Steam alone. Linking Nintendo Switch brings in the
games you've played there, with playtime, alongside your other libraries.

**Before you begin:** your Switch console needs to already be paired to the
Nintendo Account you're about to link, through the official [Nintendo
Switch Parental Controls](https://www.nintendo.com/us/mobile-apps/parental-controls/)
app (a QR code shown on your console, a 6-digit code entered in the app).
NextGame can't do that pairing for you — without it, there's nothing to sync.

Like Xbox, there's a real sign-in step; like PlayStation, there's no
`.env` entry to add (Nintendo's own app registration is public and fixed,
the same for every install):

1. Go to **Settings → Platforms → Link Nintendo Account** — this opens a
   new tab to sign in with your Nintendo Account
2. After signing in, your browser will fail to open the page it redirects
   to (a page only Nintendo's own apps can open) — copy that address from
   the address bar, or from a "Couldn't open page" screen
3. Paste it back into the field that appeared in Settings, and press **Link**

Then press **Sync** to import your library. Sync is manual only — nothing
runs on a schedule for Nintendo Switch, so it never touches Nintendo's
servers unless you press the button.

**No achievements or trophies** — the Switch doesn't have a platform-wide
system for either (confirmed true for Switch 2 as well), so only playtime
comes across for these titles.

> This uses an unofficial API — Nintendo offers no consumer API at all.
> Community tools built on the same access (`stat.ink` and its predecessors)
> have run for years without incident; the one confirmed enforcement action
> tied to it was against a different, unrelated app accessing a different
> service (SplatNet 3), not this one. The underlying risk is Nintendo's to
> decide, not something this app can eliminate.

---

### 8. Build Your Discover Catalog (Optional)

To get game recommendations outside your library:

```bash
# Populate the catalog with 5,000 quality games (takes ~2 minutes)
docker compose exec celery celery -A tasks.celery_app call tasks.sync_tasks.ingest_catalog_task
```

### 9. Enable AI Explanations (Optional)

For personalized AI-powered recommendation explanations:

1. Go to **Settings → AI Dataset**
2. Click **Pull Library** (fetches player reviews for your games)
3. Click **Generate Embeddings** (takes ~30 seconds)
4. Now your recommendations will include detailed "Why you'd like this" explanations

---

## Configuration

### Environment Variables

All configuration is in the `.env` file at the root of the project.

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `STEAM_API_KEY` | ✅ | Your Steam Web API key | `A1B2C3D4E5F6...` |
| `IGDB_CLIENT_ID` | ✅ | Twitch developer client ID | `abc123xyz...` |
| `IGDB_CLIENT_SECRET` | ✅ | Twitch developer client secret | `def456uvw...` |
| `XBOX_CLIENT_ID` | — | Microsoft app id, for linking Xbox | `f894e6e3-...` |
| `XBOX_CLIENT_SECRET` | — | Microsoft client secret **Value** | `Ab7Q~xK...` |
| `AUTH_SECRET` | ✅ | Random 32+ character secret | Generate with `openssl rand -hex 32` |
| `API_SECRET_KEY` | ✅ | Random 32+ character secret | Generate with `openssl rand -hex 32` |
| `NEXTAUTH_URL` | ✅ | Your frontend URL | `http://localhost:3000` |
| `BACKEND_URL` | ✅ | Backend service URL | `http://backend:8000` (Docker)<br>`http://localhost:8000` (local) |
| `DATABASE_URL` | Auto | PostgreSQL connection | Set automatically by Docker Compose |
| `REDIS_URL` | Auto | Redis connection | Set automatically by Docker Compose |
| `OLLAMA_BASE_URL` | — | AI model service URL | `http://ollama:11434` (default) |
| `OLLAMA_MODEL` | — | AI model to use | `openhermes` (default) |

### Privacy & Data

- **All data stays on your machine** — nothing is sent to external servers except API calls to Steam, IGDB, and (if you link them) Xbox, PlayStation, and Nintendo Switch
- **PlayStation and Nintendo Switch sync are manual only** — nothing runs on a schedule for either, so neither ever contacts Sony's or Nintendo's servers unless you press Sync
- **No `.env` entry for Nintendo Switch** — unlike Xbox, its app registration is public and fixed, the same for every install
- **Single-user only** — designed for your personal use, not multi-user
- **Your Steam profile must be public** for the initial sync (you can make it private afterwards)

---

## Usage Tips

### First Time Setup
1. After signing in, wait for your library to sync (progress shows in the UI)
2. Visit **Recommendations → For You** to see your personalized picks
3. Check **Settings → AI Dataset** to enable AI-powered explanations
4. Go to **Settings → Categories** to customize which game statuses you want to see

### Managing Your Library
- **Star games** to mark them as favorites
- **Hide games** you don't want to see (Settings → Hidden Games to restore)
- **Change status** manually (right-click or click on a game card)
- **Rate games** to improve recommendations (1-10 stars)

### Getting Better Recommendations
- Play games and let the system learn your taste
- Rate games you've played (especially favorites and games you didn't like)
- The more you use it, the better the recommendations become

### Using the AI Assistant
- Go to **Chat** to ask questions about games
- Try: "Show me short indie games in my backlog"
- Try: "What should I play if I liked Hades?"
- All conversations are saved automatically

---

## Updating

To update to the latest version:

```bash
# Pull the latest code
git pull

# Rebuild and restart (keeps your data)
docker compose up -d --build
```

Your game library, ratings, and chat history are preserved in Docker volumes.

---

## Troubleshooting

### Can't sign in with Steam
- Make sure your Steam profile is **public** (at least temporarily)
- Check that `STEAM_API_KEY` is correct in `.env` (the login page names the exact problem)
- **After editing `.env`, run `docker compose up -d --force-recreate`** — Compose bakes `env_file` values in when a container is created, so `docker compose restart` will keep using the old values
- Clear your browser cookies and try again

### Library not syncing
- Check that your Steam profile is public
- Look at the logs: `docker compose logs backend`

### Recommendations not working
- Make sure the Ollama model is downloaded: `docker compose exec ollama ollama list`
- If not, pull it: `docker compose exec ollama ollama pull openhermes`
- Check the backend logs: `docker compose logs backend`

### Port already in use
If port 3000 is already taken:
```bash
# Stop the conflicting service, or change the port in docker-compose.yml
# under the 'frontend' service: "3001:3000" instead of "3000:3000"
```

### Reset everything
To start over with an empty database (⚠️ deletes all your data):
```bash
next-game wipe-db
```
It saves a backup to `~/next-game-backups` first and asks you to type the
database name. `docker compose down -v` no longer deletes the database: its
volume is external. See `docs/development.md` → "Protecting the database".

---

## Local Development

If you want to modify the code, see the [Development Guide](docs/development.md) for:
- Running the frontend locally with hot-reload
- Setting up the backend for development
- Running tests
- Contributing guidelines

---

## Technical Documentation

- [Architecture Overview](docs/architecture.md) — How the system works
- [Development Guide](docs/development.md) — Local setup and workflows
- [Testing Guide](docs/testing.md) — Running and writing tests
- [Project Structure](docs/project-structure.md) — File organization
- [API Documentation](docs/api.md) — Backend endpoints

---

## Tech Stack

Built with modern, production-ready tools:
- **Frontend:** Next.js 15, React 19, TypeScript, Tailwind CSS
- **Backend:** FastAPI (Python 3.12), PostgreSQL, Redis
- **AI/ML:** Ollama (local LLM), sentence-transformers, scikit-learn
- **Infrastructure:** Docker Compose

---

## License

[Your license here]

---

## Credits

- Game metadata from [IGDB](https://www.igdb.com/)
- Playtime estimates from [HowLongToBeat](https://howlongtobeat.com/)
- Powered by [Ollama](https://ollama.com/) for local AI
