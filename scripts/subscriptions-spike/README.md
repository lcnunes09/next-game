# Subscriptions spike

Throwaway measurement scripts. Read-only, touch no database.

**The idea being tested**: a Settings toggle for "I have Game Pass / PS Plus,
here's my tier" that lets the recommender rank from what's included with the
subscription, not just what's owned outright.

**What this measures**: whether the catalog behind each subscription is
reachable at all, and if so, how — and, now that both are resolved, what
each integration would actually require from the app.

**Status: both confirmed, go.** Xbox needs no credentials at all. PlayStation
needs the same npsso the app already collects for PSN library sync — there's
no anonymous path to the real catalog, only to a handful of curated
marketing carousels.

---

## Xbox Game Pass — confirmed, go, no credentials

`catalog.gamepass.com` and `displaycatalog.mp.microsoft.com` are both public,
unauthenticated JSON endpoints. No Microsoft app registration, no OAuth — a
plain HTTP GET is enough. Run:

```bash
python3 scripts/subscriptions-spike/gamepass.py
```

Titles per catalog, measured against the live endpoint:

| Catalog | Titles |
|---|---|
| Console | 628 |
| PC | 523 |
| EA Play | 95 |

Every id resolved to a real product (title, developer, publisher). Nothing
further to resolve here — ready to build on directly.

## PlayStation Plus — confirmed, go, needs the account's own npsso

The PS Store runs on a persisted-query GraphQL API
(`web.np.playstation.com/api/graphql/v1/op`). The anonymous parts of it (used
by the marketing subscriptions page) only ever exposed a few dozen curated
titles — Ubisoft+ Classics, GTA+, EA Play carousels. The real Extra/Premium
Game Catalog needs a signed-in session, the same npsso PSN library sync
already asks for.

The winning call — found by reading
[psn-api](https://github.com/achievements-app/psn-api)'s (the
actively-maintained JS/TS PSN wrapper) own persisted-query hash table rather
than guessing: `getPurchasedGameList` /
`purchasedTitlesRetrieve(isActive, platform, size, start, sortBy,
sortDirection, membership)`, with `membership: "PS_PLUS"`. That single
parameter is the whole trick — it filters "purchased" titles down to ones
the account has *because of the subscription*, distinct from titles it
actually owns (which came back 0 for `membership: "PS_PLUS"`, confirming the
filter is real). `pageInfo.totalCount` paginates cleanly.

```bash
PSN_NPSSO=your-npsso-value python3 scripts/subscriptions-spike/psplus.py
```

Measured against a real account: **210 titles**, split
106 PS4 / 104 PS5 — Baldur's Gate 3, Assassin's Creed III Remastered, Call of
Duty Modern Warfare 3, Celeste, and so on. Correctly excludes titles the
account owns outright (Elden Ring, God of War — those only show up under the
unrelated `getUserGameList`/recently-played endpoint, tagged
`subscriptionService: "NONE"`).

Auth reuses `backend/services/psn.py`'s existing pattern exactly: `PSNAWP(npsso)`,
then one real call to force PSNAWP's lazy token exchange, then read
`client.authenticator.token_response["access_token"]` for a Bearer header on
the raw GraphQL call. No new library, no new auth flow — psnawp's own
session already carries what's needed.

---

## What this means for the real feature

Both catalogs are reachable well enough to build on. The shapes differ in a
way that should inform the implementation, not block it:

|  | Xbox Game Pass | PlayStation Plus |
|---|---|---|
| Auth | none | the account's own npsso (already collected for PSN sync) |
| Scope | global catalog, same for everyone in a market | per-account — reflects *this* account's actual tier |
| Tiers | separate sigl id per catalog (Console/PC/EA Play) | one call, filtered by `membership`; tier itself isn't in this response — comes from `featuresRetrieve` / the account's own subscription, not from tagging each game |
| Refresh cadence | monthly-ish, catalog turns over | monthly-ish (Essential rotates weekly/monthly; Extra/Premium rotates monthly), same order of magnitude |

Since PS Plus is account-scoped, "which tier do you have" only matters for
Xbox (pick a sigl id) — for PlayStation the `membership: PS_PLUS` catalog
already reflects whatever the linked account's actual tier grants access to,
with no separate tier selection needed beyond linking the account.

---

## Output

Both scripts write their findings next to themselves:

| File | Contents |
|---|---|
| `findings_gamepass.json` | id/resolved counts + sample titles per catalog |
| `gamepass_<console\|pc\|eaPlay>.json` | every resolved product, full details |
| `findings_psplus.json` | title count, platform breakdown, sample titles |
| `psplus_catalog.json` | every resolved product, full details |

Nothing here is committed by default — regenerate by re-running the scripts
whenever the numbers are needed again; catalogs change monthly.
