# Spec: Secrets in 1Password, injected at runtime

> **Status**: `done` (Phase 1 and Phase 2 built and merged; Phase 2 confirmed in real use on 2026-12-21, see the note under Phase 2. A few optional follow-ups remain, listed in §5.)
> **Area**: `full-stack` (tooling: env files, Docker Compose, git hooks, agent guardrails)
> **Last updated**: 2026-12-21

---

## 1. Problem / motivation

Every real credential (Steam, IGDB, Xbox, `AUTH_SECRET`, `API_SECRET_KEY`)
lives in plaintext in the root `.env`. PR #266 stopped that file from being
committed, sent to the Docker builder, or read by Claude Code through the
obvious paths, but the file itself is still a plaintext copy of every secret
on disk, readable by any process or tool running as the user.

The secrets now live in a 1Password vault (already rotated). The repo should
treat 1Password as the only store: `.env` keeps non-secret config only, a
tracked `.env.tpl` maps each secret variable to an `op://` reference, and the
app is started through `op run` so the values exist only in the environment of
the processes that need them.

---

## 2. Requirements

### Must-have
- [ ] No secret value in any file in the working tree: `.env` holds only
      non-secret config.
- [ ] A tracked `.env.tpl` holding only `op://` references (no values), one per
      secret, each with the instructions for obtaining / rotating that
      credential (the instructions currently in `.env.example` are kept, not
      lost).
- [ ] `.env.example` describes the non-secret config only and points to
      `.env.tpl` for secrets.
- [ ] One command each to start the stack and the local dev servers through
      `op run`: Docker Compose, frontend dev, backend dev.
- [ ] `docker compose` services receive secrets from the `op run` environment,
      not from `env_file: .env`.
- [x] ~~The pre-push gate's E2E and a11y steps get `AUTH_SECRET` from `op run`~~
      — superseded: they use a throwaway secret generated per run
      (`specs/agent-push-workflow.md` Phase 1); no gate step sees a real secret.
- [ ] Unit/integration tests (Vitest, pytest) and CI keep working with no
      1Password access (they already use fakes / GitHub secrets).
- [ ] Agent guardrails cover every way an agent shell could call the CLI
      (see §3.3), in both the project and user-level Claude Code settings.
- [ ] Plain-language docs in README / AGENTS.md "Running the project".

### Nice-to-have
- [ ] A `scripts/check-env-plaintext.sh` that fails if `.env` contains any of
      the secret variable names (run in pre-commit).

### Out of scope
- 1Password service accounts / Connect server (CI keeps GitHub secrets).
- Docker secrets (`/run/secrets` files) — would need app code to read files
  instead of env vars.
- Encrypting Docker's own container state (see §3.4).
- Rotation automation.

---

## 3. Architectural considerations

### 3.1 Decisions

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Injection | `op run --env-file=.env.tpl -- <cmd>` | `op inject -i .env.tpl -o .env` | A | B writes a plaintext `.env` again, undoing the goal. A keeps values in the child process environment only, and masks them in its stdout. |
| How Compose gets secrets | Keep `env_file: .env` | `environment:` entries interpolated from the shell, e.g. `STEAM_API_KEY: ${STEAM_API_KEY:-}` | B | `op run` sets env vars, it does not fill `.env`. `environment:` overrides `env_file:`, so non-secret config can stay in `.env`. The frontend service already works this way. |
| Missing-secret behaviour in Compose | `${VAR:?msg}` | `${VAR:-}` | B (see open question 2) | `:?` aborts *every* compose command (`ps`, `logs`, `down`) when run outside `op run`. With `:-` those keep working, and `up` without `op` fails at backend startup with the pydantic "field required" error. |
| Where rotation instructions live | `.env.example` | `.env.tpl`, beside each reference | B | The instructions belong next to the secret they describe; `.env.example` now only covers config. |
| Wrapper | Raw `op run …` in docs | npm scripts at the repo root (`up`, `dev:frontend`, `dev:backend`) | B | One spelling, so the template path and flags never drift. |
| Pre-push scope | Wrap the whole gate in `op run` | Wrap only E2E + a11y | B | Lint, Vitest, pytest need no secrets; least exposure. |

### 3.2 File layout after this spec

```
.env.example   tracked   non-secret config template (copy to .env)
.env           ignored   non-secret config, per machine
.env.tpl       tracked   op:// references + how to obtain/rotate each secret
```

