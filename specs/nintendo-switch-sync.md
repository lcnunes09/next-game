# Spec: Nintendo Switch Sync

> **Status**: `in-progress`
> **Area**: `full-stack`
> **Last updated**: 2026-09-10

---

## 1. Problem / motivation

NextGame syncs three platforms today — Steam, Xbox, PlayStation — each
contributing playtime and an achievement/trophy signal to
`UserGameSource`. Nintendo Switch is the obvious fourth: no official
public API exists, but the same class of unofficial access Xbox and
PlayStation already lean on has a real, multi-year community track
record here too — `samuelthomas2774/nxapi` (614★, maintained through
2025) and `splatnet2statink`/`s3s` (feeding stat.ink since ~2017) both
authenticate against Nintendo's **Moon** API (the "Nintendo Switch
Parental Controls" app's backend), which exposes per-title daily
playtime with no anti-bot "f-parameter" step required — a strictly
*simpler* unofficial surface than the **Coral** (NSO/friends) API that
step guards, which this spec deliberately does not touch.

The one hard limitation: **the Switch has no achievement or trophy
system at all**, so every other platform's primary completion signal
(`kind="achievements"` in `services/completion.py`) is structurally
unavailable. This turns out not to be a gap this app needs to paper
over — `services/completion.py`'s existing `kind="hltb"` fallback tier
is not a second-class substitute bolted on for Nintendo. It is the tier
the product already prefers: `services/nudge_reasons.py`'s
`_progress_reason` explicitly *refuses* to build a nudge reason from
achievement percentage at all ("Achievement progress is never a
reason," a direct product decision made earlier in this same
development effort) and only ever writes progress reasons from the
`hltb` tier's real hour figures. A Nintendo-only game — playtime with
`achievements_total`/`achievements_unlocked` left `None`, exactly like
Steam's own no-achievement titles already do — reaches every one of
`completion_signal`'s call sites and `library_rollup.compute_auto_status`
/`calculate_implicit_score` unchanged, with zero new branching.

---

## 2. Requirements

### Must-have
- [x] Link a Nintendo Account via the real OAuth2 + PKCE flow Moon's own
      Android app uses (`client_id=54789befb391a838`), with the one
      unavoidable manual step — pasting back the failed custom-scheme
      redirect — presented as clearly as PlayStation's npsso paste is
      today.
- [ ] A "before you begin" instruction that the user must have already
      paired their physical Switch console to this Nintendo Account via
      the official Parental Controls app at least once — this app
      cannot do that step on the user's behalf, and without it
      `devices` returns empty and there is nothing to sync.
- [x] Sync per-title, per-day playtime (summed from `daily_summaries`)
      into `UserGameSource`, matched/merged through the existing IGDB
      pipeline exactly like Xbox/PSN titles are.
- [x] Automatic, no-further-user-interaction token refresh for as long
      as the stored `session_token` remains valid (unlike PSN's ~10-day
      npsso, which needs a fresh manual paste every time).
- [x] Nintendo titles flow through `compute_auto_status` /
      `calculate_implicit_score` / the Continue Playing nudge with no
      code fork — confirmed structurally possible in §3, and confirmed
      with a real assertion in PR2's tests
      (`test_a_heavily_played_game_never_reaches_played_via_achievement_logic`).
- [x] Every real Moon API call rate-limited through a shared,
      conservative bucket, cross-process (Redis-backed, same mechanism
      Steam/IGDB/HLTB already use).
- [x] A linked-but-unpaired account (zero devices) fails with an
      actionable message, not a silent empty sync.
- [x] Settings → Platforms gets a fourth row with the same shape
      (link/sync/unlink, sync status polling, last-synced, error
      surfacing) the existing three already have.

### Out of scope
- Achievements/trophies — the Switch has none, including Switch 2.
- Coral (NSO) API — friends, presence, voice chat, online play data.
  Nothing in this spec touches it, and its f-parameter dependency is
  exactly the fragility this spec avoids by using Moon only.
