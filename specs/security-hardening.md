# Spec: Security hardening and cloud readiness

> **Status**: `evolving` — Phase 1 done (#283, owner sign-in confirmed 2026-12-19); Phases 2–3 open until the cloud target is chosen
> **Area**: `full-stack` (auth, proxy, Docker Compose, containers)
> **Last updated**: 2026-12-20

---

## 1. Problem / motivation

The app is about to be signed into for the first time and, soon after,
deployed to a cloud host. A read-through of the sign-in flow and the
Compose file found gaps that are harmless on a firewalled laptop and
unacceptable on a public host:

- Postgres (5432, password `nextgame`), Redis (6379, no auth) and the
  backend (8000) are published on every host interface.
- Anyone with a Steam account can sign in. `current_user` creates the account
  row on first contact, so the "single-user" app is open registration.
- The post-login library sync posts to `/api/library/{steamId}/sync`, a route
  that does not exist (the backend route is `POST /api/library/sync` and needs
  the identity headers). The error is swallowed by `.catch(() => {})`, so the
  first sync after sign-in appears to do nothing.
- The Steam callback calls Steam with no timeout and logs the player's display
  name and Steam ID on every sign-in.
- Containers run as root, there are no security headers, and nothing limits
  sign-in attempts.

This spec closes the local-exposure gaps before the first sign-in (Phase 1)
and lays out the remaining work needed for a cloud deployment (Phases 2–3).
It does not choose a cloud provider.

---

## 2. Requirements

### Must-have (Phase 1 — before first sign-in)
- [x] Postgres, Redis, Ollama and the backend are reachable only from the
      host's loopback interface in the default Compose file.
- [x] Only the configured Steam account can sign in; any other Steam account
      is rejected at the callback, before a session or a database row exists.
- [x] The post-login library sync actually starts, and a failure is logged
      rather than swallowed.
- [x] Steam calls in the callback have a timeout; the callback logs outcomes,
      not the player's name or Steam ID.

### Must-have (Phase 2 — before any cloud deployment)
- [ ] Containers run as a non-root user.
- [ ] Postgres and Redis credentials come from the environment, not from
      values committed in `docker-compose.yml`; Redis requires a password.
- [ ] The session cookie's `Secure` flag is driven by the public URL's scheme,
      not by `NODE_ENV`.
- [ ] Security response headers (CSP, `X-Content-Type-Options`,
      `Referrer-Policy`, `frame-ancestors`/`X-Frame-Options`, HSTS when HTTPS).
- [ ] Rate limiting on `/api/auth/steam/*`.
- [ ] A production Compose override that publishes no ports except the
      frontend, behind TLS termination.

### Nice-to-have
- [ ] JWT carries `iss` and `aud` and the verifier checks them.
- [ ] Session revocation (logout invalidates the token server-side).
- [ ] Optional lower-VRAM Ollama mode: make the 10-minute warm-up and
      `OLLAMA_KEEP_ALIVE` configurable so the model can unload while gaming.
- [ ] Pin base images and dependency versions by digest/lockfile review.

### Out of scope
- Choosing the cloud provider, managed Postgres/Redis, or CI/CD for deploys.
- Multi-user support (the app stays single-user by design).
- Secret storage; see `specs/secrets-1password.md`, which owns where secret
  values live. This spec only covers how the app consumes them.
- Encrypting the stored platform sign-in tokens; see
  `specs/token-encryption.md`, which is built.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Restrict sign-in | Allowlist of one Steam ID in config | Block new `users` rows in the backend | A | Fails before a session exists; one non-secret env var, `ALLOWED_STEAM_ID`. Backend stays unchanged. |
| Local port exposure | Remove `ports:` entirely | Bind to `127.0.0.1:` | B | Hybrid dev mode (`docs/development.md`) and the Xbox redirect to `localhost:8000` need host access. |
| Post-login sync | Fix the URL in the callback | Have the client trigger sync after landing on `/library` | A | Smallest change; keeps sync server-initiated. Needs the identity headers the proxy already sets. |
| Cookie `Secure` | `NODE_ENV === "production"` | Derive from `NEXTAUTH_URL` scheme | B | The Docker image is always `production`, so plain-http localhost gets a `Secure` cookie today; a cloud deploy behind TLS needs it set. |
| Callback logging | Keep verbose logs | Log outcome codes only | B | Display name and Steam ID are personal data and end up in log aggregators in the cloud. |

Constraints:
- Phase 1 must not change the database schema or the ML pipeline.
- The allowlist value is not a secret; it belongs in `.env` /
  `.env.example`, not in `.env.tpl`.
- If `ALLOWED_STEAM_ID` is unset the callback must refuse every sign-in
  (fail closed), with a login-page message naming the variable.

---

## 4. Implementation plan

### Phase 1 — Local exposure and sign-in correctness

**Status**: done (#283). The unit tests pass. Manual checks, 2026-12-19:

- Verified: with `ALLOWED_STEAM_ID` set in `.env`, the owner's Steam
  sign-in succeeds.
- Not repeated: the sync-started check on first load. The owner was
  already signed in, so the first-sign-in path could not be exercised again.
- Not tested: that the loopback-bound ports refuse connections from another
  device on the LAN.

The owner accepted the two unchecked items and closed the phase. They are
recorded here as unverified, not as passed.

**Goal**: nothing is reachable off-machine, only the owner can sign in, and
the first sync starts.

**Changes**:
- `docker-compose.yml` — publish postgres, redis, ollama and backend ports as
  `127.0.0.1:<host>:<container>`; frontend was left on `3000` on all
  interfaces; since 2026-12-20 it is loopback too unless `next-game lan on` is set.
- `frontend/app/api/auth/steam/callback/route.ts`
  - reject any Steam ID other than `ALLOWED_STEAM_ID` with
    `/login?error=not_allowed`;
  - call the real sync route with the identity headers
    (`X-NextGame-Platform`, `X-NextGame-Platform-User-Id`) and log a non-2xx
    or network failure;
  - add `AbortSignal.timeout` to both Steam fetches;
  - remove display-name and Steam-ID logging.
- `frontend/app/login/` (or the login page component) — message for
  `not_allowed` and for a missing `ALLOWED_STEAM_ID`.
- `.env.example` — document `ALLOWED_STEAM_ID` (find it at steamid.io).
- `docker-compose.yml` frontend service — pass `ALLOWED_STEAM_ID` through.

**Test plan**:
- Unit (Vitest, msw): callback rejects a valid OpenID response for a
  different Steam ID; rejects everything when `ALLOWED_STEAM_ID` is unset;
  calls `POST {BACKEND_URL}/api/library/sync` with both identity headers and
  the bearer token; logs a failure instead of swallowing it; times out a hung
  Steam call and redirects with `steam_unavailable`.
- Manual: `ss -ltn` (or `docker compose ps`) shows 5432/6379/8000/11435
  bound to `127.0.0.1`; from another device on the LAN the ports refuse
  connections; sign in as the allowed account lands on `/library` and
  `sync-status` shows a run.

### Phase 2 — Cloud-ready containers and config

**Scope note**: written for a single-user deployment. If the app is released to other users, the audit in `specs/multi-user.md` Phase 0 comes first and may change this phase (inference, sign-in gate, database).

**Goal**: the images and Compose files are safe to run on a public host.

**Changes** (to be refined once the provider is chosen):
- `backend/Dockerfile`, `frontend/Dockerfile` — create and switch to a
  non-root user; the `./backend` bind mount stays dev-only.
- `docker-compose.yml` — Postgres and Redis credentials via variables; Redis
  `--requirepass`; `REDIS_URL`/`CELERY_REDIS_URL`/`DATABASE_URL` built from
  them.
- `docker-compose.prod.yml` (new) — no published ports except the frontend,
  no source bind mounts, no `--reload`.
- `frontend/lib/auth.ts` — `secure` from the `NEXTAUTH_URL` scheme.
- `frontend/next.config.*` — security headers.
- `frontend/proxy.ts` or a small module — rate limit on `/api/auth/steam/*`.
- `docker-compose.prod.yml` — no `ollama` service; `OLLAMA_BASE_URL` points at the
  tunnel address of the home machine, and the Ollama port is never exposed publicly.

**Test plan**: unit tests for the cookie flag and header config; integration
test for the rate limiter; manual `docker compose -f … -f docker-compose.prod.yml config`
shows no unexpected `ports`.

### Phase 3 — Session hardening and operability (nice-to-haves)

JWT `iss`/`aud`, revocation, configurable Ollama warm-up, image pinning.
Scoped when Phase 2 is merged.

---

## 5. Open questions

- [ ] 1. Which cloud target? **Proposed, awaiting confirmation**: a single VM
      running the existing Compose stack. It keeps the entrypoint migrations,
      Celery and Postgres/Redis as they are; managed containers would split
      them into services and a managed database for a single-user app, with no
      scale to gain.
- [x] 2. Ollama stays on the owner's home machine; the cloud backend reaches it
      through a private tunnel (for example Tailscale) via `OLLAMA_BASE_URL`.
      The library and taste data never leave the owner's devices. The
      assistant, explanations and mood search are unavailable while the home
      machine is off; `_resolve_model()` already returns a graceful error string
      instead of raising, and the UI must show that as "assistant offline".
- [x] 3. Is the frontend on `0.0.0.0:3000` acceptable locally, or should it
      also be loopback-only until a reverse proxy exists? **Answered
      2026-12-20**: loopback by default. `next-game lan on <address>` opts the
      frontend (and only the frontend) in for a home network; see
      `docs/lan-access.md`. The session cookie's `Secure` flag now follows the
      `NEXTAUTH_URL` scheme, so sign-in works over plain http on the LAN.
- [ ] 4. Does the Xbox/Nintendo link flow need anything from this spec (the
      Xbox OAuth redirect points at `localhost:8000`)?
- [ ] 5. Overlap with `specs/secrets-1password.md` Phase 2 (Compose
      `environment:` interpolation) — sequence the two so they do not both
      rewrite the same Compose blocks.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-11 | Initial draft from a read-through of the sign-in flow, Compose file and Celery schedule | Claude |
| 2026-12-12 | Phase 2 scope note: a multi-user release (`specs/multi-user.md`) may change it | Claude |
| 2026-12-12 | Open question 2 answered: Ollama stays at home behind a private tunnel; question 1 proposed as a single VM with Compose, awaiting confirmation. Phase 2 notes the production Compose file has no `ollama` service | Claude |
| 2026-12-12 | Phase 1 merged (#283). Unit-tested; the manual verification (loopback ports, allowed sign-in lands on `/library`, sync run appears) is still the owner's. Status set to `evolving`; Phases 2–3 wait on open question 1 | Claude |
| 2026-12-11 | Phase 1 implemented (allowlist, sync route fix, Steam timeouts, log hygiene, loopback ports); frontend login page messages for `not_allowed` / `allowlist_missing` | Claude |
| 2026-12-20 | Phase 1 marked done. Owner sign-in with `ALLOWED_STEAM_ID` confirmed on 2026-12-19; the first-load sync check (not repeatable once signed in) and the LAN port check (not run) remain unverified and were accepted by the owner | Claude |
| 2026-12-20 | Question 3 answered: frontend binds loopback by default; opt-in LAN access via `next-game lan`; cookie `Secure` derived from `NEXTAUTH_URL` (part of Phase 2) | Claude |
