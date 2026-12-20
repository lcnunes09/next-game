# Troubleshooting

Start with `next-game status` (see [commands.md](commands.md)): it shows which
containers run, whether the backend is healthy and which code the running app
was built from. Logs: `next-game logs [service]`, or `docker compose logs backend`.

## The app is slow to start

The backend can take about two minutes to become healthy after `next-game up`,
because it loads the embedding model first. `next-game up` waits for it and, if the
backend is still unhealthy after 3 minutes, restarts it (at most twice) before
pointing you to the logs. The limits are `NG_HEALTH_TIMEOUT` and `NG_MAX_RESTARTS`
([commands.md](commands.md)).

## Can't sign in with Steam

- Make sure your Steam game details are **public** (at least temporarily).
- Check that `STEAM_API_KEY` is correct in `.env`. The login page names the exact problem.
- Check that `ALLOWED_STEAM_ID` is your own 17-digit SteamID64. Any other account is refused, and an empty value refuses everyone.
- **After editing `.env`, run `docker compose up -d --force-recreate`.** Compose bakes `env_file` values in when a container is created, so `docker compose restart` keeps using the old values.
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

- **Xbox:** you copied the secret's **Secret ID** instead of its **Value**; the redirect address does not match exactly; or `.env` was edited without recreating the containers.
- **PlayStation:** the npsso code lasts about 10 days. When it expires, sync fails with a clear message and the paste field reappears so you can reconnect without unlinking first.
- **Nintendo Switch:** the console must already be paired to the Nintendo Account through the official Parental Controls app, or there is nothing to sync.

## Another device on the home network cannot open the app

See the troubleshooting table at the end of [lan-access.md](lan-access.md).

## Port already in use

If port 3000 is already taken, stop the conflicting program, or change the port in `docker-compose.yml` under the `frontend` service (`"3001:3000"` instead of `"3000:3000"`). If you change it, also update `NEXTAUTH_URL` in `.env`.

## Start over with an empty database

This deletes all your data. Use `next-game wipe-db`: it saves a backup first and asks you to type the database name. `docker compose down -v` does not delete the database, because its volume is external. Details and the other protections: [commands.md](commands.md#protecting-the-database).