- SplatNet 3 or any per-game specialized API.
- Scheduled/background sync in v1 (see decision table).
- A Switch-generation sub-axis on `UserGameSource.platform` (PS4-vs-PS5
  -style splitting, see decision table).
- Any attempt to automate the console-pairing step itself.

---

## 3. Grounding the completion-signal claim

Read directly from `backend/services/completion.py` and
`backend/services/nudge_reasons.py`:

- `completion_signal(...)` only reaches the `achievements` branch when
  `total and total > 0`; left `None`/`0` for every source (confirmed:
  the achievements branch is gated on `if total and total > 0:`), it
  falls straight to the `hltb` branch — `playtime_minutes and
  hltb_main` — computed exactly as it already does for any
  achievement-less Steam game today. Not new code; an existing, tested
  branch.
- `library_rollup.recompute()` builds `achievement_count`/
  `achievement_unlocked` by summing `s.achievements_total or 0` /
  `s.achievements_unlocked or 0` across every `UserGameSource` — a
  Nintendo-only `UserGame` naturally lands at `0`/`0`, no special-casing
  needed at the rollup layer either.
- `library_rollup.compute_auto_status()` only promotes a game to
  `"played"` when `ach_total > 0 and ach_score == 100.0`; with
  `ach_total` always `0` for Nintendo evidence, a Nintendo game with
  playtime settles at `"playing"` via auto-status — the exact behavior
  every achievement-less Steam title already has today.
- `services/nudge_reasons.py::_progress_reason`: the
  `kind == "achievements"` branch is a deliberate dead end by product
  decision — it falls through to `"barely_started"` or nothing. The
  real, narrative progress reason ("You've played about {played}h of a
  ~{hltb}h main story — roughly {left}h to go.") is built exclusively
  from the `hltb` tier. Nintendo titles get this same first-class
  treatment, not a lesser one.

**Conclusion: zero changes needed to `services/completion.py`,
`services/nudge_reasons.py`, `services/chat_grounding.py`,
`library_rollup.py`, or `recommender/features.py`.**
`services/nintendo_sync.py` simply never passes achievement values to
`library_rollup.upsert_source` — the same way it would if Nintendo had
achievements it chose not to report.

---

## 4. Architectural considerations

| Decision | Options considered | Chosen | Reason |
|---|---|---|---|
| Link-state transport for OAuth+PKCE, given the redirect target is a custom URL scheme (`npf54789befb391a838://auth`) no server can receive | (A) New Redis-backed short-lived state store | (B) Extend `api/platforms.py`'s existing stateless-HMAC `_sign_state`/`_verify_state` pattern to also carry the PKCE `verifier` | **B** | The `state` only needs to survive one round trip through the user's own browser and back into our paste-back form — Nintendo's `authorize` endpoint echoes `state` back verbatim, exactly like Microsoft's does for Xbox. A realistic payload (`user_id.verifier.expires.sig`) is ~95-140 characters, trivially inside any URL-length limit. A server-generated verifier via `base64.urlsafe_b64encode(secrets.token_bytes(32))` is dot-free by construction, so `state.split(".")` deterministically yields exactly 4 fields. No new stateful storage. |
| "Which console" sub-axis on `UserGameSource.platform`, mirroring `platforms.PS_CONSOLES` | (A) Add a Switch-generation axis | (B) One flat `platforms.SWITCH`, no sub-axis | **B** | PSN's split exists because PSNAWP reports real per-title `title_platform` evidence. Moon's `daily_summaries` carries no equivalent per-title generation signal — evidence is per-*device*, not per-title. Sum playtime across every paired device for the same `applicationId`, the same way multi-source summing already works for every other platform. |
| Platform naming | `NINTENDO`/"Nintendo" vs `SWITCH`/"Nintendo Switch" | `SWITCH: Final = "switch"`, label "Nintendo Switch" | Matches the existing convention: `XBOX`/`PLAYSTATION` are console/product brand names, not company names. `services/nintendo.py` as the module name still correctly names the Nintendo Account auth surface, mirroring `psn.py` vs. `PLAYSTATION`'s own existing module-name/constant split. |
| Rate limit for Moon API calls | (A) A dedicated fail-closed Redis module like `services/psn_rate_limit.py` | (B) A plain shared `rate_limiter.BUCKETS` entry, like Steam/IGDB/HLTB | **B** | `psn_rate_limit.py` exists because PSNAWP's own internal limiter resets to zero on every fresh client construction. Nintendo has no third-party SDK — `services/nintendo.py` is hand-rolled `httpx`, so a plain shared bucket (`rate=0.11, capacity=2, reserve=1`, by analogy to PSN's self-imposed 100 req/15min ceiling — no official Moon limit is published) is sufficient. |
| Scheduled vs. user-triggered sync | (A) Add to `celery_app.py`'s `beat_schedule` | (B) User-triggered only in v1, mirroring PSN's exclusion | **B** | Nintendo's `session_token` is comparatively long-lived vs. PSN's ~10-day npsso, but the exact lifetime is unconfirmed by any source found. Committing to unattended scheduling on an unverified assumption risks the same "routinely finds nothing to do" failure PSN's own docstring warns against, on an unmeasured premise. Revisit once real accounts show real longevity. |
| Daily-summaries pagination (how far back a first sync reaches) | Unknown from source reading alone | Investigate live during the implementation spike; default to unbounded, fall back to a bounded window if unbounded pagination proves expensive or absent | Named as a real uncertainty rather than guessed. |
| Multi-player Moon devices (a `devicePlayer` per Switch user profile on one console) | (A) Sum every `devicePlayer`'s `playingTime` per title | (B) Filter to a single "this is me" player | **A**, flagged for follow-up | No source evidence distinguishes "the linked account's own player" from a shared family console's other profiles. Summing is the safer default (only over-counts on a genuinely shared console) and is easy to narrow once real JSON is inspected against a live account. |

