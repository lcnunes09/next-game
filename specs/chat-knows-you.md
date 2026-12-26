# Spec: Chat that knows the player and looks up games

> **Status**: `review`
> **Area**: `full-stack`
> **Last updated**: 2026-12-26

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
      model, calls a short allow-list of sources (section 3j); only game titles
      or catalog ids leave the machine; one-click off, and per source; every
      online fact in an answer names its source and date; offline falls back to
      stored data with a stated reason.
- [ ] **Reviews and general information about a game**, not only series lists
      and prices. Critic and player scores are shown as typed numbers with
      their source, count and date (for example "92% positive of 4,310 Steam
      reviews, 25 Dec"); general facts (developer, publisher, release dates,
      genres, modes, time to beat, official links) come from typed fields.
      Review text is never summarized or quoted by the model; the answer
      links to the source instead (3f).
- [ ] **Able to check more than Steam.** Prices and deals for other stores,
      and subscription membership beyond the catalogs the app already syncs,
      come from adopted sources in 3j, each with a stated store, currency,
      region, date and source name. Where no adopted source covers a store or
      subscription, the answer says "I cannot check <X>" (never a guess).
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
- Prices, "on sale", or "delisted" for any store that no adopted source in 3j
  covers. For those the answer says "I cannot check <store>".
- Second-hand or physical-copy availability and market prices.
- A hand-maintained list of subscription catalogs. Subscription membership
  comes only from the app's own syncs or an adopted source in 3j.
- Scraping store pages, or calling store endpoints that have no published
  documentation or terms (3j records which sources this rules out).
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
| Prices and deals on other stores | Price-comparison source (3j, Phase 4b) | Can state with store, currency, region and date, only for stores that source lists | "Per <source>, <store> <price> <currency> (<region>), checked <date>"; stores it does not list are named in the "could not check" line |
| Delisting or "leaving soon" on a store | Steam store response; subscription "leaving" dates from an adopted source | Can state for Steam, and for subscriptions where the source gives a date | Never inferred from a missing price |
| Critic and player review scores | IGDB rating fields, Steam review summary, price-source scores (3j) | Can state as numbers with source, count and date | Never averaged across sources; review text is linked, not read by the model |
| General game facts (developer, publisher, dates, modes, time to beat, links) | IGDB typed fields, stored HowLongToBeat, Wikidata exact-id match (3j) | Can state | Typed fields only; a Wikidata fact needs an exact id match, never a name match |
| Subscription catalogs the app does not sync | Adopted price-source subscription data if its coverage is verified (Phase 0 spike) | Can state with a date only where covered | Else "I cannot check <subscription>" |
| Physical or second-hand | none | **Cannot state** | Omitted; the "could not check" line covers it |
| Opinions, news and guides found on the open web | none adopted (see 3c, search API) | **Cannot state** | At most a cited link in Phase 5, never a fact of ours |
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

**Decision (owner, 2026-12-26): A.** B is rejected: it cannot satisfy the
truthful-data rule, the privacy rule, or the prompt-injection rule at once.
C is deferred (Phase 5), with the explanation below.

#### What a search API would add, versus the structured sources

| | Structured sources (3j) | A search API |
|---|---|---|
| Answers | Fixed questions: series, price, scores, release facts, subscription membership | Open questions: "is it worth it", news, guides, a store or shop not in 3j, a game too new for IGDB |
| Data shape | Typed fields with a name, a unit and a date; can be tested against recorded fixtures | Titles, links and snippet text; unknown quality, order set by the search company |
| Can the app state it as fact? | Yes, with source and date | No. Only "a page says ..." as a quoted, linked snippet |
| Cost | Free tiers, own keys for some (3j) | Metered per query by most providers; free tiers are small and change often, so price and quota are checked when the decision is made, not recorded here |
| Privacy | A title or id | A query string to a search company, with the same IP and User-Agent exposure as other lookups; a typed query may be a gift idea |
| Main risks | Source changes or disappears; terms that limit caching or commercial use | Spam and stale pages; snippet text carrying instructions (never given to the model); provider terms that restrict storing results or using them with AI; each fork needs its own key and quota; a gap hidden by plausible-looking links |
| Truthful-data fit | Strong | Weak by nature; acceptable only as labelled outside links |

