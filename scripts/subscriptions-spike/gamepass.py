"""
Xbox Game Pass catalog spike.

Confirmed live on 2026-08-24: both endpoints are public and need no auth at
all, unlike the Xbox library sync (xbox-webapi + XSTS handshake). The catalog
id list comes from a Reddit post from years ago that's still accurate:
https://www.reddit.com/r/XboxGamePass/comments/jt214y/

  1. catalog.gamepass.com/sigls/v2   -> product ids currently in one Game
     Pass catalog (console / pc / eaPlay), keyed by a fixed per-catalog id.
  2. displaycatalog.mp.microsoft.com -> resolves those ids to full product
     details (title, images). This is the same Microsoft Store endpoint
     xbox-webapi's CatalogProvider wraps for id-to-details lookups; the
     difference here is we don't need CatalogProvider's XSTS auth to call it.
"""
import json
import sys
import urllib.request

MARKET = "US"
LANGUAGE = "en-us"

#: Fixed per catalog, not account-specific. Source: the Reddit thread above,
#: cross-checked against github.com/NikkelM/Game-Pass-API (actively
#: maintained, last release within the last few months).
SIGL_IDS = {
    "console": "f6f1f99f-9b49-4ccd-b3bf-4d9767a77f5e",
    "pc": "fdd9e2a7-0fee-49f6-ad69-4354098401ff",
    "eaPlay": "b8900d09-a491-44cc-916e-32b5acae621b",
}

PRODUCTS_BATCH_SIZE = 200


def fetch_json(url: str) -> dict | list:
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.loads(resp.read())


def fetch_catalog_ids(pass_type: str) -> list[str]:
    sigl_id = SIGL_IDS[pass_type]
    url = f"https://catalog.gamepass.com/sigls/v2?id={sigl_id}&language={LANGUAGE}&market={MARKET}"
    data = fetch_json(url)
    # First entry is metadata about the sigl itself (title/description), not a game.
    return [entry["id"] for entry in data if "id" in entry]


def resolve_products(ids: list[str]) -> list[dict]:
    products = []
    for start in range(0, len(ids), PRODUCTS_BATCH_SIZE):
        batch = ids[start:start + PRODUCTS_BATCH_SIZE]
        url = (
            "https://displaycatalog.mp.microsoft.com/v7.0/products"
            f"?bigIds={','.join(batch)}&market={MARKET}&languages={LANGUAGE}"
        )
        data = fetch_json(url)
        for p in data.get("Products", []):
            localized = (p.get("LocalizedProperties") or [{}])[0]
            products.append({
                "product_id": p.get("ProductId"),
                "title": localized.get("ProductTitle"),
                "developer": localized.get("DeveloperName"),
                "publisher": localized.get("PublisherName"),
            })
    return products


def main() -> None:
    findings = {}
    for pass_type in SIGL_IDS:
        ids = fetch_catalog_ids(pass_type)
        products = resolve_products(ids)
        findings[pass_type] = {
            "catalog_id_count": len(ids),
            "resolved_count": len(products),
            "sample_titles": [p["title"] for p in products[:10]],
        }
        print(f"{pass_type}: {len(ids)} ids, {len(products)} resolved")
        with open(f"gamepass_{pass_type}.json", "w") as f:
            json.dump(products, f, indent=2)

    with open("findings_gamepass.json", "w") as f:
        json.dump(findings, f, indent=2)
    print("\nWrote findings_gamepass.json and gamepass_<type>.json")


if __name__ == "__main__":
    sys.exit(main())
