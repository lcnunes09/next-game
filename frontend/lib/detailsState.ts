import type { Game, GameDetailsState } from "@/types"

/**
 * Front-end twin of the backend rule in `backend/schemas.py` (`game_details_state`).
 *
 * A game's details are `pending` until both lookups (genres and play-time
 * estimate) have been attempted. After that they are `ready` if either one
 * found something, or `unavailable` if neither did. A zero play-time counts as
 * "found", exactly like the backend (`is not None`).
 */
export function settledDetailsState(game: Game): GameDetailsState {
  if (!game.igdb_enriched_at || !game.hltb_enriched_at) return "pending"
  const hasTimes = [game.hltb_main, game.hltb_extra, game.hltb_completionist, game.hltb_coop].some(
    (t) => t !== null && t !== undefined,
  )
  return (game.genres?.length ?? 0) > 0 || hasTimes ? "ready" : "unavailable"
}

/**
 * The state to show right now. The server's value is trusted unless it says
 * `pending`: an open detail view runs its own lookup, and once that fills the
 * game in, the screen should settle without waiting for the list to reload.
 * Rows that carry no state at all (catalog, recommendations) stay `undefined`.
 */
export function liveDetailsState(
  serverState: GameDetailsState | undefined,
  game: Game,
): GameDetailsState | undefined {
  if (serverState !== "pending") return serverState
  return settledDetailsState(game)
}
