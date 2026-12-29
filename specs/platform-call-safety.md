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
| IGDB, HowLongToBeat, Steam store, SteamSpy | shared token bucket | per-bucket rate only | Steam reviews only (to be re-checked in code when the build starts) | no |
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
      service, enforced across processes. A true floor needs a bucket of
      capacity 1 (existing buckets have capacity 2 to 5 and allow bursts), so
      platform services get a dedicated capacity-1 bucket. Test: two
      back-to-back calls are at least the floor apart.
- [ ] **Hard per-sync cap and per-day cap** on calls per service. Reaching a cap
      ends the run as `partial`, keeps what was already fetched, and the next
      run continues where this one stopped (see "Resuming a capped run").
- [ ] **429 and Retry-After**: a 429 (or a 503 with Retry-After) makes every
      process that uses that service wait, by reusing the existing
      `rate_limiter.penalize()`, for the stated time, bounded by a maximum.
      Calls the Xbox code currently swallows become counted, visible events. A
      normal 404 (for example "title without that stat") still counts as a call
      but is neither a throttle nor an error.
- [ ] **Exponential backoff with jitter** for throttles, 5xx and timeouts only.
- [ ] **Escalating pause**: after repeated throttles or 5xx in a row the service
      pauses (steps in section 3). A pause ends sooner if the service gave its
      own Retry-After. Authentication rejections are not part of this rule.
- [ ] **Rejected sign-in is immediate**: an authentication rejection from the
      service is `sign_in_failed` at once, with no retry and no backoff, so a
      bad token is never retried into a lockout.
- [ ] **Circuit breaker**: after repeated failures the service is blocked for a
      cool-down, then one trial call is allowed.
- [ ] **Distinct outcomes**. Every sync ends in exactly one of: `ok`,
      `partial` (cap or budget reached, resumes next run), `throttled`,
      `paused`, `sign_in_failed`, `error`. Only `sign_in_failed` may mark the
      account as needing a new sign-in or switch the daily sync off. A budget
      stop or a 429 must never do so. An unreadable stored token (lost
      encryption key) maps to `sign_in_failed`.
- [ ] **Library-level counting for Xbox and PlayStation**: calls made inside the
      third-party libraries (token refresh, title history, profile, stats,
      achievements) are paced and counted through a hook on the library's
      request path, as PSN already does. Phase 3 and the PSN phase each begin
      with a short spike on how the library reports a 429 and its headers, and
      whether it retries by itself (which would double-count).
- [ ] **Descriptive User-Agent** for every client that is free to choose one:
      `NextGame/<version> (+<repository URL>)`. The URL is a setting whose
      default is this repository, so a fork can point it at its own. It carries
      no personal data. Where a service only works with an official app's
      string (Nintendo), that string is kept and the reason is documented next
      to it. PSN's is set inside the library; Phase 6 states whether it is an
      exception too.
- [ ] **Conservative defaults with higher ceilings**. Every number is a setting
      read from the environment. Each has a default and a higher compiled-in
      ceiling. A value above the ceiling is clamped and a warning is logged at
      startup. A fork can slow things down freely and raise a cap up to the
      ceiling; going beyond it needs a code change.
- [ ] **Visibility**: a section in the existing status output and a Settings
      line show, per service, calls used today, the daily cap, and the state
      (`ok`, `slowed`, `paused until <local time>`). No new top-level command.
- [ ] **Docs**: a plain section in `docs/platforms.md` and a short README note
      saying these routes are unofficial, how the app limits itself, the
      defaults, that all limits may change without notice, and that a fork is
      responsible for its own use and for following each service's terms.
- [ ] Any new CLI output or option gets help text with an example in the same PR.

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
| Where the policy lives | Replace `rate_limiter.py` and `psn_rate_limit.py` | New `services/call_policy.py` layered on the existing buckets | **B** | The token bucket, `penalize()` and tests already work across processes. The new layer adds only daily counts, pause state, breaker and outcomes. |
| Coordination store | In-process state | Redis keys | **Redis** | Celery children and the API are separate processes. |
| Redis down | Fail open | Fail closed for platform routes, degraded pacing for metadata | **Split** | PSN already fails closed. Xbox and Nintendo join it because they are unofficial account routes. **This is a behaviour change for Nintendo**, which today degrades like every bucket; it gets its own test. |
| Retrying | Each client retries its own way | One `guarded_call()` wrapper | **Wrapper** | One place to read Retry-After, apply jitter and count calls. |
| Third-party libraries | Wrap only our own calls | Also hook the library's request method | **Both** | Calls deep inside the libraries were the unpaced ones. |
| Failure classification | Message text (today) | Outcome enum | **Enum** | Fixes the PSN bug at its root: the failed-sign-in flag keys off `sign_in_failed`, not off message text. |
| Limits configuration | Hard-coded | Settings with defaults and higher ceilings | **Settings** | A fork can tune within bounds. |

