# Connecting other platforms

NextGame is built around Steam. Xbox, PlayStation and Nintendo Switch are
optional extras that add the games you played there, with playtime and
(where the platform has them) achievements, next to your Steam library.
Each one is linked in **Settings → Platforms**.

After editing `.env` (or a value in your 1Password item), run `next-game up`
so the containers pick the change up. `next-game restart` keeps the old values.

If a link or sync fails, see [troubleshooting.md](troubleshooting.md).
What each platform receives from you is listed in the
[privacy section of the README](../README.md#privacy-and-data).

## Unofficial routes and call limits

Steam's web API and IGDB are documented services. Most of what NextGame reads
from Xbox, PlayStation, Nintendo and HowLongToBeat is not: those routes are
unofficial, can change or stop working without notice, and may be restricted by
the service at any time. Running the app against them is your responsibility,
and so is the account you link. If you fork NextGame, the same applies to your
fork and to whoever uses it.

Because of that, the calls the app builds itself to these services (and to
Steam and IGDB) go through one shared policy
([specs/platform-call-safety.md](../specs/platform-call-safety.md)). A few
requests keep the handling their libraries or routes need; they are listed
under the User-Agent point below.

- **A pause between calls** for each service, never shorter than its default.
- **A cap per sync and a cap per day** (UTC). A sync that reaches its cap stops
  and says so; it never reports the sign-in as failed, and nothing is stored as
  "no match" because a call was held back.
- **Slow-down handling.** When a service says to wait, the app waits as long as
  it asks (up to 15 minutes; a longer wait rests the service instead), then retries with growing, randomised waits. Repeated slow-downs rest
  the service for 1 hour, then 6 hours, then until midnight UTC. A run of
  failures opens a circuit breaker for 15 minutes.
- **A descriptive User-Agent**, `NextGame/<version> (+<address>)`, with no
  personal data, for the services that let the app choose one. Set
  `NG_CALLS_USER_AGENT_URL` in a fork so operators can reach its maintainers.
  Nintendo's sign-in and parental-control calls, the PlayStation library's own
  requests and the Xbox sign-in and linking calls keep the strings they need.

The defaults are conservative. You can lower any cap or lengthen any pause in
`.env` (`NG_CALLS_<SERVICE>_GAP_SECONDS`, `_SYNC_CAP`, `_DAY_CAP`); a cap can
be raised only up to a fixed maximum, and a pause shorter than the default is
ignored. The full table of defaults and maximums is in `.env.example`.

To see how much of each day's allowance has been used, open **Settings → Platforms** (the "Platform calls today" line under the list) or run `next-game status`:
it lists every service with today's calls, its daily cap and whether it is `ok`,
`slowed` (80% of the cap used), `paused` (resting or its circuit breaker is open, with the time it resumes) or `unknown` (the count could not be read).

## How your sign-ins are stored

Xbox, PlayStation and Nintendo Switch each leave a sign-in in the database so
syncing works without asking you again. They are encrypted, with a key kept in
a file on your computer that is not part of the database or its backups (see
[Sign-in tokens and the key](commands.md#sign-in-tokens-and-the-key)). Steam
stores no sign-in. When a sign-in cannot be read (the key was lost or
changed), that platform shows **reconnect needed**: link it again from this
tab. Nothing else is affected.

## Steam (required)

Steam is the sign-in and the main library. Without it the app does not start.

1. Get a **Steam Web API key** at [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey) (any domain name works, for example `localhost`) and put it in `.env` as `STEAM_API_KEY`.
2. Find your 17-digit **SteamID64** (for example at [steamid.io](https://steamid.io)) and put it in `.env` as `ALLOWED_STEAM_ID`. NextGame is single-user: any other Steam account is refused at sign-in, and an empty value refuses everyone.
3. Your Steam **game details must be public** for the sync to read your library (you can make them private again once the first sync has finished).
4. Library sync runs by itself once a day and whenever you press **Sync**.

## IGDB (required, game metadata)

IGDB supplies descriptions, genres, artwork and release data.

1. Go to [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) and click **Register Your Application**.
2. Any name; OAuth Redirect URL `http://localhost:3000`; category **Application Integration**.
3. Copy the **Client ID** and **Client Secret** into `.env` as `IGDB_CLIENT_ID` and `IGDB_CLIENT_SECRET`.

## Xbox (optional)

NextGame runs fully on Steam alone. Linking Xbox brings in the games you've
played there, with playtime and achievements, alongside your Steam library.

It needs a Microsoft app registration, which is why it's optional:

1. Go to [Azure → App registrations](https://portal.azure.com/#view/Microsoft_AAD_RegisteredApps/ApplicationsListBlade) → **New registration**
2. **Supported account types**: *Personal Microsoft accounts only*
3. **Redirect URI**: platform **Web**, exactly `http://localhost:8000/api/platforms/xbox/callback`
4. **Certificates & secrets → New client secret**, then copy the **Value** column

   > The table shows two columns and it catches almost everyone: the **Value**
   > (~40 chars, usually contains `~`) is what you need. The **Secret ID** is a
   > GUID and will not work. The Value is only shown once.

Add both to `.env` (or, if you use [1Password](commands.md#secrets-from-1password-optional), to the matching fields of your item; 1Password wins over `.env`), then run `next-game up` so the services pick them up:

```bash
XBOX_CLIENT_ID=your_application_client_id
XBOX_CLIENT_SECRET=your_client_secret_value
```

```bash
next-game up
```

Then go to **Settings → Platforms → Link**, sign in with the Microsoft account
your Xbox uses, and press **Sync**. Xbox also syncs by itself once a day while the app is running, at about 07:15 UTC,
never in the quiet hours (01:00 to 06:00 UTC). It uses the saved sign-in and skips
a day when a sync is already running.

**What comes across:** Xbox reports playtime for most titles and achievements
for nearly all of them. Games the Xbox app merely detected running on Windows
are skipped — those are usually Steam games you already own, and Xbox has no
playtime for them.

### Checking what Xbox sends for Mythic Achievements

Xbox announced Mythic Achievements in September 2026: a game earns one when
every original achievement in it is unlocked (add-ons do not count), and it is
awarded back to games finished years ago. The app's sync does not read it yet,
so the year wrap-up card cannot count it. Run this to see what Xbox actually
sends for your account:

```
next-game debug xbox-mythic
```

It only reads from Xbox, pauses between asks and takes under a minute. It asks
once for the title history, then for the achievements of up to five of your most
finished games, using the newer achievements version (6) that carries
achievement groups; the sync uses version 2, which has none. It keeps nothing,
except the refreshed Xbox sign-in that Microsoft hands back, which every sync
keeps as well.

It prints, without any game or achievement names, ids, gamertag or sign-in
details: which fields the title history and an achievement record have, any
field whose name holds `mythic`, the distinct values of any tier, rarity or
category field with how often each occurs, how many achievement groups each
game has by type (`BaseGame` is the original game), how many are complete, and
how many unlocked achievements count as Mythic. The last line is the
conclusion:

- `Xbox sends Mythic data ...`: a Mythic field or a completed original-game
  group came back, so the wrap-up card can count it.
- `Xbox sends Mythic or group fields, but none of them is set ...`: the fields
  exist but no finished game showed a Mythic, or Xbox has not filled them in for
  your games yet.
- `no Mythic field was found ...`: Xbox did not send one for the games asked.
- `unknown`: no reply could be read.

The cross-check lines count titles carrying `isMythic` against titles whose
achievements are all unlocked, and show the account total Xbox reports
(`mythicsUnlocked`). What these two fields mean is not verified: an earlier
owner run showed `isMythic` on 9 of 45 titles against a total of 1, so the flag
is not simply "a Mythic was unlocked". Neither comes with a date in the title
history, so the year wrap-up shows no Mythic number: its card says "not counted
yet", and games with every achievement unlocked still show under Xbox 100%. That
earlier run also asked Xbox only for achievements still to earn, so every game
looked unfinished and per-achievement Mythic data was never seen; the check now
asks for all achievements, so run it again after updating. The per-game line
that compares with the title history is skipped as "differ" noise above 500
achievements, where one ask returns only the first 500.

Where this comes from: Xbox's own announcement describes Mythic only as a
feature. The field names are from third-party analysis of the Xbox app
([XCT's Mythic notes](https://xct.live/wiki/mythic)): it reports achievement
groups (`groupIds`, a `completion` block with `groupType` `BaseGame` and
`isComplete`) and, in the title history, `isMythic` and `mythicsUnlocked`. Xbox
has not published developer documentation for them, so treat them as likely,
not promised, and let the probe's output settle it.

## PlayStation (optional)

NextGame runs fully on Steam alone. Linking PlayStation brings in the games
you've played there, with playtime and trophies, alongside your other
libraries.

Sony offers no app registration for this — unlike Xbox, there's nothing to add
to `.env`. The credential is an **npsso** value: a session cookie your browser
already holds once you're signed in to PSN.

1. Sign in at [playstation.com](https://www.playstation.com/) in a browser
2. Visit [`https://ca.account.sony.com/api/v1/ssocookie`](https://ca.account.sony.com/api/v1/ssocookie)
   — the page shows raw JSON like `{"npsso":"<64 characters>"}`; copy the value
3. Go to **Settings → Platforms**, paste it into the PlayStation field, and
   press **Link**

Then press **Sync** to import your library. PlayStation also syncs by itself
once a day while the app is running, at about 07:30 UTC, never in the quiet hours (01:00 to 06:00 UTC). It
waits while the app's own PlayStation request budget is busy, and it skips the day
without recording an error once the sign-in code below has expired.

**The code expires in about 10 days.** This isn't a bug to work around; PSN
simply doesn't offer anything longer-lived (confirmed against a real account —
the ~60 days some library documentation claims did not hold up). When it does,
sync will fail with a clear message and the same paste field reappears right
there to reconnect — no need to unlink first.

> This uses an unofficial API — there's no Sony-sanctioned way to do this at
> all. The library it's built on warns that heavy use carries a real, if
> unquantified, risk of PSN account restrictions, and recommends a secondary
> account rather than your primary one. NextGame respects a self-imposed
> request budget well under what the library itself allows, but the
> underlying risk is Sony's to decide, not something this app can eliminate.

**What comes across:** playtime and trophies for everything PSNAWP can see.
Sony's own catalog occasionally lists one game under two separate PSN
listings — a demo alongside the full release, or a bundle SKU next to the
game's real trophy list — which can briefly show as two library entries
before they're recognised as one and folded together.

## Nintendo Switch (optional)

NextGame runs fully on Steam alone. Linking Nintendo Switch brings in the
games you've played there, with playtime, alongside your other libraries.

**Before you begin:** your Switch console needs to already be paired to the
Nintendo Account you're about to link, through the official [Nintendo
Switch Parental Controls](https://www.nintendo.com/us/mobile-apps/parental-controls/)
app (a QR code shown on your console, a 6-digit code entered in the app).
NextGame can't do that pairing for you — without it, there's nothing to sync.

Like Xbox, there's a real sign-in step; like PlayStation, there's no
`.env` entry to add (Nintendo's own app registration is public and fixed,
the same for every install):

1. Go to **Settings → Platforms → Link Nintendo Account** — this opens a
   new tab to sign in with your Nintendo Account
2. After signing in, your browser will fail to open the page it redirects
   to (a page only Nintendo's own apps can open) — copy that address from
   the address bar, or from a "Couldn't open page" screen
3. Paste it back into the field that appeared in Settings, and press **Link**

Then press **Sync** to import your library. Sync is manual only — nothing
runs on a schedule for Nintendo Switch, so it never touches Nintendo's
servers unless you press the button.

**No achievements or trophies** — the Switch doesn't have a platform-wide
system for either (confirmed true for Switch 2 as well), so only playtime
comes across for these titles.

### Checking how far back Nintendo history goes

Nintendo's Parental Controls service may only know about play from the day a
console was paired, or it may hold older months. Run this to find out for your
own account:

```
next-game debug switch-history
```

It only reads from Nintendo, changes nothing and keeps nothing, and pauses
between its asks, so it takes about a minute. It also works when your secrets
come from 1Password. It asks for:

- the daily summary, once. That Nintendo call takes no date, so it only ever
  shows the most recent days and says nothing about the past,
- the list of months Nintendo says it has, and
- the monthly summary for each of the last 14 months, which is what shows
  whether older history exists.

For each ask it prints whether Nintendo answered (`answered 200`, `empty`,
`unreadable`, or `nothing (HTTP 404)` and other statuses), how many games, and
how many minutes. It never prints game names, console or account ids, tokens or
raw replies, so the output can be shared as it is. The last line is the
conclusion, one of:

- `Nintendo returned data back to <date> and nothing older`: that is the oldest
  day with any play, and the months asked before it were empty or missing.
- `Nintendo returned data back to <date>, the oldest month asked, so there may be
  more`: history reaches at least as far as the check looked. If the line also
  says the month list reaches back further, older months can be asked next.
- `Nintendo returned no play data in the months asked`: nothing came back.
- `unknown`: no monthly ask got a readable answer (all refused, missing or
  unanswered), or Nintendo answered in a shape this check does not know. This is
  not the same as no data. Share the printed lines so the check can be adjusted.
  Data found with `some replies could not be read` means there may be more.

A line `nothing (no answer)` means the connection dropped or the request budget
was busy; run it again. `HTTP 400` or `HTTP 404` for a month means Nintendo
holds nothing for it (or refused the question).

> This uses an unofficial API — Nintendo offers no consumer API at all.
> Community tools built on the same access (`stat.ink` and its predecessors)
> have run for years without incident; the one confirmed enforcement action
> tied to it was against a different, unrelated app accessing a different
> service (SplatNet 3), not this one. The underlying risk is Nintendo's to
> decide, not something this app can eliminate.
