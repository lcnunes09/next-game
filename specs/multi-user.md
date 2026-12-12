# Spec: Multi-user beta and paid AI

> **Status**: `draft` — long-term; nothing here is scheduled
> **Area**: `full-stack` (auth, data model, ML pipeline, AI inference, billing)
> **Last updated**: 2026-12-12

---

## 1. Problem / motivation

NextGame is built and documented as a single-user companion: one Steam account
configured in `.env`, one allowlisted sign-in (`ALLOWED_STEAM_ID`), a local
Ollama model on the owner's machine, and recommendations scoped to that account.
The owner intends to release it to other people, first to a closed beta of
10–20 users, later as a product where the AI features are paid for by the user.

This spec records the decisions made so far and the questions that must be
answered before any code is written. It exists so that cloud and security work
(`specs/security-hardening.md` Phases 2–3) is not designed for the wrong shape.

---

## 2. Requirements

### Must-have
- [ ] Beta access is limited to an invited set of 10–20 Steam accounts.
- [ ] Each user sees only their own library, recommendations, chats and notes;
      no request can read or write another user's rows.
- [ ] AI features (assistant, explanations, mood search) run on hosted inference,
      not on the owner's machine.
- [ ] AI usage is metered per user, with a cap the owner can set, so a beta
      user cannot create an unbounded bill.
- [ ] A user can delete their account and all of their data.

### Nice-to-have
- [ ] Payment: a user pays the app for access to the AI features; the owner pays
      the inference provider. Selected and designed after the beta.
- [ ] Data export for a user.
- [ ] Per-user sync scheduling so one large library cannot starve others.

### Out of scope
- Public open sign-up (beta is invite-only).
- Any social feature between users.
- Choosing the payment provider before the beta has run.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Audience | Invited beta of 10–20 | Public sign-up | A | Owner decision. |
| Who pays for AI during the beta | Owner | Users | A | Owner decision. |
| Who pays for AI at launch | Owner | Users who want the feature | B | Owner decision: the user pays the app, the owner pays the provider. |
| App pricing | Free | Paid | Paid | Owner decision (the free tier, if any, excludes the AI features; to confirm). |
| Inference | Owner's PC over a tunnel | Hosted model API | Hosted | A home machine cannot serve other users; supersedes the Ollama-at-home answer in `specs/security-hardening.md`, which stays right for single-user use. |
| Sign-in gate | `ALLOWED_STEAM_ID` | Invite list in the database | Invite list | One ID cannot express 10–20 users. |

Constraints and risks to resolve before implementation:
- **Privacy.** Libraries and chats of other people are personal data: a privacy
  notice, account deletion and (for EU users) GDPR obligations apply. Prompts sent
  to a hosted provider leave the owner's control; the provider's retention terms
  must be reviewed.
- **Isolation.** The code was written for one account. Every query, cache key,
  model artifact and background job needs an audit for cross-user leakage.
- **Shared limits.** One Steam API key, one IGDB credential and HowLongToBeat
  scraping have rate limits that grow with users.
- **ML.** The TF-IDF model, embeddings, ranker and Celery jobs are scoped to a
  single account today.

---

## 4. Implementation plan

### Phase 0 — Audit (no code)

**Goal**: know exactly where the single-user assumption lives.

**Changes**: a written inventory (appended to this spec) of every place that
assumes one user: configuration, auth and proxy, queries without a user filter,
cache keys, model artifacts, Celery schedules and the Docker setup.

**Test plan**: none; the output is the inventory and a revised phase list.

### Phases 1+ — to be written after Phase 0

Expected shape, not a commitment: invite list and per-user isolation tests;
hosted inference behind the existing Ollama client interface with per-user
metering; per-user background work; account deletion; then payment.

---

## 5. Open questions

- [ ] 1. Hosted inference provider and model; and whether prompts may contain
      library data under that provider's retention terms.
- [ ] 2. Beta cost cap: the monthly AI budget and the per-user limit.
- [ ] 3. "Not free" at launch: is anything free (library, stats), with only the AI
      features paid, or is the whole app paid?
- [ ] 4. Where beta users are located (EU users trigger GDPR duties).
- [ ] 5. Cloud target for a multi-user service; the single VM with Compose proposed
      in `specs/security-hardening.md` is not confirmed for this shape.
- [ ] 6. Invite mechanism: owner adds Steam IDs by hand, or invite links.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-12 | Initial draft from the owner's answers: beta of 10–20 users, owner pays AI during the beta, users pay for AI at launch, the app is not free. Long-term; no phases scheduled | Claude |
