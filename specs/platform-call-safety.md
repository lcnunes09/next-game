# Spec: Safe outbound calls to platforms and metadata services

> **Status**: `review`
> **Area**: `backend`
> **Last updated**: 2026-12-25

---

## 1. Problem / motivation

NextGame talks to services it has no agreement with. The Xbox Live, PlayStation
Network and Nintendo Switch Parental Controls routes are unofficial and
reverse-engineered, and Steam's store pages and the IGDB and HowLongToBeat
lookups are used well beyond what their publishers document. The app is open
source, so anyone who forks it inherits these calls. A fork must not be able to
hammer a service by accident, and the owner's own accounts must not be put at
risk by a bug or a busy day.

Today the safeguards are uneven:

| Service | Pacing between calls | Hard cap | 429 / Retry-After | Stop after repeated failures |
|---|---|---|---|---|
| Steam Web API | shared token bucket | per-bucket rate only | honoured, bounded | no |
| IGDB, HowLongToBeat, Steam store, SteamSpy | shared token bucket | per-bucket rate only | partly (Steam reviews only) | no |
| Nintendo | shared token bucket (`nintendo_moon`, 0.11/s) | per-bucket rate only | treated as a temporary error, no wait | no |
| PlayStation | library's own pacing plus a Redis budget of 100 per 15 minutes | 100 per 15 minutes | not read | no |
| Xbox | none | none | not read, a throttled call is logged at debug level and ignored | no |

Concrete problems found in review of the daily Xbox and PlayStation syncs:

- **Xbox** makes about `2 x games + 3` calls back to back. A 500-game library
  is about 1,000 calls in a burst. A throttled call is silently dropped, so a
  sync can finish "successfully" with missing playtime or achievements.
- **PlayStation** reports the app's own budget stop, or a 429 from Sony, as
  "code stopped working". That message counts as a failed sign-in, so the daily
  PlayStation sync switches itself off until the owner links again.
- **No service** has a daily call cap, a circuit breaker, or a way to see how
  many calls were made today.
- **User-Agent** is set inconsistently. Nintendo copies the official app's
  string, which is needed for that route to work and stays as it is. Other
  clients send the library default.

This spec adds one shared outbound-call policy that every client goes through,
with conservative defaults a fork inherits, and with distinct, honest statuses
so a throttle is never mistaken for a broken sign-in.

---

## 2. Requirements

### Must-have
- [ ] One shared policy module that every platform and metadata client uses
      before and after each outbound call. Per-service numbers live in one
      table, not scattered through client code.
- [ ] **Pacing floor**: a minimum gap between consecutive calls to the same
      service, enforced across processes (builds on the existing Redis token
      bucket in `services/rate_limiter.py`).
- [ ] **Hard per-sync cap and per-day cap** on calls per service. Reaching a cap
      ends the run cleanly, keeps what was already fetched, and resumes the
      next run.
- [ ] **429 and Retry-After**: a 429 (or a 503 with Retry-After) pauses every
      process that uses that service for the stated time, bounded by a maximum.
      Xbox's silently ignored throttled calls become counted, visible events.
- [ ] **Exponential backoff with jitter** for retryable errors (429, 5xx,
      timeouts), with a small fixed number of attempts per call.
- [ ] **Stop for the day**: after N throttles or auth errors in a row (default
      3), the service is paused until the next UTC day. A manual sync from
      Settings may try once, and says plainly that the service is paused.
- [ ] **Circuit breaker**: after repeated failures the breaker opens for a
      cool-down period, then allows one trial call before closing again.
- [ ] **Distinct outcomes**. Every sync ends in exactly one of: `ok`,
      `partial` (cap or budget reached, resumes next run), `throttled` (service
      asked us to slow down), `paused` (stopped for the day or breaker open),
      `sign_in_failed` (credentials rejected), `error` (anything else). Only
      `sign_in_failed` may mark the account as needing a new sign-in or switch
      the daily sync off. A budget stop or a 429 must never do so.
- [ ] **Descriptive User-Agent** for every client that is free to choose one:
      `NextGame/<version> (+<project repository URL>)`. It carries no personal
      data (no name, email, hostname, Steam ID or gamertag). Where a service
      only works with an official app's string (Nintendo), that string is kept,
      and the reason is documented next to it.
