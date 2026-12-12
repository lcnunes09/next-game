# Spec: Agent push workflow and CI minute budget

> **Status**: `done` — Phases 1–3 shipped and `main` is protected by a ruleset; open follow-ups are listed in section 5
> **Area**: `full-stack` (git hooks, Playwright config, GitHub Actions, agent permissions)
> **Last updated**: 2026-12-12

---

## 1. Problem / motivation

Agents cannot push today. `.claude/settings.json` denies `git push*` and
`AGENTS.md` tells agents to hand the owner a command instead. The reason is
the pre-push gate: its E2E and accessibility steps read the real `AUTH_SECRET`
from the root `.env` (via `playwright.config.ts`) to forge a session cookie for
an already-running dev server, and agent shells must never hold real secrets
(`specs/secrets-1password.md`). The owner therefore pushes by hand and the
agent cannot open a PR.

Separately, the repository is private, so Actions minutes are a budget. Every
PR push runs four jobs that each pay checkout, setup and install (billed per
job, rounded up to the minute) at roughly 4–7 minutes of wall time; docs-only
and draft PRs run the same jobs; the secret scan does a full-history checkout
on every PR push and again on every push to `main`; and Dependabot's own
update runs and its PRs (three workflows each) add to the total.

Findings that shape the design (checked in the repo):

- E2E and accessibility do **not** need a real backend. Full CI starts only
  Next.js with `BACKEND_URL` pointing at nothing; `layout.spec.ts` mocks
  `/api/proxy/**` and `accessibility.spec.ts` renders against unreachable-
  backend states.
- The only secret they need is `AUTH_SECRET`, and only so that the test cookie
  and the server agree on a value. Any random value works.

This spec makes the gate runnable by an agent with no secrets, lets agents push
feature branches under a narrow permission, moves the real enforcement to the
server, and trims CI minutes.

---

## 2. Requirements

### Must-have
- [x] The pre-push gate (lint, unit, backend, E2E, a11y) runs to completion in
      a shell with no `.env`, no 1Password session and no server started
      beforehand.
- [x] E2E and a11y start their own app on a dedicated port with a per-run
      random `AUTH_SECRET`/`API_SECRET_KEY`, and cannot reach a real backend.
- [x] Agents may push `feat/*`, `fix/*`, `docs/*`, `chore/*`, `claude/*` branches and
      nothing else: no force push, no push naming `main`, no `--no-verify`,
      no `HUSKY=0`, no hook-path overrides, no edits to the hook, the gate
      script or the Claude settings files.
- [x] `main` is protected on GitHub by a ruleset: PR required, the three fast checks
      required (`Frontend — Lint, Unit & Integration`, `Backend — Unit & Integration
      (pytest)`, `gitleaks`), deletions and force pushes blocked, empty bypass list.
      The ruleset requires 0 approvals; see open question 6.
- [ ] The Fast suite and secret scan cost materially fewer billable minutes
      per PR (see Phase 2 for the measures; target at least halving). Implemented,
      not measured; the repository is now public, so minutes are no longer billed
      (see open question 1).
- [x] `AGENTS.md`, `specs/secrets-1password.md` and `docs/` reflect the new
      rules (agents push; the secrets spec no longer needs `op run` for E2E).

### Nice-to-have
- [ ] A Claude Code `PreToolUse` hook that runs the gate itself before any
      `git push` and blocks on failure.
- [ ] A `run-full` PR label that triggers the Full suite.

### Out of scope
- Moving E2E/a11y into required CI checks (a deliberate cost trade-off; the
  local gate is their enforcement).
- Any change to where real secrets live (`specs/secrets-1password.md`).
- Seeded real-backend E2E (`E2E_ENABLED=1`); it stays a manual, owner-run mode.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Where E2E gets `AUTH_SECRET` | Real secret from `.env` / `op run` | Random value generated per run, passed to both the Playwright process and its own web server | B | The secret only has to match between the test cookie and the server; a real one adds exposure and the agent block. |
| E2E server | Reuse whatever runs on :3000 | Playwright starts its own on a dedicated port (3100), `reuseExistingServer: false` | B | The Docker frontend occupies :3000, and a reused server would hold a different secret. |
| Backend during E2E | Real backend | None (`BACKEND_URL` to an unused port) | B | Matches what Full CI does today; tests that hit an accidental real backend would fail closed. |
| Enforcing the gate | Client-side hook only | Hook plus GitHub branch protection plus required checks | Both | Hooks can always be skipped; the server cannot. |
| Agent push permission | Blanket allow | Narrow allow list plus explicit bypass denies | Narrow | Pattern rules are a guardrail, not a boundary (as the secrets spec notes); server protection is the boundary. |
| E2E in CI | Required on every PR | Local gate + manual Full suite | Local | Minutes; accepted trade-off. |
| Secret scan scope | Full history, PR and push to `main` | Commits in the PR only, PR event only | PR only | A merge adds no commit the PR scan has not seen; the pre-commit hook already scans locally. |