---

## 5. `services/nintendo.py` — design

Mirrors `psn.py`'s structure most closely (hand-rolled `httpx` calls, no
third-party SDK, synchronous — Celery tasks are synchronous, and unlike
`xbox-webapi` there is no async SDK to justify `async def` here).

Auth flow (genuine OAuth2 Authorization Code + PKCE, non-standard
redirect target only):
1. `generate_pkce()` — server-side `(verifier, challenge)`.
2. `authorization_url(challenge, state)` — build
   `https://accounts.nintendo.com/connect/1.0.0/authorize?...` and send
   the user's browser there.
3. User logs in; browser fails to open `npf54789befb391a838://auth?...`
   — the user copies that URL and pastes it back.
4. `parse_redirect(pasted)` extracts `session_token_code`/`state`.
5. `exchange_session_token_code(code, verifier)` — `POST
   .../api/session_token` → long-lived `session_token` (stored as
   `PlatformAccount.oauth_token`, the same "serialised token set" column
   Xbox/PSN already reuse — no migration).
6. `_mint_access_token(session_token)` — `POST .../api/token` → a fresh
   15-minute `access_token`, minted at the start of every sync, never
   persisted.
7. `fetch_identity(access_token)` — `GET
   api.accounts.nintendo.com/2.0.0/users/me`, called once at link time;
   the resulting `naId` is stored as `PlatformAccount.platform_user_id`
   and reused on every later sync, never re-fetched.
