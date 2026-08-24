"""
PlayStation Plus catalog spike — RESOLVED on 2026-08-24.

The full Extra/Premium Game Catalog (hundreds of titles) is reachable, but
unlike Xbox Game Pass it needs a real, authenticated PSN session — the exact
npsso the app already collects for PSN library sync. There is no anonymous
path to it; every anonymous attempt in this file's git history (curated
"strands" on the marketing subscriptions page, category ids, filter facets)
topped out at a few dozen hand-picked titles, not the real catalog.

The winning call, found by reading github.com/achievements-app/psn-api
(the actively-maintained JS/TS PSN wrapper)'s persisted-query hash table
directly rather than guessing:

  operationName=getPurchasedGameList, hash 827a423f6a8ddca4107ac01
  395af2ec0eafd8396fc7fa204aaf9b7ed2eefa168, GraphQL field
  purchasedTitlesRetrieve(isActive, platform, size, start, sortBy,
  sortDirection, membership).

`membership` accepts "NONE" or "PS_PLUS" (found via GraphQL's own error
message suggestions when probing bad enum values — an "Argument Validation
Error" or "does not exist in <EnumType> enum" names the type without ever
enabling introspection). Filtering `membership: "PS_PLUS"` returns every
title this account has access to *because of* the subscription — confirmed
live: 210 titles (Baldur's Gate 3, Assassin's Creed III Remastered, Call of
Duty MW3, ...), correctly excluding titles the account actually owns
(Elden Ring, God of War — those came back under a *different*, unrelated
endpoint, getUserGameList/gameLibraryTitlesRetrieve, tagged
subscriptionService: "NONE"). `pageInfo.totalCount` makes this paginate
cleanly.

Auth: exactly the same npsso -> psnawp -> lazy token exchange -> Bearer
access_token pattern backend/services/psn.py already uses for library sync,
reused here rather than reinvented. Needs the `psnawp` package — already a
backend dependency (backend/requirements.txt), install into this script's
own venv if running standalone (see README).
"""
import json
import os
import sys
import urllib.parse
import urllib.request

API_URL = "https://web.np.playstation.com/api/graphql/v1/op"
GET_PURCHASED_GAME_LIST_HASH = "827a423f6a8ddca4107ac01395af2ec0eafd8396fc7fa204aaf9b7ed2eefa168"
PAGE_SIZE = 100


def get_access_token(npsso: str) -> str:
    """Same lazy-exchange pattern as backend/services/psn.py: PSNAWP defers
    the real token exchange until the first authenticated call."""
    from psnawp_api import PSNAWP

    client = PSNAWP(npsso)
    client.me().trophy_summary()  # forces the exchange; cheapest real call
    return client.authenticator.token_response["access_token"]


def fetch_page(access_token: str, start: int, membership: str = "PS_PLUS") -> dict:
    variables = {
        "isActive": True,
        "platform": ["ps4", "ps5"],
        "size": PAGE_SIZE,
        "start": start,
        "sortBy": "ACTIVE_DATE",
        "sortDirection": "desc",
        "membership": membership,
    }
    extensions = {"persistedQuery": {"version": 1, "sha256Hash": GET_PURCHASED_GAME_LIST_HASH}}
    query = urllib.parse.urlencode({
        "operationName": "getPurchasedGameList",
        "variables": json.dumps(variables),
        "extensions": json.dumps(extensions),
    })
    req = urllib.request.Request(
        f"{API_URL}?{query}",
        headers={"Authorization": f"Bearer {access_token}", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read())


def fetch_full_catalog(access_token: str) -> list[dict]:
    games: list[dict] = []
    start = 0
    while True:
        data = fetch_page(access_token, start)
        node = data["data"]["purchasedTitlesRetrieve"]
        games.extend(node["games"])
        if node["pageInfo"]["isLast"]:
            break
        start += PAGE_SIZE
    return games


def main() -> None:
    npsso = os.environ.get("PSN_NPSSO")
    if not npsso:
        print("Set PSN_NPSSO to a real npsso value (same one PSN library sync uses).")
        print("Get one by signing into https://www.playstation.com in a browser and")
        print("copying the npsso cookie value — see scripts/psn-spike/README.md.")
        sys.exit(1)

    access_token = get_access_token(npsso)
    games = fetch_full_catalog(access_token)

    findings = {
        "total_count": len(games),
        "by_platform": {},
        "sample_titles": [g["name"] for g in games[:15]],
    }
    for g in games:
        findings["by_platform"][g["platform"]] = findings["by_platform"].get(g["platform"], 0) + 1

    with open("findings_psplus.json", "w") as f:
        json.dump(findings, f, indent=2)
    with open("psplus_catalog.json", "w") as f:
        json.dump(games, f, indent=2)

    print(f"{len(games)} PS Plus catalog titles fetched.")
    print(f"By platform: {findings['by_platform']}")
    print("Wrote findings_psplus.json and psplus_catalog.json")


if __name__ == "__main__":
    sys.exit(main())
