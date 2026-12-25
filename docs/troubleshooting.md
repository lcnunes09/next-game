# Troubleshooting

Start with `next-game status` (see [commands.md](commands.md)): it shows which
containers run, whether the backend is healthy and which code the running app
was built from. Logs: `next-game logs [service]`, or `docker compose logs backend`.

## The app is slow to start

The backend can take a while to become healthy after `next-game up` (it runs
database migrations first, and a slow disk or a busy computer adds to that).
`next-game up` waits for it and, if the
backend is still unhealthy after 3 minutes, restarts it (at most twice) before
pointing you to the logs. The limits are `NG_HEALTH_TIMEOUT` and `NG_MAX_RESTARTS`
([commands.md](commands.md)).

## The first search after a break is slow, or search says embeddings are unavailable

The embedding model (used by Discover, Mood Search and recommendations) runs in
its own `embedder` service and is released after 10 minutes without use. The next
search starts it again, which takes a few seconds once. To keep it loaded longer
(or free the memory sooner), set `NG_EMBEDDER_IDLE_SECONDS` in `.env`.

If searches report that embeddings are unavailable, check the service:

```bash
docker compose ps embedder
docker compose logs embedder
```

A message that the model files are missing means the image needs a rebuild:
`next-game rebuild`. A message that the shared key was rejected means
`API_SECRET_KEY` differs between services; after editing `.env`, run
`next-game up`.

## Can't sign in with Steam

- Make sure your Steam game details are **public** (at least temporarily).
- Check that `STEAM_API_KEY` is correct in `.env`. The login page names the exact problem.
- Check that `ALLOWED_STEAM_ID` is your own 17-digit SteamID64. Any other account is refused, and an empty value refuses everyone.
- **After editing `.env` or a 1Password value, run `next-game up`.** Docker bakes the values in when a container is created, so `next-game restart` keeps using the old ones; `up` re-reads `.env` and 1Password and recreates what changed.
- Clear your browser cookies for the app and try again.
- Getting a `401` or a sign-in loop when running the frontend outside Docker: see [Troubleshooting local dev](development.md#troubleshooting-local-dev).

## The library does not sync

- Check that your Steam game details are public.
- Look at the logs: `next-game logs backend`.

## Recommendations or chat do not work

- The AI model must be downloaded: `docker compose exec ollama ollama list`. If it is missing, pull it with `docker compose exec ollama ollama pull openhermes`.
- If chat says "AI is turned off", the AI was switched off on purpose. Run `next-game ai on` (see [commands.md](commands.md#the-ai-is-optional)).
- If you stopped the model to save memory (`next-game llm down` or `next-game up --no-llm`), start it again with `next-game llm up`.
- Check the backend logs: `next-game logs backend`.

## A platform will not link or sync

See [platforms.md](platforms.md) for the setup of each one. The most common causes:

- **Xbox, "unauthorized_client: The client does not exist or is not enabled for consumers" on Microsoft's sign-in page:** Microsoft does not accept the client ID NextGame sent. Start with the one check that splits the cases: compare the `client_id=` in the address bar of the error page with the **Application (client) ID** on your app's Overview page in Azure.
  - **They differ:** NextGame is still running with an old value. `next-game restart` does **not** re-read `.env` or 1Password, because Docker keeps the values the containers were created with. Run `next-game up` instead (with 1Password on, from a terminal where you are signed in). With 1Password on, its value is used and `.env` is ignored.
  - **They match:** the problem is the app registration in Azure. Check that **Supported account types** include personal Microsoft accounts (see [platforms.md](platforms.md#xbox-optional)), that the app was not deleted, and that it is the Application (client) ID and not the tenant or object ID. A registration for "this organization only" gives exactly this error. If it still fails, register a new app with the settings in platforms.md and use its ID and secret.
  
  NextGame stops with a message in Settings → Platforms when the ID is empty, not shaped like a GUID, or still a 1Password reference. It cannot see a well-formed but wrong ID or an app registered for one organization only; only Microsoft knows that.
- **Xbox:** you copied the secret's **Secret ID** instead of its **Value**; the redirect address does not match exactly; or `.env` was edited without recreating the containers.
- **PlayStation:** the npsso code lasts about 10 days. When it expires, sync fails with a clear message and the paste field reappears so you can reconnect without unlinking first.
- **Nintendo Switch:** the console must already be paired to the Nintendo Account through the official Parental Controls app, or there is nothing to sync.

## A platform says "reconnect needed", or the token key is lost

Your Xbox, PlayStation and Switch sign-ins are encrypted with a key kept in `~/.config/next-game/token-key` (see [commands.md](commands.md#sign-in-tokens-and-the-key)). "Reconnect needed" with a message about the encryption key means the app has no key that can read them: the file was deleted, the key was replaced, or a restored backup was made under another one.

1. Run `next-game key status`. It shows the key fingerprints the app sees and how many tokens are unreadable.
2. If you saved the key (a password manager is the place for it), add it as a new line at the bottom of the key file, restart with `next-game restart`, and the accounts work again.
3. If the key is gone for good, link each platform again in **Settings → Platforms**. Nothing else is lost: Steam, your library, ratings and chats are untouched.

**`next-game up` stops and says encrypted tokens exist but no key was found.** It refuses to create a new key over them by mistake. Put the key back, or start over with `next-game key new --force` (then link the accounts again).

**A restore says the backup "needs key" followed by eight characters.** The backup was made under a key that is not in your key file. The library is restored. Add that key to the file if you have it; otherwise link the accounts again.

**Linking a platform fails with a message about the token encryption key.** No usable key is configured, so the sign-in was not saved (it is never stored unencrypted). Run `next-game up`, which creates the key, and try again.

## A game's details stay grey or say "taking longer than usual"

A game's genres, play-time estimates and IGDB rating come from two websites, IGDB and HowLongToBeat. When one of them fails for a game (not "no match", which is a normal answer), the app tries again after 15 minutes, 1 hour, 4 hours and 12 hours, and gives up after the fifth failure, so nothing loads for ever. The game's detail view stops showing grey boxes after 20 seconds and says what is going on, with a **Try again** button.

To see every game that is stuck, and start one over from the terminal:

```bash
next-game data enrichment status
next-game data enrichment retry "Game name"
```

`status` shows how many times each lookup failed and the kind of the last error (for example `TimeoutError`). If the same kind appears for many games, the cause is usually outside the app: the site changed, or the app cannot reach it. A game that IGDB simply does not know (an unreleased or very small title) shows "no match" and is not retried by itself.

## Another device on the home network cannot open the app

See the troubleshooting table at the end of [lan-access.md](lan-access.md).

## Port already in use

If port 3000 is already taken, stop the conflicting program, or change the port in `docker-compose.yml` under the `frontend` service (`"3001:3000"` instead of `"3000:3000"`). If you change it, also update `NEXTAUTH_URL` in `.env`.

## Start over with an empty database

This deletes all your data. Use `next-game backup wipe`: it saves a backup first and asks you to type the database name. `docker compose down -v` does not delete the database, because its volume is external. Details and the other protections: [commands.md](commands.md#protecting-the-database).