8. `fetch_library(session_token, na_id)` — mint a fresh token, then
   `GET /v3/actions/user/fetchOwnedDevices` (reply key `ownedDevices`) and
   `GET /v2/actions/playSummary/fetchDailySummaries?deviceId=` per device
   (reply key `dailySummaries`), aggregating
   `players[].playedGames[].playingTime` (title and image under `meta`)
   into per-title minutes, summed across every device and every player.
   Nintendo retired the earlier `/v1/...` paths and answers old app
   versions with `400 update_required`; the app version lives in two named
   constants in `services/nintendo.py`. The account id is not sent in the
   address; the id token identifies the account. A reply missing an
   expected key, or a 404, is reported as "needs an update or no console
   paired", never as an empty library.

Every real network call goes through `rate_limiter.acquire(settings.redis_url,
"nintendo_moon", lane=..., timeout=...)` first, mirroring
`game_features.py`'s direct-`acquire()`-call convention.

---

## 6. `backend/platforms.py` groundwork (no migration)

```python
SWITCH: Final = "switch"
ALL = (STEAM, XBOX, PLAYSTATION, SWITCH)
IMPLEMENTED = (STEAM, XBOX, PLAYSTATION, SWITCH)
LABELS[SWITCH] = "Nintendo Switch"
POINTS_LABELS[SWITCH] = None   # no achievement/points system — Steam's own precedent
```

Confirmed no-op for the schema: `PlatformAccount.platform` and
`GamePlatformRef.platform` are both `String(20)` with no DB-level
enum/check constraint, and `PlatformAccount.oauth_token` (`Text`)
already holds "the serialised token set" generically. No Alembic
migration needed.

---

## 7. `api/platforms.py` wiring

- `_TOKEN_LINKED_PLATFORMS = (platforms.XBOX, platforms.PLAYSTATION, platforms.SWITCH)`
- `_sync_task_for` gains `platforms.SWITCH: sync_switch_library_task`
- New pair of endpoints, a genuine hybrid of the two existing patterns:
  - `GET /nintendo/link` — generates `(verifier, challenge)`, builds the
    authorization URL, signs `state` via a new
    `_sign_nintendo_state(user_id, verifier)` (sibling to `_sign_state`,
    not a generalization of it). Returns `{"authorization_url": ...}`.
  - `POST /nintendo/link` — body `{"redirect_url": "<pasted URL>"}`.
    Parses the code/state, verifies via `_verify_nintendo_state`
    (recovering `user_id` + `verifier`), exchanges for `session_token`,
    fetches identity once, `sync_state.ensure_account(...)`, stores
    `session_token` in `oauth_token`.
- The generalized `/{platform}/sync`, `/sync-status`, `/unlink` routes
  need no changes.

---

## 8. `services/nintendo_sync.py` — design

Structural twin of `xbox_sync.py` (single id namespace —
`application_id` — no PSN-style dual-namespace fallback):
- `_find_game(db, title)` — single `GamePlatformRef` lookup on
  `platform=SWITCH, platform_game_id=application_id`.
- `upsert_game(db, title)` — create-or-match; refuses to overwrite name
  once `igdb_id` is set; gap-fills `header_image`.
- `upsert_title(db, user, title)` — `library_rollup.upsert_source(db,
  user_game, platforms.SWITCH, platform_game_id=title.application_id,
  playtime_minutes=title.playtime_minutes, last_played=title.last_played)`
  — no `achievements_*`/`points_*` kwargs at all.
- `import_library(db, user, titles)` — same per-title savepoint pattern
  as Xbox/PSN.

---

## 9. `tasks/sync_tasks.py`

`sync_switch_library_task(self, user_id)` — same shape as
`sync_psn_library_task`. Deliberately absent from `celery_app.py`'s
`beat_schedule`. A zero-devices result writes a specific, actionable
`sync_last_error` ("No paired Nintendo Switch console found...")
distinct from a generic auth-failure message.

---

## 10. Frontend

- `frontend/lib/platforms.ts` — one new `PLATFORM_CONFIG` entry,
  `value: "switch"`, a Nintendo-red Tailwind family distinct from the
  existing sky/green/indigo families.