Constraints:
- No real secret may appear in the gate's environment or logs.
- The gate must still run as it does today for the owner (no regression in
  what is tested).
- Branch protection is a GitHub setting; an agent must not change it.

---

## 4. Implementation plan

### Phase 1 — Secret-free local gate

**Goal**: any shell, including an agent's, can run the full gate.

**Changes**:
- `frontend/vitest.config.ts` — stop loading the root `.env`; fixed
  `BASE_URL`/`BACKEND_URL` defaults (the unit suite needs no secret).
- `frontend/playwright.config.ts` — stop loading the root `.env`; generate
  `AUTH_SECRET` and `API_SECRET_KEY` once per run (random hex) when not
  provided; start the app on port 3100 with those values and
  `BACKEND_URL=http://127.0.0.1:9`; `reuseExistingServer: false` in gate mode.
- `frontend/tests/e2e/helpers/auth.ts`, `global-setup.ts` — read the generated
  secret; drop the ".env" wording.
- `scripts/pre-push-gate.sh` — default `BASE_URL` to the dedicated port; remove
  the "start the app first" instructions.
- `AGENTS.md`, `docs/testing.md` — update the E2E instructions.
- `specs/secrets-1password.md` — amend the pre-push requirement (E2E/a11y no
  longer need `op run`) and add a change-log line.

**Test plan**:
- Unit: the secret helper returns a 32+ char value, is stable within a run and
  differs between runs; a config test asserts no `dotenv` load of the root
  `.env`.
- Manual: run `npm run pre-push` from a shell with no `.env` readable and the
  Docker stack running on :3000; it passes and does not touch :3000.

### Phase 2 — CI minute reduction

**Goal**: cut billable minutes per PR by at least half.

**Changes**:
- `.github/workflows/test.yml`
  - merge `frontend-lint` and `frontend-unit` into one job (one `npm ci`);
  - `paths-ignore` for `docs/**`, `specs/**`, `**/*.md`; path filters so
    backend-only changes skip frontend jobs and the reverse;
  - skip draft PRs (`github.event.pull_request.draft == false`);
  - keep `concurrency` with `cancel-in-progress`.
- `.github/workflows/secret-scan.yml` — PR event only; scan only the PR's
  commits instead of full history; add `concurrency`.
- `.github/workflows/test-full.yml` — cache the Playwright browsers; keep
  `workflow_dispatch`; optional `run-full` label trigger.
- `.github/dependabot.yml` — `monthly`, grouped minor/patch updates, lower the
  open-PR limit.
- `.github/workflows/dependabot-lock-sync.yml` — unchanged unless the new path
  filters require it.

**Test plan**:
- Record billable minutes for three representative PRs (code, docs-only,
  backend-only) before and after, from the Actions run timings.
- A docs-only PR triggers no test jobs; a draft PR triggers none until ready.

**As implemented** (Phase 2):
- `test.yml`: a one-minute `changes` job reads the PR's file list from the API
  (no checkout) and decides which of the two real jobs run. Skipped jobs count
  as passing for branch protection, which is why filtering is done per job and
  not with a workflow-level `paths-ignore` (that would leave required checks
  pending forever). Drafts skip everything; `ready_for_review` triggers the run.
  `frontend-lint`, `frontend-unit` and `frontend-env-scope` became one job.
  The real `AUTH_SECRET`/`API_SECRET_KEY` GitHub secrets are no longer passed to
  the Fast suite; neither suite reads them.
- `secret-scan.yml`: PR event scans only `base..head`; the push-to-`main`
  trigger is replaced by a weekly full-history scan and `workflow_dispatch`.
  Drafts are still scanned (a pushed secret is exposed either way).
- `test-full.yml`: Playwright browser cache. The `run-full` label trigger is
  left for later.
- `dependabot.yml`: monthly, grouped minor/patch updates, limit 3.
- Required-check job names for Phase 3 branch protection:
  `Frontend — Lint, Unit & Integration`, `Backend — Unit & Integration (pytest)`,
  `gitleaks`.
- Measuring the saving needs real PR runs; the first three PRs after merge are
  the before/after sample.

### Phase 3 — Agent push permission and server-side enforcement

**Goal**: agents can push a feature branch and open a PR; nothing reaches `main`
without CI and the owner.

