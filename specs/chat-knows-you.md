# Spec: Chat that knows the player and looks up games

> **Status**: `review`
> **Area**: `full-stack`
> **Last updated**: 2026-12-25

---

## 1. Problem / motivation

A player asks the chat about a game someone recommended to them: "what do you
think, and where can I find or buy it?" The game is a long-running series with
many entries (original games, sequels, a remake collection, and an online
spin-off). Today's reply is poor and contradicts itself in one paragraph:

- It says it has no information about the library or wishlist.
- In the next sentence it says the game is not in the library or wishlist.
- It says it found nothing in the catalog lookup, then suggests "a game store
  or digital platform".

Three separate gaps sit behind that one reply.

1. **Series blindness.** The title lookup (`resolve_library_games`,
   `resolve_catalog_game` in `services/chat_grounding.py`) matches one name
   against names. It has no idea that "Phantasy Star" is a series, that the
   catalog holds several entries of it, which release years they have, or
   which of them the player owns or wishlisted. When a lookup finds nothing
   the model is handed an empty block and improvises. The same confusion
   existed in the add-game search: a lookup that failed (revoked token, rate
   limit, outage) came back as an empty list and was shown as "Nothing
   found" (fixed in PR 445, which added a strict mode that raises
   `IgdbUnavailable` and a "Couldn't reach IGDB" message). The exact failure
   behind the original search was never confirmed. The rule that fix
   established applies here too: **a failed lookup is never reported as
   "not found"**.
2. **No picture of the player.** The chat reads the library facts per
   question, but there is no compact, checked summary of what is actually
   known about the player's taste, platforms and habits, so it cannot say
   "this fits you because ..." without guessing.
3. **No way to answer "where do I get it".** The catalog stores which platforms
   a game was released on (`Game.igdb_platforms`) and the app syncs
   subscription catalogs, but the chat never combines them into an answer, and
   it has no honest way to say what it cannot know (price, delisting, used
   physical copies).

The target answer is: identify the series, ask which entry was meant when it
matters, list each entry with year, whether the player owns it, a fit
assessment with real reasons, and where each can be obtained on the platforms
the player has, with sources and with a clear statement of what could not be
checked.

This spec follows the standing rule of this project: **state only what we can
get correct data for. If we cannot, change the approach. Never guess.** Every
line of the target answer is classified in section 3 as "can state", "can
state with a date" or "cannot state", and the design only includes the first
two.

---

## 2. Requirements

### Must-have
- [ ] A question that names a game or a series is answered from structured
      facts computed by the backend, never from the model's memory. The
      contradiction above becomes impossible: ownership, wishlist and catalog
      status each come from one lookup and are written by code, not by the
      model.
- [ ] **Series resolution.** A named series resolves to every entry we know
      about (catalog plus library plus wishlist) that is **linked to the
      series by id**, with release year, platforms it was released on, and for
      each entry whether it is owned (on which platform), wishlisted, or
      neither. Ports and remasters that point at a parent
      (`igdb_version_parent`) are grouped under it, not listed twice.
- [ ] **Stem matches are possible matches only.** A game found only because
      its name shares words with the series is shown under "possible match",
      is not counted in "N entries I know about", and gets no owned, wishlist,
      fit or availability statement. If the Phase 0 spike finds no usable
      series id, Phase 1b ships with stem matching only and every entry is a
      possible match.
- [ ] **A failed lookup says so.** A lookup that could not reach its source
      (error, rate limit, cap, off, offline) is reported as "could not reach
      <source>" and is never turned into "not found" or "no results". Online
      lookups use the strict IGDB mode from PR 445 (`strict=True`).
- [ ] **Honest completeness.** The answer says "entries I know about" and the
      count, and says when the list may be incomplete (catalog only, online
      lookup off or unavailable). It never says a game "does not exist" or "is
      not available"; it says "not found in my saved catalog" or "not found on
      <source> when I looked on <date>".
- [ ] **Ambiguity question.** When a series name matches several entries and
      nothing says which one was meant, the chat shows the series list and asks
      which entry was recommended, using the existing question-and-chips
      mechanism (`services/chat_questions.py`). A specific entry named in the
      question skips the question.