**Trigger to revisit**: after the Phase 4 sources have been in use for about
30 days, count how often the answer card ended with "I cannot check <X>" for the
same reason (the chat feedback counts already record "this is wrong" and
thumbs; Phase 4a-3 adds a counter of "could not check" lines by reason). Revisit
when one reason accounts for a repeated, owner-visible gap (proposed: 10 or more
in a month) that no source in 3j can close, or when the owner asks. The
revisit is a spec revision with a provider comparison (price, terms on AI
use and storage, key handling for forks) before any code.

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
- **Setting**: `chat online lookups`, one master switch plus one on/off per
  allow-listed source (3j), plus a separate switch for a search API (default
  off, needs a key). Settings shows each source with its status ("on", "off",
  "needs a key"). A switch in the `next-game` tool mirrors it
  (`next-game chat-lookups on|off|status`, see Phase 4) with help and an
  example. Off means no outbound call is made
  from chat at all.
- **Visible**: an answer that used an online source says so and names the
  source and date ("from IGDB, 25 Dec"). Settings shows today's chat lookup
  count against the cap.
- **Default** (owner decision, question 2): on for IGDB and the Steam store,
  with the switch and the source shown in answers; off for any search API.
  IGDB and the Steam store are already used by the app for enrichment, so a
  title-only lookup adds no new third party. Sources added in 3j (price
  comparison, Wikidata) are new third parties that also see the machine's
  address and User-Agent, so they stay **off until the owner answers open
  question N2**.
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
  descriptive User-Agent from the policy spec; that helper arrives in the
  policy's Phase 6, so Phase 4a-1 sets its own descriptive User-Agent until it
  exists, in one place so the move is a rename.