**Changes**:
- `.claude/settings.json` — replace `Bash(git push*)` with an allow for
  `git push -u origin <prefix>/*` and `git push origin <prefix>/*`, plus denies
  for `--no-verify`, `--force`, `-f`, `+<ref>`, any `main`/`master` target,
  `HUSKY=0`, `core.hooksPath`, `git config` on hook settings, and edits to
  `.husky/**`, `scripts/pre-push-gate.sh`, `.claude/settings*.json`.
- `AGENTS.md` — "Before opening a PR" and "What not to do": agents push
  feature branches after the gate passes and open the PR with the template.
- Owner, in GitHub settings (documented in `docs/`, not done by an agent):
  protect `main` — require a PR, require the Fast suite and the secret scan,
  block force pushes, include administrators.
- Optional: a `PreToolUse` hook script that runs `npm run pre-push` before any
  `git push` and blocks the call on failure.

**Test plan**:
- Manual in a Claude Code session: an allowed push of a `feat/*` branch
  succeeds and the hook runs; `git push --force`, `git push origin main`,
  `git push --no-verify` and `HUSKY=0 git push` are each refused.
- Manual on GitHub: a direct push to `main` is rejected; a PR cannot merge
  with a failing required check.

---

## 5. Open questions

- [x] 1. Billing allowance: moot. While the repository was private an unpaid-billing
      failure blocked every job; the owner made it public, which removed the limit.
      Phase 2 stays (it also shortens feedback), but its savings are no longer
      measured against a budget.
- [x] 2. Add a reviewer: a reviewer agent plus required checks, not zero-review.
- [x] 3. Confirmed as a separate spec: `accessibility.spec.ts` currently audits error/empty states because
      nothing is mocked. Should the main pages get fixture data so the audit
      covers populated states (a separate spec)?
- [ ] 4. Does anything still need the `E2E_ENABLED=1` seeded-backend mode, and
      who runs it?
- [ ] 6. The ruleset requires 0 approvals, while question 2 settled on a reviewer.
      Either require 1 approval (and name the reviewer agent) or record that the
      required checks are the review.
- [x] 5. Branch prefixes agents may push: `feat/`, `fix/`, `docs/`, `chore/`,
      `claude/` (confirmed by the owner).

---

## 5a. Lessons from rollout

- Claude Code permissions are read per checked-out branch. The push allow list
  only applies while the branch that carries it is checked out, so pushing another
  branch means switching to that branch first and running `git push` as its own
  command (a chained command does not match the rule).
- When renaming a required CI job, keep the old check reporting while introducing
  the replacement. Once the new check passes, have the owner switch the ruleset;
  remove the old check in a follow-up PR. For deletion without replacement, have
  the owner remove the requirement before merging the deletion.
- Retargeting a stacked PR to `main` after its base merged does not trigger
  `pull_request` workflows (the `edited` type is not listed). Merge `main` into
  the branch to start checks, or add `edited` to `types`.
- Dependabot refuses `@dependabot rebase` on a PR the lock-sync workflow has pushed
  to; use `@dependabot recreate`.
- `npm run lint` is ESLint only and CI does not run `npm run typecheck`, so type
  errors in test files go unnoticed.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-12 | Status set to `done`: all three phases merged (#281–#284), `main` protected by a ruleset with three required checks. Recorded rollout lessons, the public-repository change and open questions 1 and 6 | Claude |
| 2026-12-11 | Phase 3 implemented: narrow push allow, bypass/merge/protection denies, self-protection of hook and settings files; owner steps documented in `docs/development.md`. A first version used `git push*:*`, which Claude Code reads as prefix syntax and never matched a refspec; replaced by substring denies on `main`/`master`, applied by the owner (agents cannot edit `.claude/settings.json`). Verified: a `branch:main` dry run that ran before the fix is refused after it, as is `branch:master`; a real push of a `chore/` branch is allowed | Claude |
| 2026-12-11 | Phase 2 implemented (job-level filtering, merged frontend job, PR-scoped secret scan with weekly full scan, Dependabot monthly/grouped, Playwright cache) | Claude |
| 2026-12-11 | Tried a separate `distDir` for the gate; dropped it because Next rewrites tracked `tsconfig.json`/`next-env.d.ts` for a custom dist dir. The gate shares `.next`, so a running `npm run dev` must be stopped first. |
| 2026-12-11 | Owner answers: reviewer agent required, branch prefixes confirmed, billing unknown. Phase 1 implemented. |
| 2026-12-11 | Initial draft. Verified E2E/a11y need no real backend and only a matching `AUTH_SECRET`; measured CI cost drivers from recent runs | Claude |