- [ ] **Conservative defaults with ceilings**. All numbers are settings read
      from the environment, each with a hard maximum compiled into the code. A
      value above the maximum is clamped and a warning is logged at startup. A
      fork can slow things down freely but cannot raise a limit past the
      ceiling without editing code.
- [ ] **Visibility**: `next-game calls` (or a line in the existing status
      output, chosen in section 5) and a Settings line show, per service, calls
      used today, the daily cap, and the current state (`ok`, `slowed`,
      `paused until <time>`).
- [ ] **Docs**: a plain section in `docs/platforms.md` and a short README note
      saying these routes are unofficial, how the app limits itself, what the
      defaults are, and that a fork is responsible for its own use and for
      complying with each service's terms.
- [ ] Every new CLI command is added to help with an example, in the same PR.

### Nice-to-have
- [ ] A single request-level hook for third-party libraries (PSNAWP,
      xbox-webapi) so calls made deep inside them are counted and paced even
      when our code does not see each request (PSN already does this; Xbox gets
      the same).

### Out of scope
- Changing the daily-sync schedule or which platforms sync daily. The owner has
  approved daily Xbox and PlayStation syncs; this spec only makes the calls safe.
- Official-API features or different authentication routes.
- Per-user limits (the app is single-user).
- Anything that hides or disguises traffic. Pacing and honest identification
  are the point; nothing here evades a service's own limits.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Where the policy lives | New module that replaces `rate_limiter.py` and `psn_rate_limit.py` | New `services/call_policy.py` layered on top of `rate_limiter.py` buckets | **B** | The token bucket and its tests already work and are cross-process. The new layer adds only what is missing: daily counts, throttle state, breaker, outcomes. PSN's fail-closed budget moves behind it in a later phase. |
| Coordination store | In-process state | Redis keys (`calls:<service>:<utc-date>`, `calls:<service>:state`) | **Redis** | Celery children and the API are separate processes, as the existing limiter already assumes. |
| Redis down | Fail open | Fail closed for platform routes, degraded pacing for metadata | **Split** | Matches today: PSN fails closed (account risk), free public metadata endpoints degrade to per-process pacing. Xbox and Nintendo join the fail-closed group because they are unofficial account routes. |
| Retrying | Each client retries its own way | One `guarded_call()` wrapper with a retry loop | **Wrapper** | One place to read Retry-After, apply jitter and count calls. |
| Third-party libraries | Wrap only our own HTTP calls | Also patch the library's request method | **Both** | PSN already patches `RequestBuilder.request`. Xbox's client session gets the same treatment so no hidden call escapes the count. |
| Failure classification | Free-text error messages | An outcome enum returned by each client | **Enum** | Fixes the PSN bug at its root: the sign-in failure flag keys off `sign_in_failed`, not off message text. |
| Limits configuration | Hard-coded | Settings with compiled-in ceilings | **Settings with ceilings** | A fork can tune down, never past the ceiling. |

### Proposed defaults (to be confirmed with the owner, see section 5)

All "calls" are real outbound HTTP requests, including retries.