- [ ] **Where to get it**, per entry, on the player's own platforms:
      released-on platforms from IGDB, the player's linked platforms, and the
      player's subscription tiers (`UserProfile.has_gamepass`,
      `gamepass_tier`, `has_ps_plus`) against the synced subscription catalog,
      each with the date of the last sync. A store link only when it can be
      built from stored data (for example a Steam app id).
- [ ] **A fixed "could not check" line** whenever price, current sale status,
      delisting, or physical or second-hand availability would matter and was
      not looked up. This is written by code, always present when relevant.
- [ ] **Fit assessment with honest reasons.** Per entry, a band
      (`Strong fit`, `Good fit`, `Mixed`, `Not enough to say`) derived from the
      existing ranker's strength (see `enhanced-recommendations.md` and
      `recommendations-outside-library.md`, which already scores catalog games
      that are not owned), with reasons drawn
      only from facts that cleared the coverage floors in section 3. When the
      floors are not met the band is `Not enough to say` and the reason says
      what is missing.
- [ ] **Profile card** the chat can read: a compact, deterministic summary of
      what is known about the player, with a coverage floor per line, visible
      to the owner in Settings, with a per-line hide switch and a small area
      of owner-written notes. The card is the only personal context the chat
      reads about taste.
- [ ] **Online lookups are bounded and visible** (Phase 4): the app, not the
      model, calls a short allow-list of sources; only game titles or catalog
      ids leave the machine; one-click off; every online fact in an answer
      names its source and date; offline falls back to stored data with a
      stated reason.
- [ ] Tests first for every phase. A golden transcript for the series question
      is the acceptance test of Phase 1b.
- [ ] Any new CLI command or option gets help text with an example in the same
      PR (project rule).

### Nice-to-have
- [ ] A model-written closing paragraph ("what I would do") built only from
      the facts above and checked by the existing numeric validator
      (Phase 6).