- `frontend/lib/api.ts` — `getNintendoLinkUrl()`, `linkNintendo(redirectUrl)`.
- `frontend/app/(app)/settings/tabs/PlatformsTab.tsx` — a hybrid UI: an
  always-visible "before you begin" pairing-prerequisite note, a "Link
  Nintendo Account" button opening the auth URL in a **new tab** (not
  `window.location.href` — the user must return to the *same* settings
  tab to paste), and a paste-back input that appears once the button has
  been pressed.
- `README.md` — new setup section mirroring Xbox/PlayStation's,
  spelling out the pairing prerequisite, the paste step, the "no
  achievements" fact, and the same low-empirical-risk framing PSN's
  section already carries. No new required `.env` entry.

---

## 11. Implementation plan (phased PRs)

**Phase 0 — investigation spike (not shipped).** Against a real,
already-paired Switch account: confirm `daily_summaries`' exact
pagination behavior, `firstPlayDate`'s semantics across multiple daily
entries, and whether `devicePlayers` exposes an unambiguous own-player
signal.

**PR1 — groundwork + auth + read** (no schema writes, no UI):
`platforms.py`, `services/nintendo.py`, `rate_limiter.py`'s
`"nintendo_moon"` bucket. Unit tests: PKCE shape, authorization URL
params, token exchange success/failure, and the real new logic —
daily-summary aggregation across multiple entries/devices for one
title.

**PR2 — sync, matching, API wiring**: `services/nintendo_sync.py`,
`tasks/sync_tasks.py::sync_switch_library_task`, `api/platforms.py`'s
`GET/POST /nintendo/link` pair. Tests mirroring `test_xbox_sync.py`/
`test_psn_sync_task.py`/the existing Xbox/PSN cases in
`test_platforms.py`, plus a real assertion that `compute_auto_status`
never promotes a Nintendo-only game to `"played"` via achievement
logic.

**PR3 — frontend + docs**: `platforms.ts`, `api.ts`, `PlatformsTab.tsx`,
`README.md`. Tests mirroring the existing PSN `PlatformsTab.test.tsx`
coverage.

---

## 12. Live verification

This is the one platform in this app whose verification cannot be fully
scripted: it requires a Nintendo Account, a physical Switch console
already paired to it via the official Parental Controls app, and a
human manually completing the browser login and paste-back at least
once. Once one real `session_token` is captured this way, it can be
reused across every later phase's verification without repeating the
manual step. Final end-to-end check: link for real through the shipped
Settings UI, confirm titles with sensible playtime appear in the
library, confirm a Nintendo-only game's Continue Playing card shows an
hour-based reason and never an achievement percentage, and confirm
re-running sync updates rather than duplicates.

---

## 13. Open questions

- [ ] `daily_summaries` pagination.
- [ ] `firstPlayDate`'s exact semantics.
- [ ] Whether `devicePlayers` ever exposes an unambiguous own-player
      signal.
- [ ] Real-world `session_token` lifetime.
- [ ] Whether a Switch 2 title shares its Switch-1 `applicationId`.

---

## 14. Change log

| Date | Change | Author |
|---|---|---|
| 2026-09-10 | Initial draft; PR1 (platforms.py groundwork, services/nintendo.py auth + read, nintendo_moon rate-limit bucket) implemented | Claude Sonnet 5 |
| 2026-09-11 | PR2 implemented: services/nintendo_sync.py (matching/import), sync_switch_library_task (excluded from beat_schedule, routed onto the dedicated sync queue), api/platforms.py's GET/POST /nintendo/link hybrid flow with a verifier-carrying signed state | Claude Sonnet 5 |
| 2026-09-11 | PR3 implemented: Settings → Platforms' fourth row (pairing-prerequisite note, Link button opening a new tab, paste-back form), lib/platforms.ts + lib/api.ts wiring, README setup section. All must-haves now shipped — live verification (the one step requiring a human to actually pair a console and complete the browser login) still pending | Claude Sonnet 5 |