Secret variables moved to `.env.tpl`:
`STEAM_API_KEY`, `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET`, `XBOX_CLIENT_ID`,
`XBOX_CLIENT_SECRET`, `AUTH_SECRET`, `API_SECRET_KEY`.

Reference shape: `op://<vault>/<item>/<field>` — names per open question 1.

`.gitignore` and `.dockerignore` gain `!.env.tpl`. It holds no values, so
shipping it into a build context is harmless, but the frontend image does not
need it — `.dockerignore` keeps excluding it.

### 3.3 Can an agent read the vault?

Claude Code deny rules already exist in both `~/.claude/settings.json` and
`.claude/settings.json`: `op read*`, `op item get*`, `op run*`, `op inject*`.
They are a guardrail, not a boundary. Known gaps:

- Other subcommands that print values: `op item list --format json` with
  `--fields`, `op document get`, `op plugin run`, `op signin --raw`.
- Other spellings: `/usr/bin/op …`, `op.exe …` (WSL), `bash -c "op …"`,
  `env X=1 op …`.
- Indirection: an npm script or the pre-push hook that calls `op run`.
- Agents other than Claude Code (Cursor, Codex, …) do not read these files.

Phase 1 widens the rules to `Bash(op *)`, `Bash(*/op *)`, `Bash(op.exe *)`,
`Bash(*op.exe *)` in both settings files. Wrapped calls (`bash -c "op …"`)
cannot be matched without also blocking unrelated commands that contain the
word "op", so they stay a known gap, covered by the boundary below.

**The real boundary is 1Password's desktop-app authorization.** With
"Integrate with 1Password CLI" on, every new `op` session pops a system
authentication prompt that only you can approve. An agent that reaches `op` by
any route still triggers that prompt. Rules for you:

- Never approve a 1Password prompt you did not cause (e.g. one that appears
  while an agent is working and you did not ask it to start the app).
- Never export `OP_SERVICE_ACCOUNT_TOKEN` or an `OP_SESSION_*` token in your
  shell profile — either skips the prompt for every process.
- Keep the app's vault separate from `Private` so a mistaken approval exposes
  only this project.

Agents may still *start* the app through the npm wrappers (Phase 2) — you
approve the prompt. `op run` masks secret values in the child's stdout/stderr.

### 3.4 What "only exist while the process runs" means here

- **Local dev servers** (`npm run dev:*`): true — the values live in the dev
  server's environment and vanish when it exits.
- **Docker Compose**: the values are passed to the containers and stored in
  Docker's container config (`/var/lib/docker/…`, root-only, visible through
  `docker inspect`) until the containers are removed. `restart: unless-stopped`
  restarts them with the same values without asking 1Password again.
  `docker compose down` removes them. This is accepted; it is not in the repo,
  not in a build context, and not readable without Docker/root access.

---

## 4. Implementation plan

### Phase 1 — Agent guardrails

**Goal**: close the `op` deny-rule gaps in §3.3.

**Changes**:
- `.claude/settings.json` — widen `op` deny patterns.
- `~/.claude/settings.json` — same (user file, outside the repo; applied
  locally, noted in the PR).
- `AGENTS.md` — a "Secrets" bullet in "What not to do": agents never run `op`
  directly and never approve-by-proxy; starting the app goes through the npm
  wrappers.
- `AGENTS.md` — "Before opening a PR" / pre-push sections: agents do not run
  `git push`; they give the owner the exact command to copy and run from a
  signed-in terminal (the pre-push E2E step needs `op`).

**Test plan**:
- Manual: in a Claude Code session, `op whoami`, `/usr/bin/op vault list`,
  `bash -c "op read x"` are each refused by the permission layer.

### Phase 2 — `.env.tpl`, Compose interpolation, `op run` wrappers