- Per-source limits from 3j are enforced as sub-limits too (for example the
  price source's published window), and a source that answers 429 is rested
  by the breaker, not retried.
- A source that needs a key reads it from the secrets store like the other
  keys (`.env.example` and `.env.tpl` get the new variable in the same PR).
  Without a key the source is shown as "needs a key" and the answer says
  "I cannot check <X>"; the app never ships a shared key.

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

### 3j. Sources reviewed (2026-12-26)

Research was done on public documentation pages through a fetch helper; the
spec's review could not re-open them, so **every figure and term below is "as
read on 2026-12-26, to re-confirm in Phase 0"**, not only the cells that say
**not stated**. Phase 0 confirms each before code is written (a source whose terms cannot be confirmed
is dropped, not assumed). Terms can change; the spike records the date it read
them.

| Source | What it gives | Terms and limits found | Key and cost | Freshness | Can it be kept correct? | Fork safety | Verdict |
|---|---|---|---|---|---|---|---|
| **IGDB** (already used) | Series ids, release dates, platforms, genres and modes, critic and user rating fields, websites and external ids (field names confirmed in Phase 0) | A Twitch staff forum reply (Jan 2020) says the single free tier may be used commercially; formal terms are in the Twitch developer agreement (not re-read here). Rate limit: documented as 4 requests per second, the figure `platform-call-safety.md` also uses; Phase 0 cites the current Twitch developer agreement and the IGDB API docs, since the forum reply is weak evidence | App credentials already required, free | Updated by the community; new games can lag | Yes for typed fields, with a fetch date | A fork needs its own credentials (already true) | **Adopt** (core) |
| **Steam store: price, details** | Price in one region and currency, sale flag, free flag, removed-from-sale signal | The Steam Web API terms (updated 2010) allow 100,000 calls a day and say Valve may change or end the API without notice; store endpoint terms **not stated**. No key for the store endpoints | None | Live | Yes, with date and region; shape is confirmed by recorded fixtures and a contract test | Within the shared call policy | **Adopt**, Steam only |
| **Steam store: player reviews summary** | Positive share, review count, score label | A news report says the old store review endpoint was switched off on 2026-10-22 in favour of the documented `IUserReviewsService` method, which needs no key and may be cached up to 10 minutes for anonymous calls, with a lower shared rate limit (secondary source; Phase 0 confirms the live state) | None | Live, cache 10 min or more | Yes, numbers only with count and date | Rate limit shared per address; 429 respected | **Adopt**, numbers only. Review text is not read by the model |
| **IsThereAnyDeal API** | Current prices and deals by country across many stores, historical low, store and DRM, bundles, subscription membership with leaving date, Metascore in game info (Metacritic data may carry its own redistribution terms; checked in Phase 0), Steam app id as an external id | Provided "in good faith", as-is, access may be denied without notice; limit 1,000 requests per 5 minutes per verified account (planned reduction for unverified), 429 with Retry-After, working around limits causes a ban; commercial use, caching and attribution **not stated on the page read** (must be read in the full terms in Phase 0) | API key from a registered app; some endpoints need approval; cost **not stated** | Not stated; per-offer timestamps are used if present | Yes for prices as "per ITAD, store, price, region, date"; a store absent from its list is "cannot check"; subscription coverage is checked in Phase 0 | Each fork registers its own key; an unstable endpoint is marked as such in the docs and is not used | **Adopt** for multi-store price, deals and subscription membership, behind its own switch and key (Phase 4b) |
| **GG.deals API** | Prices and deals per store, hourly database | Free for personal, non-commercial hobby projects only; the source must be credited with a link on every screen that shows its data and only API-supplied links may be used; 100 records per minute and 1,000 per hour; caching **not stated** | Free key; commercial plan by contact | Hourly | Yes, with date | Non-commercial limit and the attribution rule fit a hobby fork, not a commercial one | **Leave out for now.** Same job as ITAD with a narrower licence; kept as the fallback if ITAD terms fail the Phase 0 check |
| **CheapShark API** | Deals for Steam, Green Man Gaming, Fanatical and others | Free, no key, descriptive User-Agent required; its own deal links are mandatory for tracked stores; building a cached catalog by mass requests can cause a permanent block | None | Not stated | Partial store list | Safe for forks if used one title at a time | **Leave out.** Narrower store list than ITAD, and the mandatory-links rule conflicts with showing store links built from stored data |
| **OpenCritic** | Top critic average, percent recommended | A commercial review aggregator; **no official public API page was found by two searches**, only third-party scrapers; the search was inconclusive, so Phase 0 looks again before this verdict is final | n/a | n/a | No source to cite | n/a | **Leave out.** Critic scores come from IGDB and the price source instead. Revisit only if an official API with terms appears |
| **Wikidata** | Release dates, developer, publisher, series, and the Steam app id property, as structured, public-domain (CC0) data | CC0, attribution requested not required; send a descriptive User-Agent, avoid bursts, stop on 429 and obey Retry-After; the page states these interfaces are not guaranteed stable and dumps are not current | None | Edited by volunteers; can be wrong or stale | Only via an exact Steam app id or IGDB external id match; never by name; shown as "per Wikidata, <date>" | Shared limits, no key | **Adopt as a secondary source** for general facts IGDB lacks (Phase 4c) |
| **Wikipedia article text** | Prose summaries | Text licence requires attribution and share-alike (terms page not re-read here); articles can describe a different game with the same name | None | Volunteer edited | A free-text summary cannot be checked field by field | n/a | **Leave out.** Prose cannot meet the typed-fields rule (3f) |
| **MobyGames API** | Game facts, genres, platforms | Free for non-profit use only; commercial use needs contact; 360 requests per hour and no more than one per second; caching and attribution **not stated** | Key from the profile | Recent-changes window of 21 days | Yes for typed fields | A key per fork, and the non-profit limit | **Leave out.** Adds little over IGDB and Wikidata |
| **GOG, Epic, Humble listings** | Their own store prices and pages | No published public store API with terms was found in this research; the only routes are undocumented endpoints or page scraping, both ruled out in section 2 | n/a | n/a | n/a | Undocumented endpoints can change or be blocked | **Leave out.** The price source covers these stores where it lists them; otherwise "I cannot check <store>" |
| **Xbox and PlayStation catalogs for the linked accounts** | Owned and played games (already synced), achievements | Already handled by the app's platform syncs under the call-safety policy | The linked account | At each sync | Yes, with last sync date | Existing | **Keep as is.** Catalog-wide store queries beyond the synced data are not added |
| **Game Pass, PlayStation Plus and Nintendo Switch Online catalogs** | Membership lists | Game Pass: the app already syncs a catalog (`SubscriptionCatalogEntry`); no official list API was found, only third-party wrappers, and a Microsoft Q&A thread on the topic is unanswered. PlayStation Plus and Switch Online: no official list API found | n/a | Per app sync | Existing sync only | Existing | **Keep the existing syncs.** For other catalogs, use the price source's subscription data only where Phase 0 verifies coverage; otherwise "I cannot check <subscription>" |

Sources read: the GG.deals API pages, the Steam Web API terms and the Steam
reviews documentation, a news report on the Steam reviews change, the
IsThereAnyDeal documentation, the CheapShark API metadata, a Twitch developer
forum thread on IGDB commercial use, the Wikidata data access page, the
MobyGames API page, a Microsoft Q&A thread on Game Pass, and the OpenCritic
reference page. The Wikimedia access policy page could not be loaded, so its
numbers are not used. Nothing here is a legal reading; the Phase 0 spike
re-reads each adopted source's terms for commercial use, caching and
attribution.

**Recommendation.** Adopt IGDB, the Steam store (price and review summary),
IsThereAnyDeal (own key, own switch) and Wikidata (exact id only). Leave out
OpenCritic, Wikipedia prose, MobyGames, GOG, Epic and Humble direct calls,
CheapShark and GG.deals (kept as the fallback). Keep the existing platform and
subscription syncs. Everything else is "I cannot check <X>", written by code.

**How the answer states what was checked.** A fixed "Checked" line lists the
sources actually called and their dates, and the "could not check" line lists
what no source covered or could not be reached. A source that is off, missing a
key, over its cap or unreachable is named in that line.

---

## 4. Implementation plan

Each phase is one small PR, tests first (red, green, refactor). Phases 1 to 3
add no new service (the Phase 1a backfill uses the existing IGDB cap).

### Phase 0: Prerequisites and spike (read-only, no feature code)

**Goal**: Remove the unknowns that decide the data model and the sources.

**Work**:
- PR 445 is merged: IGDB search failures are no longer shown as "Nothing
  found". The chat's online lookup reuses `search_igdb_candidates(strict=True)`
  and the same `IgdbUnavailable` handling; nothing else is needed from it.
- A short read-only spike, run by the owner or a thread with network access
  to these hosts, recorded in a separate note under `notes/` (not the change
  log), whose conclusions then update 3a, 3j and 4: which IGDB fields
  identify a series (collections, franchises) and which carry store links and
  external ids; what the Steam store response says for a game removed from
  sale and for a free game; and how a Steam price response depends on the
  region (a price is only stated with its currency and region, see 3a).
  If a field we need does not exist, the matching row in 3a moves to "cannot
  state" before any code is written.
- **Existing Steam review calls**: `services/steam_reviews.py` still calls the
  old `appreviews` URL. If the 3j report is right that it was switched off on
  2026-10-22, the app's current review enrichment may already return nothing.
  The spike checks a live response first; if it fails, a separate fix PR moves
  the call to the documented method, without waiting for Phase 4a-1.
- The same spike re-reads, for each source adopted in 3j, the terms for
  commercial use, caching and attribution, the published rate limit and the
  key process; checks the price source's coverage of the stores and of
  subscription membership (Game Pass, PlayStation Plus, Switch Online) with
  real examples; checks the live state of the Steam review summary endpoint;
  and confirms the IGDB and Wikidata field names for ratings, websites and
  external ids. A source whose terms cannot be confirmed moves to "leave out"
  in 3j.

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
`GET/PUT /api/profile/card`. Floors are settings; a tuned floor is recorded in
the change log.

**Test plan**: unit per floor (one below, one at the floor); hidden line
absent; notes length limit; notes never appear as claims; the profile answer
and the card agree.

### Phase 3a-2: Profile answers read the card (backend)

**Goal**: One source of truth for profile answers (3i).

**Changes**: the picks module's profile answers read the card instead of
computing their own totals.

**Test plan**: the answer and the card agree; a hidden line is absent from the
answer; existing profile-answer tests stay green.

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

### Phase 4a-1: Lookup core and IGDB (backend, CLI)

**Goal**: The bounded, visible lookup machinery, with IGDB as its first source.

**Changes**:
- `backend/services/chat_lookup.py`: `LookupKey` (title or id only), a small
  source registry (name, switch, caps, cache lifetime), IGDB series refresh and
  details (ratings, general facts), through `guarded_call()` or the interactive
  lane, caches and caps from 3e, source and date on every result, and the
  "Checked" and "could not check" lines (3j). Sets its own descriptive
  User-Agent (3e).
- CLI: a feature switch spelled like the existing `ai`, `daily-sync` and `lan`
  switches, which stay top-level (`next-game chat-lookups on|off|status`;
  `status` lists each source), with help and an example, a line in
  `docs/commands.md`, and a line in `cli-command-groups.md` recording that it
  is a switch, not a group member. It is separate from `ai`.
- Card sections: "About" (typed general facts) and "Scores" (numbers with
  source, count and date) from IGDB.
- Offline behaviour from 3h.

**Test plan**: Unit: outbound-payload test (nothing but a `LookupKey` reaches
a client); caps, cache, negative cache; 429 and Retry-After honoured; offline
and off paths produce the fixed lines; a score is never shown without its count
and date. Contract tests with recorded fixtures of the real response shapes (no
live calls in CI).

### Phase 4a-2: Steam price and review summary (backend)

**Goal**: Steam price, sale and delisting status, and the review summary
numbers, through the same core.

**Changes**: a Steam source in the registry (price in the configured region
with currency, sale flag, removed-from-sale signal, positive share and count
from the documented reviews method), card section "Price on Steam", and the
README privacy lines on address and User-Agent exposure, typed titles and fork
credentials.

**Test plan**: recorded fixtures for a priced game, a free game and a game
removed from sale; no region setting shows no price; review numbers always
carry count and date; a failed call is "could not reach Steam", never "no
reviews".

### Phase 4a-3: Settings and counters (frontend, backend)

**Goal**: The owner sees and controls the lookups.

**Changes**: Settings section listing each source with its status and today's
count against the cap, per-source switches, and the counter of "could not
check" lines by reason used by the trigger in 3c.

**Test plan**: component tests; accessibility check of the switches; counters
match the backend.

### Phase 4b: Multi-store prices and subscription membership (backend, Settings)

**Goal**: "I cannot check other stores" becomes "per <price source>, <store>
<price>" where the source covers it.

**Changes**: a price-source client (the source adopted in 3j) behind its own
switch and key setting (`.env.example`, `.env.tpl`, Settings status "needs a
key"), prices for the player's configured region only, store and currency
printed, subscription membership with its leaving date where Phase 0 verified
coverage, its own sub-limit inside 3e, and the attribution the terms require.
Adds a service row for the price source to `platform-call-safety.md` (caps,
breaker) in the same PR, and README privacy lines for this third party.
Starts after Phase 4a-1 and after Phase 0 confirms the terms.

**Test plan**: recorded fixtures; no key gives the "needs a key" status and the
"cannot check" line; a store absent from the response is named as not
checked, never as "not sold"; the region and currency are always printed;
attribution present whenever its data is shown.

### Phase 4c: Wikidata general facts (backend)

**Goal**: Fill general facts IGDB lacks, by exact id only.

**Changes**: a Wikidata client keyed by Steam app id or IGDB external id (no
name search), typed fields only (release date, developer, publisher, series),
shown as "per Wikidata, <date>", conflicts with IGDB shown as two labelled
values, never merged.

Adds a service row for Wikidata to `platform-call-safety.md` in the same PR,
and README privacy lines for this third party.

**Test plan**: a name-only match yields nothing; an id that maps to two items
yields nothing; a conflict shows both values; 429 handling; the User-Agent is
present; no free-text field reaches a prompt.

### Phase 5 (optional, only if the owner says go): search API

**Goal**: Cited outside links for questions the allow-list cannot answer.

Opt-in, default off, key in the secrets store, snippets shown as quoted links
and never given to the model. Its own spec revision before any code, started
only when the trigger in 3c is met or the owner asks.

### Phase 6 (optional): Model closing paragraph

**Goal**: A short "what I would do" paragraph in the voice the owner likes,
without letting the model state facts.

The model gets only the card facts and the profile card; its output passes the
existing numeric and attribution validator (`_check_chat_numbers`); a failed
check drops the paragraph and the code-only card stands.

---

## 5. Decisions and open questions

### Answered (owner, 2026-12-26)

- [x] **1. Internet design.** Bounded lookups done by the app (A). No free web
      tool for the model.
- [x] **2. Default for online lookups.** On for IGDB and the Steam store, with a
      clear switch and the source shown in answers; off for any search API.
      Widened: the chat must also be able to get reviews and general
      information about a game, not only series lists and prices, so the lookup
      set is wider (3j, Phases 4a-1 to 4c).
- [x] **3. Search API.** Deferred. 3c now explains what it would add, its costs
      and risks, and the trigger for revisiting.
- [x] **4. Price and delisting.** Steam is stated first. The owner wants the
      chat to be able to check other stores too: Phase 4b adds a price
      comparison source (3j), and a store no adopted source covers is
      "I cannot check <store>".
- [x] **5. Other subscription catalogs.** "I cannot check" stays the fallback,
      but the app should be able to check where a legitimate source exists:
      existing syncs stay, and Phase 0 verifies whether the price source's
      subscription data covers more catalogs. No hand-maintained list.
- [x] **6. Owner notes in the profile card.** Yes, with the limits in 3g.
- [x] **7. Fit display.** Bands, no star scores; "Strength N%" only where the
      picks show it.
- [x] **8. Floors in 3g.** As recommended; tuned on the real library in
      Phase 3.
- [x] **9. Dependency on the platform-call-safety spec.** Phases 1 to 3 go
      first; Phase 4a-1 starts after that spec's Phase 1a, or uses the existing
      limiter with matching setting names. Phases 4a-2 to 4c follow.
- [ ] **10. Closing paragraph (Phase 6).** To be decided after using the card
      for a while.

### New open questions

Each has a recommendation, which is the default if there is no answer.

- [ ] **N1. Adopt the 3j list?** IGDB, Steam store (price and review summary),
      IsThereAnyDeal, Wikidata; leave out the rest. *Recommend yes, with
      Phase 0 allowed to drop any source whose terms do not allow this use.*
- [ ] **N2. Default for the two new third parties** (price source, Wikidata).
      Both receive only a title or id, plus the machine's address and the
      app's User-Agent. **Until answered, both are off.** *Recommend on once
      configured: the price source only when its key is present, Wikidata on,
      each with its own switch and listed in the README privacy section.*
- [ ] **N3. Price region.** One store region setting, default the app's
      configured country (3a). *Recommend yes; with no region set, no price is
      shown.*
- [ ] **N4. Review text.** The chat shows score numbers and links to the
      source, but never summarizes review text. *Recommend yes; a summary would
      need the model to read third-party text, which 3f rules out.*
- [ ] **N5. Price-source key.** The owner would register a free key for the
      adopted source and add it to the secrets store (agents never handle it).
      *Recommend doing this only when Phase 4b starts.*

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-25 | Initial draft | Claude |
| 2026-12-25 | Review fixes: PR 445 merged (failed lookup is never "not found"); ids not title stems decide ownership, stems are possible matches only; band thresholds; shared service caps; query escaping; privacy lines; Steam price region setting; interplay with the picks, glossary and feedback specs; smaller phases; switch placement | Claude |
| 2026-12-26 | Owner answers to section 5 recorded. Online lookups widened to reviews and general facts (requirements, 3a, 3d, 3e). New 3c explanation of what a search API adds, its costs and risks, and the trigger to revisit. New 3j reviewing candidate sources (terms, limits, keys, freshness, fork safety) with a recommendation. Phase 0 extended to confirm terms; Phase 4 split into 4a, 4b and 4c. New open questions N1 to N5 | Claude |
| 2026-12-26 | Review fixes: new third parties stay off until N2 is answered; figures in 3j labelled to re-confirm; Phase 0 checks the existing Steam review call; OpenCritic and IGDB rate-limit wording; User-Agent fallback; Phase 4a split into 4a-1 to 4a-3; picks refactor split out of 3a (3a-2); service rows for the price source and Wikidata; README lines for each new third party | Claude |
