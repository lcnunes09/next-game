import type { UserGame } from "@/types"

/**
 * Collapse rows the catalog holds more than once for the same game.
 *
 * IGDB carries separate entries for some titles — a regional release, a bundle
 * edition — so importing it can leave two rows with the same name. When one of
 * them is the copy you own, that is the one to keep: dropping it in favour of
 * an unowned twin hides the "In library" marker on a game you actually have.
 */
export function dedupeCatalogGames(games: UserGame[]): UserGame[] {
  const seen = new Map<string, UserGame>()

  for (const userGame of games) {
    const key = userGame.game.name.toLowerCase().trim()
    const existing = seen.get(key)

    if (!existing || isBetterRow(userGame, existing)) {
      seen.set(key, userGame)
    }
  }

  return Array.from(seen.values())
}

function isBetterRow(candidate: UserGame, existing: UserGame): boolean {
  const owned = Boolean(candidate.in_library)
  const existingOwned = Boolean(existing.in_library)

  if (owned !== existingOwned) return owned

  // Same ownership: prefer the row that can reach the Steam store.
  return Boolean(candidate.game.steam_appid) && !existing.game.steam_appid
}