> **Built 2026-12-21.** What shipped differs from the plan below in these ways
> (the plan is kept for the reasons it records):
>
> - **1Password is optional.** Not everyone has it, so the plain `.env` path is
>   unchanged and stays the default. `next-game secrets on|off|status` saves the
>   choice in `~/.config/next-game/secrets`; when on, the commands that create the
>   app's containers run through `op run --env-file=.env.tpl --`. `status`,
>   `logs`, `down`, `restart`, backups and restores never call `op`. With the
>   setting on and `op` or `.env.tpl` missing, or the sign-in refused, the command
>   stops; it never falls back to `.env`.
> - **The wrappers are `next-game` commands**, not `npm run up`: `next-game up`
>   already existed. The two dev servers are `next-game dev frontend|backend`
>   (also `npm run dev:frontend|dev:backend`), and `dev` runs only those two,
>   never an arbitrary command, so it cannot be used to print the environment.
> - **`.env.example` keeps every variable** (secrets included), because it is the
>   template for the plain path. It gains a pointer to `.env.tpl`.
> - **`TOKEN_ENCRYPTION_KEY`** is also a secret that can come from 1Password. Its
>   line in `.env.tpl` is commented out (the key is optional, and `op run` fails on
>   a reference to a field that does not exist). Uncommented, it wins over `.env`
>   and the key file; `key status` shows its fingerprint (worked out inside
>   `op run`, never printed) and `key show|saved|new|rotate|prune` refuse.
> - **Compose** gets the secrets through an `x-backend-secrets` block (inside
>   `x-backend-env`, so backend, celery, celery-sync and celery-beat share it) and
>   the frontend's three, all written `${VAR:-}`. The shell's value (from `op run`)
>   wins over `.env`'s, and `.env` still works when the shell has none.
> - **Confirmed against a real account (2026-12-21).** The automated tests use a
>   fake `op` that only knows `op run`. The owner then ran `next-game secrets on`
>   and `next-game up` with a real 1Password account: the app started healthy and
>   `next-game status` showed `Secrets: 1Password`.

**Goal**: secrets come only from 1Password at runtime.

**Changes**:
- `.env.tpl` (new, tracked) — `op://` references with obtain/rotate
  instructions per secret (Steam key page, Twitch console, Azure app
  registration incl. "copy the Value, not the Secret ID", `openssl rand -hex 32`
  for the two generated secrets, and that after `API_SECRET_KEY` rotation
  `next-game up` must be run so frontend and backend both pick it up).
- `.env.example` — non-secret config only, pointer to `.env.tpl`.
- `.gitignore` / `.dockerignore` — `!.env.tpl` (git); keep it out of Docker.
- `docker-compose.yml` — `x-backend-secrets` anchor with `${VAR:-}` entries,
  merged into backend, celery, celery-sync, celery-beat `environment:`;
  frontend's existing `${AUTH_SECRET}` etc. become `${…:-}`.
- `package.json` (root) — `up`, `dev:frontend`, `dev:backend` scripts:
  `op run --env-file=.env.tpl -- …`.
- `scripts/pre-push-gate.sh` — E2E + a11y run under
  `op run --env-file=.env.tpl --`; if `op` is missing, the gate fails with the
  setup hint (same as today when the app is not running).
- `frontend/playwright.config.ts` — comment updated: `AUTH_SECRET` comes from
  the environment (dotenv already does not override existing vars).
- README + AGENTS.md "Running the project" / "Environment variables".
- README "1Password sign-in" section: one-time `op account add` (sign-in
  address, email, Secret Key, password); per session `eval $(op signin)` in
  your own terminal only; sessions expire after 30 min idle / 12 h max; which
  commands need a session (`npm run up`, `dev:*`, `git push`) and which do not
  (`docker compose ps/logs/down`, tests). Desktop-app (Windows Hello)
  integration is deliberately not used: it turns an agent's `op` call into a
  one-tap approval instead of a password the agent cannot supply.
- You (manually, since agents cannot open `.env`): delete the seven secret
  lines from your local `.env`.

**Test plan**:
- `git check-ignore .env.tpl` matches nothing; `.env` still ignored.
- `gitleaks dir .` over the working tree: clean.
- `npm run up` → one 1Password prompt → all services healthy; sign in works;
  sync hits Steam.
- `docker compose ps` / `logs` work in a plain shell.
- Plain `docker compose up -d` (no `op`) after removing the secret lines: the
  backend fails fast with the missing-field error, nothing silently runs with
  empty keys.
- `npm run pre-push` with the app running: green; Vitest and pytest steps run
  with no `op` prompt.
- CI fast suite: green, unchanged.

---

## 5. Open questions

- [x] 1. References are `op://NextGame/env/<VARIABLE_NAME>` for all seven.
- [x] 2. Compose missing-secret behaviour: `${VAR:-}`. Failing at startup
      when not run through `op` is expected.
