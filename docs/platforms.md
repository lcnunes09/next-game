# Connecting other platforms

NextGame is built around Steam. Xbox, PlayStation and Nintendo Switch are
optional extras that add the games you played there, with playtime and
(where the platform has them) achievements, next to your Steam library.
Each one is linked in **Settings → Platforms**.

After editing `.env`, recreate the containers so they pick the change up
(`docker compose restart` keeps the old values):
`docker compose up -d --force-recreate`.

If a link or sync fails, see [troubleshooting.md](troubleshooting.md).
What each platform receives from you is listed in the
[privacy section of the README](../README.md#privacy-and-data).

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
2. **Supported account types**: choose the option that includes personal accounts. Either of these works:
   - *Personal Microsoft accounts only*
   - *Accounts in any organizational directory and personal Microsoft accounts*

   A single-organization app ("this directory only") is rejected for Xbox sign-in.
3. **Redirect URI**: platform **Web**, exactly `http://localhost:8000/api/platforms/xbox/callback`
4. **Overview**: copy the **Application (client) ID**. It is a GUID like `00000000-0000-0000-0000-000000000000`. The *Directory (tenant) ID* and *Object ID* shown beside it are different values and will not work.
5. **Certificates & secrets → New client secret**, then copy the **Value** column

   > The table shows two columns and it catches almost everyone: the **Value**
   > (~40 chars, usually contains `~`) is what you need. The **Secret ID** is a
   > GUID and will not work. The Value is only shown once.

Add both to `.env` (or, if you use [1Password](commands.md#secrets-from-1password-optional), to the matching fields of your item; 1Password wins over `.env`), then recreate the services so they pick them up:

```bash
XBOX_CLIENT_ID=your_application_client_id
XBOX_CLIENT_SECRET=your_client_secret_value
```

```bash
docker compose up -d --force-recreate backend celery celery-beat
```

Then go to **Settings → Platforms → Link**, sign in with the Microsoft account
your Xbox uses, and press **Sync**. Sync is manual only: nothing runs on a
schedule for Xbox, so it never contacts Microsoft's Xbox services unless you press the button.

**What comes across:** Xbox reports playtime for most titles and achievements
for nearly all of them. Games the Xbox app merely detected running on Windows
are skipped — those are usually Steam games you already own, and Xbox has no
playtime for them.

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

Then press **Sync** to import your library. Sync is manual only — nothing
runs on a schedule for PlayStation, so it never touches Sony's servers unless
you press the button.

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
2. Nintendo asks which account to use. Right-click the red button
   ("Use this account") and choose **Copy link**. The link starts with
   `npf` and only works once, so paste it right away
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
next-game switch-history-probe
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
- `unknown`, or data found but `some replies could not be read`: Nintendo
  answered with a reply shape this check does not know. This is not the same as
  no data. Share the printed lines so the check can be adjusted.

A line `nothing (no answer)` means the connection dropped or the request budget
was busy; run it again. `HTTP 400` or `HTTP 404` for a month means Nintendo
holds nothing for it (or refused the question).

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
2. Nintendo asks which account to use. Right-click the red button
   ("Use this account") and choose **Copy link**. The link starts with
   `npf` and only works once, so paste it right away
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
next-game switch-history-probe
```

It only reads from Nintendo, changes nothing and keeps nothing, and pauses
between its asks, so it takes about a minute. It also works when your secrets
come from 1Password. It asks for:

- the daily summary, once the way a sync does and then with a date one, two and
  four weeks back,
- the list of months Nintendo says it has, and
- the monthly summary for each of the last 14 months.

For each ask it prints whether Nintendo answered (`answered 200`, `empty`, or
`nothing (HTTP 404)` and other statuses), how many games, and how many minutes.
It never prints game names, console or account ids, tokens or raw replies, so
the output can be shared as it is. The last line is the conclusion:

- `Nintendo returned data back to <date> and nothing before it`: that date is
  the oldest day or month with any play. A month (`2026-03`) means the monthly
  summary reached it.
- `Nintendo returned no play data for any date asked`: nothing came back.

How to read the lines:

- `note: Nintendo ignored the date in the daily request` means the daily ask
  returns the same recent days whatever date is sent, so only the monthly lines
  say anything about the past.
- Monthly lines with `answered 200` and minutes, going back past the date the
  console was paired, mean older history exists and could be imported.
- `HTTP 404`, `HTTP 400` or `empty` for older months means Nintendo holds nothing
  older. A `no answer` line means the connection dropped; run it again.
- A monthly line with minutes but `0 games` means the reply's shape was not what
  the check expects; share the output so it can be adjusted.

> This uses an unofficial API — Nintendo offers no consumer API at all.
> Community tools built on the same access (`stat.ink` and its predecessors)
> have run for years without incident; the one confirmed enforcement action
> tied to it was against a different, unrelated app accessing a different
> service (SplatNet 3), not this one. The underlying risk is Nintendo's to
> decide, not something this app can eliminate.