| Service | Pacing floor | Per-sync cap | Per-day cap | Basis |
|---|---|---|---|---|
| Xbox | 1.0 s | 400 | 800 | No published limit for this route. Microsoft's documented example for official titles is 30 per 15 s and 100 per 5 min; 1 per second stays under both. The cap suits libraries up to about 190 games per run, and larger libraries continue the next day. |
| PlayStation | 3 s (library's own) | 60 | 200 | Community-reported ceiling is about 300 per 15 minutes; the existing app budget is 100 per 15 minutes and stays. A normal daily run is 15 to 25 calls. |
| Nintendo | 9 s (0.11/s, existing) | 40 | 100 | Unofficial, no published limit. Existing bucket kept. |
| Steam Web API | 1 s (existing) | 3,000 | 50,000 | Steam terms allow 100,000 per day per key; half of that is the ceiling. |
| Steam store, SteamSpy | existing buckets | 300 | 2,000 | Commonly cited limit is about 200 per 5 minutes. |
| IGDB | existing bucket (3.5/s) | 2,000 | 20,000 | Documented limit is 4 per second. |
| HowLongToBeat | existing bucket (0.5/s) | 200 | 1,500 | Unofficial; slow on purpose. |

The per-sync and per-day caps shown are also the compiled-in ceilings: settings
can lower them but not raise them. Pacing floors can be made slower but not
faster than the default.

### Outcome and status model

```
guarded_call(service, request)  ->  response or raises CallBlocked(reason)
reason in {daily_cap, sync_cap, throttled, paused, breaker_open, redis_unavailable}
```

Clients translate `CallBlocked` into a sync outcome (`partial`, `throttled`,
`paused`). Only an authentication rejection from the service itself becomes
`sign_in_failed`. User-facing text for each outcome is added to
`services/sync_messages.py` and marked as not-a-sign-in-failure where it
applies.

### Security and privacy notes
- The User-Agent and logs carry no tokens, gamertags, Steam IDs, emails or
  hostnames. Error text keeps passing through the existing sanitiser.
- Counters store only a service name, a date and a number.
- No secret is added; limits are plain settings, not credentials.

---

## 4. Implementation plan

Each phase is its own small PR, tests first.

### Phase 1 — Shared policy module
**Goal**: A tested, unused `services/call_policy.py` with counts, caps,
Retry-After parsing, backoff with jitter, stop-for-the-day, breaker and the
outcome enum.
**Changes**: `backend/services/call_policy.py`, settings with ceilings in
`backend/config.py`, `.env.example` entries, unit tests with fakeredis and a
fake clock.
**Test plan**: caps stop calls, Retry-After honoured and bounded, jitter within
bounds, three throttles pause until next UTC day, breaker opens and closes after
one trial, settings above ceiling are clamped, Redis down fails closed for
platform services and degrades for metadata.

### Phase 2 — Outcomes and messages
**Goal**: The sign-in failure flag keys off `sign_in_failed` only.
**Changes**: outcome handling in `tasks/sync_tasks.py`, `services/psn.py`,
`services/psn_sync.py`, `services/sync_messages.py`; Settings shows the new
statuses.
**Test plan**: a PSN budget stop and a PSN 429 leave the account signed in and
the daily sync on; a real rejected code still marks it failed.

### Phase 3 — Xbox
**Goal**: Xbox calls are paced, capped, counted and handle 429.
**Changes**: `services/xbox.py` (`_decorate`, title history, profile),
`services/xbox_sync.py`; throttled calls become counted events, and a capped
run ends as `partial` and resumes tomorrow.
**Test plan**: 429 pauses and retries, two throttles in a row stop the sync as
`throttled`, cap gives `partial` with data kept, no silent drops.

### Phase 4 — PlayStation, Nintendo, Steam
**Goal**: Move PSN's budget, Nintendo's bucket and Steam's 429 handling onto
the shared policy without changing their numbers.
**Changes**: `psn_rate_limit.py` becomes a thin adapter; `nintendo.py` and
`api/steam.py` call `guarded_call`.

### Phase 5 — IGDB, HowLongToBeat, Steam store and SteamSpy
**Goal**: Metadata services get the same daily cap, Retry-After and breaker.
**Changes**: the existing chokepoints (`igdb_query`, `fetch_hltb_times`,
`steam_reviews`, `game_features`) call the policy.

### Phase 6 — User-Agent
**Goal**: One honest User-Agent helper used wherever the client is ours to name.
**Changes**: `services/http_identity.py`, used by IGDB, HLTB, Steam and Xbox
session headers; Nintendo documented as the exception.

### Phase 7 — Visibility and docs
**Goal**: Owner and forks can see usage and understand the rules.
**Changes**: `next-game calls` command (help text with example), Settings line
per service, `docs/platforms.md` section, README note, `docs/commands.md` entry.

---

## 5. Open questions

- [ ] Are the proposed pacing floors and daily caps right for the owner's
      comfort, especially Xbox (1 call per second, 800 per day)?
- [ ] Should the usage view be a new `next-game calls` command, or a section
      inside the existing status command? (Recommended: a section in the
      existing status output plus the Settings line, so no new top-level command
      is added to the command groups.)
- [ ] After 3 throttles or auth errors in a row, is "paused until the next UTC
      day" right, or should it be a shorter cool-down for Xbox (for example 6
      hours)?
- [ ] Should a manual sync press be allowed to override a daily pause once, or
      never?

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft | Claude |