- [x] 3. Xbox credentials are in the vault; all seven references go in
      `.env.tpl`.
- [x] 4. `op whoami` works from a WSL shell.
- [x] 5. Agent-access check (§3.3) — passed: a fresh shell with an empty
      environment is not signed in.
- [x] 6. Agents and the pre-push gate. E2E needs `AUTH_SECRET`, so a push from
      an agent's shell (never signed in) fails the gate. Decision: agents
      never run `git push`; they print the exact push command and the owner
      runs it from a signed-in terminal. Phase 1 adds this rule to AGENTS.md.

### Optional follow-ups (not blocking "done")

- [ ] Add `scripts/check-env-plaintext.sh` (the nice-to-have in §2), run in
      pre-commit, to fail when `.env` holds a secret variable name. It only
      makes sense for owners who have switched to 1Password, since the plain
      path keeps secrets in `.env` by design.
- [ ] Owner's manual step: once happy with 1Password, delete the secret lines
      from the local `.env`.
- [ ] Remaining Phase 2 test-plan checks not yet recorded as run: a
      `gitleaks dir .` pass, and a plain `docker compose up -d` without `op`
      failing fast on the missing field.
- [ ] The must-have checkboxes in §2 describe the original always-on plan;
      the shipped opt-in design meets them only when `secrets on` is set.
      Tick or reword them if this spec is ever revisited.

### Running app: the remaining exposure

The vault is safe at rest, but once the app is running, its secrets sit in
process and container environments readable by any process running as you:
`docker compose exec backend printenv`, `docker exec … env`, and
`/proc/<pid>/environ` of a dev server. Phase 1 adds deny rules for these
(`Bash(docker exec*)`, `Bash(docker compose exec*)`, `Read(/proc/**)`,
`Bash(*/proc/*/environ*)`); like the `op` rules, they are a guardrail. A hard
boundary for a running app needs the agent to run as another OS user or inside
Claude Code's sandbox, which is out of scope here.

### Agent-access check

The deny rules are a guardrail; the requirement "no agent can read the
vault" holds only if `op` in a process that did not go through your sign-in
cannot authenticate on its own. Findings so far from inside a Claude Code
session: no `OP_*` variables in the agent's environment, no 1Password desktop
app on the Linux side, an `op-daemon.sock` session cache in
`/run/user/1000/`, and Claude Code's auto-mode classifier refused an
`op whoami` call. The decisive test is run by you, not an agent:

```bash
# In a NEW terminal where you have not signed in — simulates a fresh agent shell
env -i HOME="$HOME" PATH="$PATH" op whoami
```

- "not currently signed in" / an auth prompt you can deny → pass.
- Prints your account with no prompt → fail: any process running as your
  user can read the vault, and the fix (desktop-app integration with
  per-session approval, or shorter session lifetime) becomes Phase 1 scope.

Also: never start VS Code or an agent from a terminal where
`eval $(op signin)` ran — the `OP_SESSION_*` token is inherited by every
child process.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-11-10 | Initial draft (follows PR #266, the git/Docker/CI half of secret hardening) | Claude |
| 2026-11-10 | Resolved open questions 2–4; added agent-access check as a merge gate | Claude |
| 2026-11-10 | References confirmed; agent-access check passed; added running-app exposure and the agent/pre-push question | Claude |
| 2026-11-10 | Closed question 6: agents hand over the push command instead of pushing | Claude |
| 2026-12-11 | The pre-push gate no longer needs `op run` for E2E/a11y: Playwright starts its own app with throwaway secrets (see `specs/agent-push-workflow.md` Phase 1). The `op run` wrapping of those steps in Phase 2 is dropped. | Claude |
| 2026-12-21 | Phase 2 built as an opt-in (`next-game secrets`, `next-game dev`, `.env.tpl`, Compose `${VAR:-}` passthrough); `TOKEN_ENCRYPTION_KEY` can come from 1Password | Claude |
| 2026-12-21 | Phase 2 confirmed working with a real 1Password account; spec marked done, leftovers listed as optional follow-ups | Claude |
| 2026-12-29 | `next-game rebuild` (`frontend`, `backend`, `all`) now also passes `signin` to `preflight_secrets`, matching `next-game update` | Antigravity |
| 2026-12-29 | Every command calling `preflight_secrets` / `with_secrets` now attempts interactive `op signin` automatically when `secrets on` and expired | Antigravity |