- [ ] A web search API as an extra, opt-in source (Phase 5, only on the
      owner's say-so).
- [ ] A `next-game data` subcommand to print the profile card.

### Out of scope
- Giving the model a free browsing or search tool.
- Prices, "on sale", or "delisted" for any store other than Steam. No source
  we can keep correct exists for the others.
- Second-hand or physical-copy availability and market prices.
- A hand-maintained list of subscription catalogs the app does not already
  sync (for example older-game catalogs of a console subscription).
- Sending the library, ratings, playtime, wishlist, profile card, or any other
  personal data to any outside service, ever.
- Multi-user profiles (the app is single-user; see `multi-user.md`).
- Changing the ranker itself. This spec only reads it.

---

## 3. Architectural considerations

### 3a. What each part of the target answer needs, and whether we can state it

| Part of a good answer | Source | Verdict | Rule |
|---|---|---|---|
| The series and its entries, years | `Game` rows linked by a new series identifier from IGDB (Phase 1a), plus `release_year` and `igdb_version_parent` | Can state, as "entries I know about" | Show the count; flag when catalog only |
| A name that only looks like a series entry (shares a title stem, no series id) | Title match | **Cannot state as fact** | Shown as "possible match", left out of the count, no ownership or availability claims |
| Which entries the player owns or wishlisted | `UserGame` and wishlist rows joined by `Game` id | Can state, for id-linked entries only | Written by code; never from a title match |
| Platforms an entry was released on | `Game.igdb_platforms` (IGDB) | Can state | Label "released on" (not "available now") |
| Platforms the player has | Linked accounts and `UserGame.platforms` | Can state, with the last-sync date per platform | Switch history before pairing is not recorded; say so when relevant |
| Included in the player's subscription | `SubscriptionCatalogEntry` for the tiers the player says they have | Can state with a date | "In the catalog as of <sync date>"; catalogs rotate |
| Steam store page, price, sale, removed from sale | Steam store call the app already makes (Phase 4) | Can state with a date, Steam only | Stored link needs only the app id; price needs a live call. Price is requested for one **store region, a setting** (default: the app's configured country, never inferred from anything personal) and printed with its currency and region; without a region setting, no price is shown |
| Other stores, prices, delisting | none | **Cannot state** | Fixed "could not check" line, never a guess |
| Physical or second-hand | none | **Cannot state** | Omitted; the "could not check" line covers it |
| Fit with the player's taste | Ranker over library, ratings, playtime | Can state when floors are met | Band plus reasons; else `Not enough to say` |
| Which entry is the best place to start | Fit bands, release order, and what the player already played of the series | Can state only as "by fit" or "by release order", both shown | Never one hidden judgment; the two routes are labelled |
| "You would like it because you loved X in the past" | Library and rating facts | Can state only for facts that exist and clear the floors | Never from inference about unrecorded play |
| Anything remembered from the model's own training | model | **Cannot state** | The model never supplies a game fact |

### 3b. Design decisions

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Who writes the facts | Model, given facts | Code writes the answer card; model optional | **B** | Same as `chat_picks.py`: a 7B local model contradicts itself (a reply that says both that it has no library information and that the game is not in the library). Facts are deterministic; the model, if used at all, adds a validated sentence (Phase 6). |
| Series identity | Match on title words | Store IGDB's series (collection/franchise) ids on `Game` | **Both, in order** | Title matching is the fallback and is what fails on spin-offs with the same stem. Stored ids are exact. Needs one migration and a backfill (`backfill_platforms` precedent). IGDB field names are confirmed in the Phase 0 spike before the migration is written. |
| Where the series list comes from | Live call each time | Stored catalog first, live call only to fill gaps (Phase 4) | **Stored first** | Cheap, works offline, no personal data leaves; the live call is a bounded refresh. |
| Internet for the model | Free web tool for the model | The app performs bounded lookups and passes results as facts | **App lookups** | See 3c. |
| Fit score | New score in the chat | Reuse the ranker's score and reasons | **Reuse** | One source of truth with Discover and the picks; floors and cold-start behaviour already exist (`COLD_START_SEEDS`, honest empty-library notes). |
| Fit display | 1 to 5 stars | Bands, plus "Strength N%" where the picks already show it | **Bands** | Stars imply precision the data cannot support, and would disagree with the picks' wording. |
| Band thresholds | Invented cut-offs | Cut-offs taken from the ranker's own calibration output (`data recs-compare`, calibration report) | **Calibration** | A band must mean something measured. Proposed start: `Strong` at or above the strength the picks already call strong, `Good` from the median strength of games the player went on to play, `Mixed` below that, `Not enough to say` whenever the ranker's cold-start or floor rules apply. Phase 3c records the final numbers in this spec, with the calibration run they came from. If calibration data is too thin, only `Not enough to say` and the strength the picks already show are used. |
| Profile card storage | Stored text the model keeps updating | Computed on demand from rows, cached, plus owner notes stored | **Computed** | Cannot drift from the data; "owner-visible" is then a view, not a second copy. Only the hide switches and the notes are stored. |
| Where owner notes go in the prompt | As facts | As quoted statements: "You told me: ..." | **Quoted** | They are the owner's words, not verified data, and must never become a claim about taste or numbers. |

### 3c. Internet access: options compared

| | A. App does bounded lookups (recommended) | B. Free web tool for the model | C. A plus an optional search API |
|---|---|---|---|
| How it works | Code decides what to fetch from a short allow-list (IGDB, Steam store, stored subscription tables), validates and stores results, hands the model or the answer card facts with sources | The model is given a search or browse tool and decides what to read | A, and for questions the allow-list cannot answer, a search API returns titles, URLs and snippets that are shown as quoted, cited links only |
| Reliability with the project's local 7B model | High: no tool calling needed (the existing grounded-chat spec already rules out depending on the model for JSON or function calls) | Low: tool calling is unreliable on this size of model | High for the A part; snippets are not summarized into facts |
| Privacy | Only titles or catalog ids leave the machine | The model composes the query and may include anything in its context, including the library and the profile card | Same as A plus the query text goes to a search company |
| Prompt injection from pages | Page text never reaches the model: only typed fields from known APIs | Page text goes into the model's context; a hostile page can steer it | Snippets are shown to the owner as links and quotes, never fed back to the model as instructions or facts |
| Cost and forks | Calls counted and capped; a fork inherits the caps | Unbounded by construction | Needs a key; metered |
| Correctness | Each fact has a source and date | The model may misread or invent | Snippets can be wrong or old; shown as "a page says", never as our fact |
| Effort | Medium | High, and risky | A plus small |

**Recommendation: A now, C only if the owner wants it after seeing A.** B is
rejected: it cannot satisfy the truthful-data rule, the privacy rule, or the
prompt-injection rule at once.

### 3d. Privacy and settings

- **What may leave the machine**: a game title, an IGDB id, or a Steam app id,
  and nothing else. No library, ratings, playtime, wishlist, profile card,
  owner notes, platform list, subscription tier, or conversation text. This is
  enforced by one function that builds every outbound query from a `LookupKey`
  (title or id only), and by a test that fails if any other type reaches an
  outbound client. A title typed in chat is untrusted input into an IGDB query:
  it is length-limited, stripped of control characters, and escaped with the
  helper the IGDB search already uses (`igdb_match.search_term`, as in
  `search_igdb_candidates`). A test sends quotes, semicolons and newlines.
- **Setting**: `chat online lookups`, one switch for the allow-listed sources
  (IGDB, Steam store), plus a separate switch for a search API (default off,
  needs a key). A switch in the `next-game` tool mirrors it
  (`next-game chat-lookups on|off|status`, see Phase 4) with help and an
  example. Off means no outbound call is made
  from chat at all.
- **Visible**: an answer that used an online source says so and names the
  source and date ("from IGDB, 25 Dec"). Settings shows today's chat lookup
  count against the cap.
- **Default**: see open question 2. IGDB and the Steam store are already used
  by the app for enrichment, so a title-only lookup adds no new third party.
  Three things are stated plainly rather than hidden: (a) a lookup also
  reveals the machine's IP address and the app's User-Agent to that service;
  (b) a chat lookup sends a title the player just typed (it could be a gift),
  not only titles from their own library; (c) a fork needs its own IGDB
  credentials. The Phase 4 PR adds a line on all three to the README privacy
  section.

### 3e. Rate limits, caching, forks

- Chat lookups use the interactive lane of the existing limiter and, once it
  exists, the shared call policy from `platform-call-safety.md`
  (`guarded_call()`, per-day cap, 429 and Retry-After, breaker). Phase 4 does
  not start until that policy's Phase 1a has merged, or else it uses the
  existing `rate_limiter` with the same setting names so the move is a rename.
- Chat calls count against the same per-service daily caps IGDB and the Steam
  store already have in the policy spec, so chat cannot starve background
  enrichment. The chat caps below are lower sub-limits inside those caps, not
  a second budget: at most 3 lookups per message, 50 per day (ceiling 200, and
  never above what the service cap leaves), at most 1 live series refresh per
  series per 7 days. All are settings with a default and a higher ceiling (the
  same clamp-and-warn rule as the policy spec).
- Cache: series lists 7 days; Steam price and sale status 6 hours; a "not
  found" result 1 hour (so a typo is not retried in a loop). Every cached
  fact keeps its fetch date, which is what the answer prints.
- A fork inherits all of this. Lookups identify themselves with the shared
  descriptive User-Agent from the policy spec.

### 3f. Prompt injection

- Fetched text is never placed in a prompt as free text. Only typed fields
  (name, year, platform list, boolean, number, URL built by code) are used.
  The existing `clean_fact_text` and `_safe` helpers still apply to the one
  free-text field already used today (the IGDB description, which is
  third-party text and already treated as untrusted).
- Search-API snippets (Phase 5) are never sent to the model. They are shown as
  quoted text with the link, escaped, and labelled as from the outside.
- Owner notes are the owner's own words, quoted and length-limited, and may
  not contain instructions the answer path obeys: they only appear as "You told
  me: ..." and are not placed in the system prompt.
- Links shown in answers come from code (stored ids, app ids) or from the
  allow-list; a URL from an API field is only shown if its host is on the
  allow-list.

### 3g. The profile card

Computed from existing rows, shown in Settings under a page named for what it
is ("What the assistant knows about you"), and the only taste context the chat
reads. Each line has a **coverage floor** below which it is not produced, and
a **hide** switch. Numbers below are proposed defaults, all settings, and are
to be tuned against the owner's real library in Phase 3 (the spec records the
final values).

| Line | Built from | Floor (proposed) | Below the floor the card says |
|---|---|---|---|
| Platforms you play on | Linked accounts and owned games per platform, with last sync date | at least 1 synced game on that platform | the platform is not listed |
| Where games came from per platform | Same, with coverage note (for example "history starts when the account was linked") | linked account exists | nothing claimed about earlier play |
| Genres and themes you play most | Playtime by genre | 15 or more games with playtime and 50 or more total hours; a genre needs 10 percent of hours | "Not enough play history to name favourite genres" |
| Era you play | Release years of played games | 20 or more played games with a release year | not produced |
| Games you rate high or low | Your own ratings | 10 or more rated games; shown as counts, not a taste claim | "Few ratings so far" |
| Games you finished | Completion evidence the app records | only games with recorded evidence; count shown with "recorded" | not claimed |
| Series you have played | Library names grouped by series id | at least 1 played entry (more than 0 minutes) | not produced |
| Backlog and wishlist size | Library and wishlist | none (a count) | n/a |
| Subscriptions you said you have | `UserProfile` flags | set by you | not listed |
| Chat feedback | Thumbs and "this is wrong" counts (chat learning) | counts only; never turned into taste | not produced |
| Notes you wrote | Owner free text | up to 10 lines, 200 characters each | empty |

Rules: no line states a reason, a feeling or an opinion about a game the
player did not record; a hidden line is absent from the chat's view and from
the fit reasons; clearing all notes or hiding all lines is one click; the card
is rebuilt on demand, so a changed library changes it. The card is capped at
about 250 tokens when given to the model.

### 3h. Offline and failure behaviour

| Situation | Behaviour |
|---|---|
| Online lookups off | Answer from stored data; one fixed line: "Online lookup is off, so this uses saved data from <date>." |
| Offline or source unreachable | Same, with "I could not reach <source>." No retry loop; the breaker applies. |
| Daily cap reached | Same, with "Today's lookup limit was reached." |
| Series not found at all | "I could not find this in my saved catalog" and, when lookups are on, "or on IGDB when I looked on <date>", then a question for a different spelling. Never "no information about your library". |
| Model off or busy | The answer card is code only, so it still works. This is a new property: the card needs no model. |

### 3i. How this fits the existing chat specs

- **Question precedence** (`grounded-chat-picks.md`): the gift, buy and play
  clarifying questions are skipped for messages that name a series. Here the
  rule is explicit: if a series resolves to more than one entry and none is
  named, the "which entry" question is the only question this turn. At most
  one clarifying question per turn and one round per topic per thread, as
  today. The existing gift or play question never fires on the same turn.
- **Profile answers**: the picks module already computes profile answers
  (totals, genres, ratings gaps). After Phase 3 those answers read the profile
  card, which becomes the single source of truth, so a hidden line stays hidden
  everywhere and the two cannot disagree.
- **Glossary** (`chat-visible-grounding.md`): series resolution runs before the
  glossary and the unrecognised-filter note, so a series name is no longer an
  "unknown word". The glossary still handles nicknames that map to nothing.
- **Feedback and learning**: the answer card goes through the same thumbs,
  "this is wrong" note, "how this was counted" line and chat-learning capture
  as other answers (source `series_card`). Learning never changes a fact on
  the card.

---

## 4. Implementation plan

Each phase is one small PR, tests first (red, green, refactor). Phases 1 to 3
need no new outside calls.

### Phase 0: Prerequisites and spike (docs only, no feature code)

**Goal**: Remove the unknowns that decide the data model and the sources.

**Work**:
- PR 445 is merged: IGDB search failures are no longer shown as "Nothing
  found". The chat's online lookup reuses `search_igdb_candidates(strict=True)`
  and the same `IgdbUnavailable` handling; nothing else is needed from it.
- A short read-only spike, recorded in the change log: which IGDB fields
  identify a series (collections, franchises) and which carry store links and
  external ids; what the Steam store response says for a game removed from
  sale and for a free game; and how a Steam price response depends on the
  region (a price is only stated with its currency and region, see 3a).
  If a field we need does not exist, the matching row in 3a moves to "cannot
  state" before any code is written.

**Test plan**: none (documentation); the spike's findings update sections 3a
and 4.

### Phase 1a: Series ids stored (backend)

**Goal**: Games carry an exact series identifier.

**Changes**:
- `backend/alembic/versions/...` adds nullable `Game.igdb_series_ids` and
  `Game.igdb_series_names` (names per Phase 0), captured on the existing IGDB
  enrichment and ingest calls at no extra request cost, with a backfill
  following `backfill_platforms`, exposed in the existing `data` command group
  with help and an example.

**Test plan**: migration up and down; the parser reads the series fields from
recorded IGDB responses; backfill is idempotent and counts calls against the
IGDB cap.

### Phase 1b: Series resolution and the answer card (backend)

**Goal**: The series question is answered by code, with no contradiction and
with an ambiguity question.

**Changes**:
- `backend/services/series_lookup.py`: `resolve_series(message, db)` (stored
  ids give entries; title stems give possible matches only), `SeriesEntry` (name, year, released-on
  platforms, owned platform or none, wishlisted, parent grouping).
- `backend/services/chat_title_card.py`: renders the answer card (entries,
  owned and wishlist flags, the completeness line, the fixed could-not-check
  line). Hooked into `build_grounding` the way `chat_picks` is, as a direct
  answer.
- `backend/services/chat_questions.py`: new "which entry" question with chips
  when the series matches several entries and none is named.

**Test plan**:
- Unit: series grouping with ports and remasters; a stem-only match is a
  possible match with no ownership, wishlist, fit or availability line and is
  not counted (a spin-off sharing a stem with a game the player owns must not
  be reported as owned); ambiguity vs a named entry; completeness wording; the card never contains the strings
  "no information about your library".
- Golden transcript: a fixture catalog with five entries of one series, one
  owned, one wishlisted; the question "someone recommended <series>, what do
  you think, where do I buy it" yields the card and the question, and the
  contradiction cannot occur.

### Phase 2: Where to get it, from stored data (backend)

**Goal**: Per entry, released-on platforms against the player's platforms and
subscriptions, each with its date, plus the fixed "could not check" line.

**Changes**:
- `backend/services/availability.py`: pure function over `Game`,
  `UserGame`, `UserProfile`, `SubscriptionCatalogEntry` returning typed
  facts (`released_on`, `owned_on`, `in_subscription(source, synced_at)`,
  `store_link`).
- Card rendering for the section; one wording table for every sentence.

**Test plan**: Unit: subscription tier mapping (`GAMEPASS_TIER_SOURCES`),
stale sync date shown, no tier means no subscription claim, Steam link built
only with an app id, "could not check" line present whenever relevant and
absent when the answer is only about ownership.

### Phase 3a: Profile card service and endpoint (backend)

**Goal**: The card is computed, with floors, and readable through the API.

**Changes**: `backend/services/profile_card.py` (lines, floors, hide state,
notes; a small table or columns on `UserProfile`, migration);
`GET/PUT /api/profile/card`; the picks module's profile answers read the card
(3i). Floors are settings; a tuned floor is recorded in the change log.

**Test plan**: unit per floor (one below, one at the floor); hidden line
absent; notes length limit; notes never appear as claims; the profile answer
and the card agree.

### Phase 3b: Settings page for the card (frontend)

**Goal**: The owner can see, hide and annotate what the assistant knows.

**Changes**: a Settings section "What the assistant knows about you" with the
lines, a hide switch each, the notes area, and a clear-all control.

**Test plan**: component tests; end-to-end and accessibility check of keyboard
use and labels; the page shows the floor message for a line below its floor.

### Phase 3c: Fit bands (backend)

**Goal**: Each series entry gets a band with honest reasons.

**Changes**: `backend/services/chat_fit.py`: per-entry band from the ranker's
strength for any catalog game (thresholds from section 3b, calibration run
recorded here), reasons from visible card lines only.

**Test plan**: a library below the cold-start floor gives `Not enough to say`;
a hidden line is never a reason; band edges at and either side of each
threshold; a game not in the library is scored.

### Phase 4: Online lookups (backend, Settings, CLI)

**Goal**: Fill gaps and add Steam price and sale status, bounded and visible.

**Changes**:
- `backend/services/chat_lookup.py`: `LookupKey` (title or id only), IGDB
  series refresh and Steam store check through `guarded_call()` or the
  interactive lane, caches and caps from 3e, source and date on every result.
- Setting and CLI: a feature switch spelled like the existing `ai`,
  `daily-sync` and `lan` switches, which stay top-level
  (`next-game chat-lookups on|off|status`), with help and an example, a line in
  `docs/commands.md`, and a line in `cli-command-groups.md` recording that it
  is a switch, not a group member. It is separate from `ai`, so lookups can be
  off while the AI stays on.
- Offline behaviour from 3h.

**Test plan**: Unit: outbound-payload test (nothing but a `LookupKey` reaches
a client); caps, cache, negative cache; 429 and Retry-After honoured; offline
and off paths produce the fixed lines. Contract tests with recorded fixtures
of the real response shapes (no live calls in CI).

### Phase 5 (optional, only if the owner says go): search API

**Goal**: Cited outside links for questions the allow-list cannot answer.

Opt-in, default off, key in the secrets store, snippets shown as quoted links
and never given to the model. Its own spec revision before any code.

### Phase 6 (optional): Model closing paragraph

**Goal**: A short "what I would do" paragraph in the voice the owner likes,
without letting the model state facts.

The model gets only the card facts and the profile card; its output passes the
existing numeric and attribution validator (`_check_chat_numbers`); a failed
check drops the paragraph and the code-only card stands.

---

## 5. Open questions

For each, the recommendation is the default if the owner does not answer.

- [ ] **1. Internet design.** Bounded lookups done by the app (A), not a free
      web tool for the model (B). *Recommend A.*
- [ ] **2. Default for online lookups.** On for IGDB and the Steam store (the
      app already calls them and only a title goes out), with a clear switch
      and the source shown in answers; off for any search API. The
      alternative is off until the owner switches it on. *Recommend on, because
      the series list and Steam price are the heart of the answer and nothing
      personal is sent.*
- [ ] **3. Search API at all (Phase 5).** *Recommend defer: build A, look at
      the real gaps, decide then.*
- [ ] **4. Price and delisting.** State them for Steam only and say plainly
      "I cannot check other stores". *Recommend yes; no other source we can
      keep correct.*
- [ ] **5. Other subscription catalogs** (older-game subscription libraries
      with no sync source). *Recommend no hand-maintained list; say "I cannot
      check <subscription>" instead.*
- [ ] **6. Owner notes in the profile card.** A small free-text area, quoted
      back as "You told me". *Recommend yes, with the limits in 3g.*
- [ ] **7. Fit display.** Bands, with the existing "Strength N%" shown only
      where the picks show it. *Recommend bands, no star scores.*
- [ ] **8. Floors in 3g** (15 games and 50 hours for genres, 10 ratings, 20
      games for era). *Recommend start with these and tune on the real library
      in Phase 3.*
- [ ] **9. Dependency on the platform-call-safety spec** (still under review).
      *Recommend Phases 1 to 3 go first; Phase 4 starts after that spec's Phase 1a, or
      uses the existing limiter with matching setting names.*
- [ ] **10. Closing paragraph (Phase 6).** Worth a model call once the card
      exists, or is the code-only card enough? *Recommend decide after using
      the card for a while.*

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft | Claude |
| 2026-12-25 | Review fixes: PR 445 merged (failed lookup is never "not found"); ids not title stems decide ownership, stems are possible matches only; band thresholds; shared service caps; query escaping; privacy lines; Steam price region setting; interplay with the picks, glossary and feedback specs; smaller phases; switch placement | Claude |