### What is reused and what is new
- Reused: bucket state, `acquire`, `penalize`, local fallback for metadata hosts.
- New Redis state only: `calls:<service>:<utc-date>` (day count, expires after 3
  days), `calls:<service>:pause` (pause level and end time), and
  `calls:<service>:failures` (recent failure count and breaker state).
- PlayStation keeps three layers, with one source of truth for the number that
  decides a stop: PSNAWP's own pacing (unchanged), the 15-minute window in
  `psn_rate_limit.py` (stays the budget and fail-closed rule, app cap 100 per
  15 minutes), and the new per-sync and per-day caps (counted from the same
  request hook, so there is one counter, not two).

### Settings naming
Pattern: `NG_CALLS_<SERVICE>_<FIELD>`, with `<SERVICE>` in `XBOX`, `PSN`,
`NINTENDO`, `STEAM_WEB`, `STEAM_STORE`, `STEAMSPY`, `IGDB`, `HLTB` and `<FIELD>`
in `GAP_SECONDS`, `SYNC_CAP`, `DAY_CAP`. Shared: `NG_CALLS_MAX_ATTEMPTS`,
`NG_CALLS_USER_AGENT_URL`. The full table with defaults and ceilings is in
`.env.example`, written in Phase 1a.

### Fixed numbers (defaults; not settings unless noted)
- Retry-After: honoured up to 15 minutes; a longer value is treated as a pause.
- Backoff: base 2 s, factor 2, maximum 60 s, full jitter, 3 attempts per call.
- Pause steps after repeated throttles or 5xx (3 in a row): 1 hour, then 6 hours,
  then until the next UTC midnight (the same boundary the day counts use; Settings shows the time in the owner's local time). The step resets after a clean sync. A test covers a pause crossing midnight.
- Circuit breaker: opens after 5 failures in 10 minutes, stays open 15 minutes,
  then allows one trial call.
- Gaps are in seconds, as decimals.

### Proposed defaults and ceilings
All "calls" are real outbound HTTP requests, including retries and 404s.

| Service | Gap | Per-sync cap (default / ceiling) | Per-day cap (default / ceiling) | Basis |
|---|---|---|---|---|
| Xbox | 3 s | 300 / 600 | 600 / 1,200 | No published limit for this route (unverified). A 3 s gap is deliberately cautious. A 300-call run takes about 15 minutes, and a 500-game library (about 1,000 calls) takes about 4 daily runs (about 148 games per run). No Celery time limit is configured today; Phase 3 checks this again. |
| PlayStation | 3 s (library's own) | 60 / 100 | 200 / 300 | Community-reported ceiling is about 300 per 15 minutes (not confirmed by Sony). Existing app budget of 100 per 15 minutes stays. A daily run is estimated at 15 to 25 calls; the new counter will measure it. |
| Nintendo | 9 s (existing bucket) | 40 / 80 | 100 / 200 | Unofficial, no published limit. |
| Steam Web API | 1 s (existing) | 3,000 / 5,000 | 50,000 / 90,000 | Steam's published key quota is 100,000 per day. |
| Steam store | existing bucket | 300 / 600 | 2,000 / 4,000 | Community-reported about 200 per 5 minutes; may change. |
| SteamSpy | existing bucket | 300 / 600 | 2,000 / 4,000 | The service documents its own per-second limit; the build cites it. |
| IGDB | existing bucket | 2,000 / 4,000 | 20,000 / 40,000 | Documented 4 per second. |
| HowLongToBeat | existing bucket | 200 / 400 | 1,500 / 3,000 | Unofficial; slow on purpose. |

A "sync" or "run" means one task execution: one Celery task run for a platform
sync or one batch of an enrichment job.

### Resuming a capped run
When a run ends `partial`, every title already fetched is committed (writes are
saved in small groups, as Steam sync does today). Each game stores a "last
fetched" time per service. The next run orders games by oldest "last fetched"
first, games never fetched going first. So a library bigger than one day's cap
is covered across days and every title is eventually reached, with no title
starved. The same rule applies to the enrichment jobs that already track an
"enriched at" time.

### Outcome model
```
guarded_call(service, request) -> response, or raises CallBlocked(reason)
reason in {daily_cap, sync_cap, throttled, paused, breaker_open, redis_unavailable}
```
Clients translate `CallBlocked` into `partial`, `throttled` or `paused`. Only an
authentication rejection from the service becomes `sign_in_failed`. New
user-facing text for each outcome is added to `services/sync_messages.py`, and
only the sign-in text is in the failed-sign-in list.

### Security and privacy notes
- The User-Agent and logs carry no tokens, gamertags, Steam IDs, emails or
  hostnames. Error text keeps passing through the existing sanitiser.
- Counters store only a service name, a date and a number.
- Limits are plain settings, not credentials.

---

## 4. Implementation plan

Each phase is its own small PR, tests first. Phase 2 does not depend on Phase 1
and ships first, because it fixes the most harmful bug.

### Phase 1a — Counts, caps, state, settings
**Goal**: tested `services/call_policy.py` with day and sync counts, caps, pause
state and settings with ceilings; not yet used by any client.
**Changes**: `backend/services/call_policy.py`, `backend/config.py`,
`.env.example`. Limits are read straight from the environment by
`call_policy.py` (24 values from one table) instead of 24 fields in `config.py`.
Only the Xbox gap uses a capacity-1 bucket here; PSN and Nintendo keep theirs
until their own phases. The database change for resuming (a
`platform_fetch_log` table: user, service, game, last fetched at, with an
Alembic migration) moves to Phase 3, where Xbox first writes and reads it.
**Test plan**: caps stop calls; counts expire; capacity-1 bucket gives a real
gap; settings above the ceiling are clamped with a warning; Redis down fails
closed for platform services and degrades for metadata.

### Phase 1b — Retry, backoff, breaker
**Goal**: `guarded_call()` with Retry-After (via `penalize`), jittered backoff,
escalating pause and the breaker.
**Test plan**: Retry-After honoured and bounded at 15 minutes; backoff within
bounds with a fixed random seed; three throttles in a row raise the pause step;
auth rejection never retries; breaker opens, waits, allows one trial, closes.

### Phase 2 — PlayStation sign-in outcome fix (ships first)
**Goal**: a budget stop or a 429 never marks the PSN sign-in failed.
**Changes**: replace the message-text list with the outcome; narrow the
catch-all in `services/psn.py` that turns every exception into "code stopped
working", after a short spike on how PSNAWP reports a 429 and its headers; new messages in `sync_messages.py`; Settings shows the status.
**Test plan**: budget stop and a 429 leave the account signed in and the daily
sync on; a real rejected code still marks it failed; an unreadable token maps to
`sign_in_failed`.

### Phase 2b — Leftovers from Phase 2
Phase 2 shipped the typed stops (`PSNThrottled`, `PSNBudgetStopped`,
`PSNUnavailable`), used by the sync, linking and the PS Plus catalog sync. Still
to do: replace the message-text list (`TOKEN_EXPIRED_MESSAGES`) with a stored
outcome, show the status in Settings, and add a test that an unreadable stored
token maps to `sign_in_failed`.

Built (2b): `platform_accounts.sync_outcome` (migration 0082) stores how the
last sync ended: `ok`, `partial`, `throttled`, `paused`, `sign_in_failed` or
`error`, beside the message. Every sync path records it through
`sync_state.record_result`; a call-policy stop maps through
`sync_state.outcome_for_stop` and is never `sign_in_failed`. The daily sync, the
Library sources card and the Settings Reconnect buttons read the outcome, not the
message text. An unreadable stored token records `sign_in_failed`. Existing rows
are filled once from their message by the migration (the old list survives only
as `LEGACY_SIGN_IN_MESSAGES` for that). The platform list API returns
`sync_outcome`.

### Phase 3 — Xbox
**Goal**: Xbox calls are paced, capped, counted and handle 429.
**First**: a short spike on how `xbox-webapi` reports a 429, its headers, and
any automatic retry; note the result in this spec.
**Changes**: the library request hook, `services/xbox.py`, `services/xbox_sync.py`,
resume order from "Resuming a capped run".
**Test plan**: 404 counts but is not an error; 429 waits and retries; repeated
throttles end the sync as `throttled`; a capped run ends `partial` with data
kept, the next run continues, and every title is eventually covered; no silent
drops.
**Built** (spike result: `Session.request` is the single request path; it returns
the raw response and neither raises nor retries on 429): the guard is attached to
the one client (`xbox.guard_session`), not patched into the library. Capped,
rested or throttled runs import every listed title, record only titles read in
full in `platform_fetch_log` (migration 0080), and store a message outside
`TOKEN_EXPIRED_MESSAGES`. Server errors and slow-downs show as "unavailable"
or "throttled"; only a rejected sign-in reads as expired. No Celery time limit
is configured, so a 15-minute run is not cut short. Linking an Xbox account reads one profile
request outside the caps (the sign-in check still runs), so a rest after a slow-down never
makes linking fail.

### Phase 4a — PlayStation onto the shared policy
Move the caps to the shared counter, keep
the 15-minute budget. **Tests**: one counter only; cap gives `partial`.
**Built**: every PSN request (library, trophies, catalogue pages) asks
`psn_rate_limit.before_request` first (15-minute budget, then day cap, sync cap,
rest and breaker) and is counted once in each window. Slow-downs and outages feed
the same streak and rest steps as Xbox. Difference from the plan: PSN's two lists
(played titles and trophy titles) are matched by name, so a half-read pair would
leave games without trophies; a stop therefore ends the sync with nothing imported
(`budget_stopped` or `throttled`) instead of `partial`, and the next run starts again.
A typical library needs far fewer requests than the 60-per-sync default. A library
that needed more requests than the sync cap would stop at the cap on every run and never
progress; if that ever shows up, the fix is a resumable fetch like Xbox's, not a higher
cap. Linking a PlayStation account stays outside the caps (one sign-in check, still
counted), like Xbox linking.

### Phase 4b — Nintendo
Move to the shared policy and to fail closed. The `nintendo_moon` bucket keeps capacity 2 only if a test shows two calls in a row stay within the 9 s average; otherwise it moves to capacity 1. **Tests**: Redis down refuses calls
(behaviour change); cap gives `partial`; 429 pauses.
**Built**: the `nintendo_moon` bucket is gone. Every request goes through one wrapper
(`nintendo._call`): the shared caps, rests and breaker, then a 9 s gap on a one-call
bucket (capacity 1, because capacity 2 would let two calls go back to back, which
averages 4.5 s, not 9 s). With no Redis nothing is sent. A 429, outage or dropped
connection feeds the shared streak; the token request no longer reads any HTTP error
as a stopped link (only a rejection does), so a slow-down can no longer mark the link
as needing to be redone. Differences from the plan: a stop ends the sync with nothing
imported (the daily summaries are summed per title, so a half-read set would
under-count) instead of `partial`; linking is counted but not paced or refused by the
caps (three calls, once, started by a person), and a link that would sit behind a sync
no longer waits for it. The history diagnostic is counted too and reports "not reached"
when held back, and says "unknown" (not "no play data") whenever any ask got no answer.
Link requests are counted but do not feed the slow-down streak, and a link can go out during a rest.

### Phase 4c — Steam
Move the existing 429 handling onto `guarded_call`. **Tests**: existing Steam
tests keep passing; day cap stops a sync as `partial`.

**Built (Steam Web API)**: every api.steampowered.com request goes through
`api.steam._steam_get`: the `steam_web` bucket still paces it and keeps room for a person
waiting, and the shared guard adds the per-sync and per-day caps, Retry-After, jittered
backoff, rests and the breaker. A person waiting gets one attempt. A 403 or 404 is an
answer, not a sign-in failure. Three failures in a row (any mix of 429 and 5xx) rest the service for an hour, so a few app ids that always answer 500 could pause achievements for the rest of a sync; Steam normally answers an unknown app with 400 or 403, which are answers here. A total that could not be checked against the live list (a cap landed between the two calls) is never saved for that game. A stopped sync keeps going without Steam calls, so
playtime still updates, stored achievements are left as they were, and the account shows
a plain "skipped some achievements" message. The old 60-second cap on a stated wait is
replaced by the shared 15-minute rule (longer waits rest the service). Games are always
visited in the same order, so a library larger than the sync cap would leave its tail
without achievements every run; the default of 3,000 is far above a typical library.

### Phase 5 — IGDB, HowLongToBeat, Steam store, SteamSpy
Existing chokepoints call the policy. **Tests**: each chokepoint counts, honours
Retry-After and stops at its cap; enrichment resumes by oldest "enriched at".

Phase 5 is built one service at a time. Each service is its own PR.

**Built (IGDB)**: every IGDB request passes through `api.igdb._post`: the `igdb` bucket
still paces it and keeps room for a person waiting, and the shared guard adds the caps,
Retry-After, jittered backoff, rests and the breaker. A task that enriches in bulk runs
inside `call_policy.metadata_run()`, so its calls share one per-run allowance; a request
outside a run is limited by the daily cap alone. A call the policy holds back raises
`call_policy.HeldBack`, a `RateLimitTimeout`, so every existing caller already stops
cleanly and stamps nothing. A server error that persists is no longer returned as an empty list, which reads as "no matches": three failures in a row rest the service for an hour and the call is held back, and a single exhausted run of attempts is raised as `IgdbUnavailable`. The add-from-IGDB and search routes answer 502 for an outage and 503 for a held-back call, and say when the service is resting. An ingest task that is held back ends as `held_back` instead of retrying in five minutes.
Known gaps, for a later change: post-sync enrichment and the enrichment command run outside a run, so only the daily cap limits them; a second 401 after a fresh token is not stopped early; a 400 or 403 still reads as "no matches" in non-strict mode.

**Built (HowLongToBeat)**: every search goes through `api.hltb._guarded_search`: the `hltb` bucket
still paces it, and the shared guard adds the caps, backoff, rests and the breaker. The library
loads the site's home page, its script and a token before a search (newer versions keep the first
two for an hour), so a search is two to four requests. It is counted as four, on purpose, so the
caps stay on the safe side whichever version is installed (five by id, which also loads the game
page). With the defaults of 200 calls a run and 400 a day that is at most 50 searches a run and 100
a day, far fewer than before, so a large library fills in over several days. A fork can raise
these up to the fixed maximum. The extra requests are counted once a search returns, so a run can
pass its cap by up to three calls. The library returns nothing when a request fails, which used to
read as "not listed" and stamp the game as checked; it is now retried, and if it keeps failing it
is raised as `HltbUnavailable` so the game is retried later (a pasted link read by id is the
exception: a failure there still reads as "no game found", is never stamped and is not retried).
The enrich, enrich-all and manual-match routes answer 502 for an outage and 503 for a held-back
call; enrich-all returns what it gathered. A held-back search is a `HeldBack` like IGDB's.

**Built (Steam storefront, SteamSpy and reviews)**: the storefront search, app details and review
requests (`steam_store`) and the SteamSpy tag lookup (`steamspy`) go through `services/store_calls.py`.
The service's own bucket still paces each attempt and keeps room for a person waiting (one attempt);
the shared guard adds the caps, Retry-After, backoff, rests and the breaker. The three storefront
calls share one daily count. A call the policy holds back raises `HeldBack`, so the existing callers
stop and leave the game unstamped. A lookup that keeps failing (server errors, dropped connections)
is held back too instead of returning "nothing found": before, a SteamSpy outage was stored as "checked,
no tags" and the game was never asked again. A missing game (404) is still an answer; any other refusal (a block, a bad request) is a failure too. A review call
that keeps failing is a failed call for that game (`SteamReviewsError`). The 429 handling of the review
fetch and the dataset pull is replaced by the shared rules, so `SteamRateLimitError` is removed. The
Steam feature and review jobs and both dataset pulls each run inside one allowance, and a pull that
is held back records why in its status (`stopped_reason`) so it never looks like a person cancelled it. Enrichment keeps its
existing order of work; resuming by oldest "enriched at" is not changed here.

### Phase 6 — User-Agent
`services/http_identity.py` used by IGDB, HLTB, Steam and Xbox session headers;
the repository URL is a setting. Nintendo (and PSN if it is set inside the
library) documented as exceptions. **Tests**: the string has no personal data
and follows the format; Nintendo's string is unchanged.

**Built (User-Agent)**: `services/http_identity.py` builds `NextGame/<version> (+<repository URL>)`
from the app version and `NG_CALLS_USER_AGENT_URL` (default: this repository; an unusable value, such
as one with a login, spaces or a non-http scheme, falls back to the default with one warning). It is
sent by IGDB (queries and the token request), the Steam Web API, the Steam storefront, SteamSpy and
review calls, Xbox (added to every guarded session request) and HowLongToBeat (the library keeps one
class-level string for all its requests; it is replaced with this one, and a library version without
it is left alone). Documented exceptions: Nintendo, which only answers a caller that looks like the official app;
PlayStation requests that the PSNAWP library builds with its own string (the PlayStation Plus
catalogue call is built here and sends ours); and the Xbox sign-in, token-refresh and linking
calls, which xbox-webapi's own session makes against Microsoft sign-in hosts.
The version constant must equal the one in `frontend/package.json` (and is the API's reported version);
a test fails when a release changes one and not the other, and skips when `frontend/` is not present. Other requests (Game Pass catalogue, image checks, embeddings) are not
platform calls and are unchanged.

### Phase 7 — Visibility and docs
Status section, Settings line, `docs/platforms.md`, README note,
`docs/commands.md` entry. **Tests**: status output lists every service with its
count and state; the help text and its example exist; docs build rule (no
personal paths) passes.

Built (7a): `next-game status` ends with a "Platform calls today" section, one
line per service with today's calls, its daily cap and `ok`, `slowed` or
`paused until HH:MM UTC` (from `services/call_usage_cli.py`, which reads
`call_policy.usage`; counts and fixed words only). It only reads, shows
"not available right now" instead of failing, and does not start the app.
`docs/platforms.md` has a section on unofficial routes and the limits, the
README links to it, and `docs/commands.md`, `.env.example` and the User-Agent
notes are brought up to date.
Built (7b): `GET /api/platforms/call-usage` returns the same rows (label,
calls today or null, daily cap, state, when a rest ends) and Settings →
Platforms shows them in one expandable line under the platform list
(`components/CallUsageLine.tsx`). A count that cannot be read shows as "?",
never zero; a failed load shows nothing.

---

## 5. Open questions

Each has a recommendation in plain words.

- [ ] **How slow and how many calls?** Xbox waits 3 seconds between calls and
      makes at most 300 per sync and 600 per day; larger libraries finish over
      several days. Recommendation: accept; slower is safer for an account you
      cannot replace.
- [ ] **Where do you see the usage?** A section in the existing status output
      plus a Settings line, with no new command. Recommendation: accept.
- [ ] **How long does a service rest after being told to slow down?**
      Recommendation: follow the service's own wait time if it gives one,
      otherwise rest 1 hour, then 6 hours, then until the next morning
      (your local time).
- [ ] **Can a manual Sync press override a rest?** Recommendation: never when the
      service asked us to slow down; once per cool-down when the app itself
      paused after errors.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft | Claude |
| 2026-12-26 | Phase 1b: a rest after repeated slow-downs lasts the longer of its step and the wait the service just stated (never over a day), the safer reading of "ends sooner"; a stated wait is never shorter than 1 s | Claude |
| 2026-12-26 | Phase 3: Xbox on the shared rules, fetch log table and resume order built | Claude |
| 2026-12-26 | Phase 4a: PSN on the shared rules; a stop ends the sync with nothing imported rather than partial | Claude |
| 2026-12-26 | Phase 4b: Nintendo on the shared rules, fails closed, 9 s one-call gap, slow-downs no longer read as a stopped link | Claude |
| 2026-12-26 | Phase 4c: Steam Web calls on the shared rules; stops keep playtime and skip achievements | Claude |
| 2026-12-27 | Phase 5a: IGDB requests on the shared rules; a persistent server error is no longer read as "no matches" | Claude |
| 2026-12-27 | Phase 5b: HowLongToBeat searches on the shared rules, counted as the requests they make; a failed search is no longer read as "not listed" | Claude |
| 2026-12-27 | Phase 5c: Steam storefront, SteamSpy and review calls on the shared rules; an outage is no longer stored as "no tags" | Claude |
| 2026-12-27 | Phase 6: descriptive User-Agent for every client that can choose one; Nintendo and PlayStation documented as exceptions | Claude |
| 2026-12-28 | Phase 7a: platform call usage in `next-game status`; docs and README note on unofficial routes and limits | Claude |
| 2026-12-29 | Phase 2b: stored sync outcome replaces the message-text list; Reconnect only after a failed sign-in | Claude |
| 2026-12-29 | Phase 7b: platform call usage line in Settings → Platforms | Claude |
| 2026-12-25 | Review fixes: 3 s Xbox gap, resume order, ceilings above defaults, named settings and fixed numbers, auth errors immediate, library hook required, PSN fix first, phases split | Claude |
