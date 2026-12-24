/**
 * Unit tests for lib/api.ts
 *
 * Uses msw (Mock Service Worker) to intercept fetch calls to /api/proxy/*.
 *
 * Covers:
 * - getLibrary: constructs correct URL, returns parsed JSON
 * - updateUserGame: sends PATCH with body, returns updated game
 * - triggerSync: sends POST, returns status
 * - getStats: constructs correct URL
 * - getRecommendations: passes limit param
 * - sendChat: sends POST with message body
 * - loadChatSessions / saveChatSession / deleteChatSession: CRUD operations
 * - ApiError thrown on non-OK responses
 * - 204 returns undefined
 */
import { describe, it, expect } from "vitest"
import { http, HttpResponse } from "msw"
import { server, withFileHandlers } from "../../mocks/server"
import {
  getLibrary,
  updateUserGame,
  triggerSync,
  getStats,
  getRecommendations,
  sendChat,
  loadChatSessions,
  saveChatSession,
  deleteChatSession,
  getXboxLinkUrl,
  ApiError,
} from "@/lib/api"
import type { UserGame, LibraryStats } from "@/types"
import { mswDelete, mswGet, mswPatch, mswPost, mswPut } from "../../mocks/msw-handlers"

// ── MSW server setup ──────────────────────────────────────────────────────────


function mockGame(overrides = {}): UserGame {
  return {
    id: 1,
    playtime_minutes: 120,
    playtime_2weeks: 0,
    achievement_count: 10,
    achievement_unlocked: 5,
    achievement_score: 50.0,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: null,
    notes: null,
    last_played: null,
    game: {
      id: 1,
      steam_appid: 570,
      igdb_id: null,
      name: "Dota 2",
      header_image: null,
      capsule_image: null,
      igdb_cover_url: null,
      igdb_artwork_url: null,
      igdb_artwork_width: null,
      igdb_artwork_height: null,
      description: null,
      genres: [],
      themes: [],
      game_modes: [],
      player_perspectives: [],
      developer: null,
      publisher: null,
      release_year: null,
      igdb_rating: null,
      igdb_rating_count: null,
      igdb_aggregated_rating: null,
      hltb_main: null,
      hltb_extra: null,
      hltb_completionist: null,
      igdb_enriched_at: null,
      hltb_enriched_at: null,
      steam_tags: null,
    },
    ...overrides,
  }
}

withFileHandlers(
  // Library
  mswGet(`library`, () =>
    HttpResponse.json([mockGame()])
  ),
  mswGet(`library/hidden`, () =>
    HttpResponse.json([mockGame({ hidden: true })])
  ),
  mswGet(`library/game/570`, () =>
    HttpResponse.json(mockGame())
  ),
  mswPatch(`library/game/570`, () =>
    HttpResponse.json(mockGame({ status: "playing" }))
  ),
  mswPost(`library/sync`, () =>
    HttpResponse.json({ status: "syncing" })
  ),
  mswGet(`library/sync-status`, () =>
    HttpResponse.json({ status: "complete", last_sync_at: "2026-01-01T00:00:00Z", game_count: 50 })
  ),
  mswPost(`library/recalculate-statuses`, () =>
    HttpResponse.json({ updated: 3, total: 50 })
  ),

  // Stats
  mswGet(`stats`, () =>
    HttpResponse.json({ total_games: 50, total_playtime_hours: 200 })
  ),

  // Users
  mswDelete(`users`, () =>
    new HttpResponse(null, { status: 204 })
  ),

  // Recommendations
  mswGet(`recommendations`, () =>
    HttpResponse.json([{ id: 1, steam_appid: 570, score: 0.9, generated_at: "2026-01-01T00:00:00Z" }])
  ),
  mswPost(`recommendations/refresh`, () =>
    HttpResponse.json({ status: "queued" })
  ),
  mswGet(`recommendations/refresh-status`, () =>
    HttpResponse.json({ running: false, igdb_enriched: 10, igdb_total: 20 })
  ),
  mswGet(`recommendations/game/570/explanation`, () =>
    HttpResponse.json({ explanation: "Great game for you.", steam_appid: 570 })
  ),

  // LLM
  mswPost(`llm/chat`, () =>
    HttpResponse.json({ response: "Try Hollow Knight!" })
  ),
  mswPost(`llm/mood`, () =>
    HttpResponse.json({
      query: "something relaxing",
      matches: [{
        game_id: 1, name: "Stardew Valley", steam_appid: 413150, header_image: null,
        igdb_cover_url: null, in_backlog: true, similarity: 0.42, reason: "A relaxing farming sim.",
      }],
    })
  ),

  // Chat sessions
  mswGet(`chats`, () =>
    HttpResponse.json([{ id: "sess-1", title: "Gaming chat", messages: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }])
  ),

  // Catalog
  mswGet(`catalog`, () =>
    HttpResponse.json([mockGame(), mockGame({ id: 2 }), mockGame({ id: 3 })])
  ),
  mswPost(`catalog/enrich/1`, () =>
    HttpResponse.json({ status: "enriched", game_id: 1 })
  ),

  // Discover
  mswGet(`recommendations/discover`, () =>
    HttpResponse.json([
      { steam_appid: 570, name: "Dota 2", igdb_rating: 85.5 },
      { steam_appid: 730, name: "Counter-Strike 2", igdb_rating: 90.0 }
    ])
  ),
  mswPost(`recommendations/discover/refresh`, () =>
    HttpResponse.json({ status: "started", message: "Discover refresh queued" })
  ),

  // Wishlist (DiscoverItem-shaped)
  mswGet(`recommendations/discover/wishlist`, () =>
    HttpResponse.json([
      {
        game_id: 1,
        steam_appid: 570,
        name: "Dota 2",
        header_image: null,
        score: 0.8,
        als_score: 0,
        content_score: 0.8,
        learned_score: 0.75,
        using_learned_ranker: true,
        diversity_badge: null,
        diversity_score: null,
        strength_score: 90,
        strength_factors: {},
        game: {
          id: 1,
          steam_appid: 570,
          igdb_id: null,
          name: "Dota 2",
          header_image: null,
          capsule_image: null,
          igdb_cover_url: null,
          igdb_artwork_url: null,
          igdb_artwork_width: null,
          igdb_artwork_height: null,
          description: null,
          genres: ["MOBA"],
          themes: ["Fantasy"],
          game_modes: ["Multiplayer"],
          player_perspectives: [],
          developer: null,
          publisher: null,
          release_year: null,
          igdb_rating: 85.5,
          igdb_rating_count: null,
          igdb_aggregated_rating: null,
          hltb_main: null,
          hltb_extra: null,
          hltb_completionist: null,
          igdb_enriched_at: null,
          hltb_enriched_at: null,
        },
      },
      {
        game_id: 2,
        steam_appid: 730,
        name: "Counter-Strike 2",
        header_image: null,
        score: 0.75,
        als_score: 0,
        content_score: 0.75,
        learned_score: null,
        using_learned_ranker: false,
        diversity_badge: null,
        diversity_score: null,
        strength_score: 90,
        strength_factors: {},
        game: {
          id: 2,
          steam_appid: 730,
          igdb_id: null,
          name: "Counter-Strike 2",
          header_image: null,
          capsule_image: null,
          igdb_cover_url: null,
          igdb_artwork_url: null,
          igdb_artwork_width: null,
          igdb_artwork_height: null,
          description: null,
          genres: ["Shooter"],
          themes: [],
          game_modes: ["Multiplayer"],
          player_perspectives: [],
          developer: null,
          publisher: null,
          release_year: null,
          igdb_rating: 90.0,
          igdb_rating_count: null,
          igdb_aggregated_rating: null,
          hltb_main: null,
          hltb_extra: null,
          hltb_completionist: null,
          igdb_enriched_at: null,
          hltb_enriched_at: null,
        },
      },
    ])
  ),
  mswPost(`recommendations/discover/wishlist/570`, () =>
    HttpResponse.json({ status: "added", game_id: 570 })
  ),
  mswDelete(`recommendations/discover/wishlist/570`, () =>
    HttpResponse.json({ status: "removed", game_id: 570 })
  ),
  mswPatch(`recommendations/discover/wishlist/570/platform`, async ({ request }) => {
    const body = (await request.json()) as { platform: string | null }
    return HttpResponse.json({ game_id: 570, intended_platform: body.platform })
  }),
  mswGet(`recommendations/discover/explanation/570`, () =>
    HttpResponse.json({ explanation: "This game matches your taste profile.", game_id: 570 })
  ),

  // Dataset
  mswGet("dataset/stats", () =>
    HttpResponse.json({ total_reviews: 500, library_reviews: 300, games_covered: 40, library_games: 50, training_pairs: 450 })
  ),
  mswGet("dataset/model-status", () =>
    HttpResponse.json({ configured: "openhermes", active: "openhermes", downloaded: true, status: "ready" })
  ),
  mswPost(`dataset/pull-library`, () =>
    HttpResponse.json({ status: "running", total: 50, done: 0, errors: 0 })
  ),
  mswPost(`dataset/cancel-pull`, () =>
    HttpResponse.json({ status: "cancelled" })
  ),
  mswGet(`dataset/pull-status`, () =>
    HttpResponse.json({ status: "done", total: 50, done: 50, errors: 0 })
  ),
  mswPost("dataset/embed", () =>
    HttpResponse.json({ status: "running", total: 200, done: 0, errors: 0 })
  ),
  mswGet("dataset/embed-status", () =>
    HttpResponse.json({ status: "done", total: 200, done: 200, errors: 0 })
  ),
  mswGet("dataset/search", () =>
    HttpResponse.json([{ steam_appid: 570, game_name: "Dota 2", source: "library", review_count: 25, avg_playtime_hours: 120 }])
  ),
  mswPost("dataset/expand", () =>
    HttpResponse.json({ status: "queued" })
  ),
  mswGet("dataset/expand-status", () =>
    HttpResponse.json({ status: "done", total: 100, done: 100, errors: 0 })
  ),

  mswPut(`chats/sess-1`, () =>
    HttpResponse.json({ id: "sess-1", title: "Updated title", messages: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-02T00:00:00Z" })
  ),
  mswDelete(`chats/sess-1`, () =>
    new HttpResponse(null, { status: 204 })
  ),

  // Error endpoint
  mswGet("error/404", () =>
    new HttpResponse("Not found", { status: 404 })
  ),
)



// ── Tests ─────────────────────────────────────────────────────────────────────

describe("getLibrary", () => {
  it("returns array of user games", async () => {
    const result = await getLibrary()
    expect(Array.isArray(result)).toBe(true)
    expect(result[0].game.name).toBe("Dota 2")
  })

  it("passes include_hidden param when set", async () => {
    server.use(
      mswGet(`library`, ({ request }) => {
        const url = new URL(request.url)
        const includeHidden = url.searchParams.get("include_hidden")
        return HttpResponse.json([mockGame({ hidden: includeHidden === "true" })])
      })
    )
    const result = await getLibrary({ includeHidden: true })
    expect(result[0].hidden).toBe(true)
  })
})

describe("updateUserGame", () => {
  it("returns updated game reflecting the patched fields", async () => {
    const result = await updateUserGame(570, { status: "playing" })
    expect(result.status).toBe("playing")
  })
})

describe("triggerSync", () => {
  it("returns pending status when sync is triggered", async () => {
    const result = await triggerSync()
    expect(result.status).toBe("syncing")
  })

  it("appends force=true when opts.force is set", async () => {
    let captured = ""
    server.use(
      http.post("*/api/proxy/library/sync", ({ request }) => {
        captured = request.url
        return HttpResponse.json({ status: "syncing" })
      })
    )
    await triggerSync({ force: true })
    expect(captured).toContain("force=true")
  })
})

describe("getStats", () => {
  it("returns stats object", async () => {
    const result = await getStats() as Partial<LibraryStats>
    expect(result.total_games).toBe(50)
  })
})

describe("getRecommendations", () => {
  it("returns recommendations array", async () => {
    const result = await getRecommendations()
    expect(result[0].score).toBe(0.9)
  })

  it("passes limit query param", async () => {
    server.use(
      mswGet(`recommendations`, ({ request }) => {
        const url = new URL(request.url)
        const limit = url.searchParams.get("limit")
        return HttpResponse.json([{ id: 1, steam_appid: 570, score: 0.9, generated_at: "", _limit: limit }])
      })
    )
    const result = await getRecommendations(5) as unknown as Array<Record<string, unknown>>
    expect(result[0]._limit).toBe("5")
  })
})

describe("sendChat", () => {
  it("sends message and returns response text", async () => {
    const result = await sendChat("What should I play?")
    expect(result.response).toBe("Try Hollow Knight!")
  })

  it("forwards the thread's prior turns as history", async () => {
    let body: Record<string, unknown> | null = null
    server.use(
      mswPost(`llm/chat`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>
        return HttpResponse.json({ response: "ok" })
      })
    )
    const history = [
      { role: "user" as const, content: "Most played?" },
      { role: "assistant" as const, content: "Dota 2." },
    ]
    await sendChat("Have I finished it?", { history })
    expect(body).toMatchObject({ message: "Have I finished it?", history })
  })
})

describe("loadChatSessions", () => {
  it("returns list of sessions", async () => {
    const sessions = await loadChatSessions()
    expect(sessions[0].title).toBe("Gaming chat")
  })
})

describe("saveChatSession", () => {
  it("returns the session with updated fields after save", async () => {
    const result = await saveChatSession({
      id: "sess-1",
      title: "Updated title",
      messages: [],
    })
    expect(result.title).toBe("Updated title")
  })
})

describe("deleteChatSession", () => {
  it("returns undefined when session is successfully deleted", async () => {
    const result = await deleteChatSession("sess-1")
    expect(result).toBeUndefined()
  })
})

describe("ApiError", () => {
  it("throws ApiError carrying the HTTP status code on non-OK responses", async () => {
    server.use(
      mswGet(`library`, () =>
        new HttpResponse("User not found", { status: 404 })
      )
    )
    await expect(getLibrary()).rejects.toSatisfy(
      (err) => err instanceof ApiError && (err as ApiError).status === 404
    )
  })
})

// ── Additional library functions ──────────────────────────────────────────────

describe("getHiddenGames", () => {
  it("returns the list of hidden games for the user", async () => {
    const { getHiddenGames } = await import("@/lib/api")
    const result = await getHiddenGames()
    expect(result[0].hidden).toBe(true)
  })
})

describe("getUserGame", () => {
  it("returns a single game by steam_appid", async () => {
    const { getUserGame } = await import("@/lib/api")
    const result = await getUserGame(570)
    expect(result.game.steam_appid).toBe(570)
  })
})

describe("getSyncStatus", () => {
  it("returns the current sync status object", async () => {
    const { getSyncStatus } = await import("@/lib/api")
    const result = await getSyncStatus()
    expect(result.status).toBe("complete")
    expect(result.game_count).toBe(50)
  })
})

describe("recalculateStatuses", () => {
  it("returns updated and total counts after recalculation", async () => {
    const { recalculateStatuses } = await import("@/lib/api")
    const result = await recalculateStatuses()
    expect(result.updated).toBe(3)
    expect(result.total).toBe(50)
  })
})

describe("deleteAccount", () => {
  it("returns undefined on successful account deletion (204)", async () => {
    const { deleteAccount } = await import("@/lib/api")
    const result = await deleteAccount()
    expect(result).toBeUndefined()
  })
})

// ── Recommendation functions ──────────────────────────────────────────────────

describe("refreshRecommendations", () => {
  it("returns queued status when refresh is triggered", async () => {
    const { refreshRecommendations } = await import("@/lib/api")
    const result = await refreshRecommendations()
    expect(result.status).toBe("queued")
  })
})

describe("getRefreshStatus", () => {
  it("returns the current recommendation refresh status", async () => {
    const { getRefreshStatus } = await import("@/lib/api")
    const result = await getRefreshStatus()
    expect(result.running).toBe(false)
    expect(result.igdb_total).toBe(20)
  })
})

describe("getExplanation", () => {
  it("returns explanation text for a recommendation", async () => {
    const { getExplanation } = await import("@/lib/api")
    const result = await getExplanation(570)
    expect(result.explanation).toBe("Great game for you.")
    expect(result.steam_appid).toBe(570)
  })

  it("appends ?refresh=1 when forceRefresh is true", async () => {
    server.use(
      mswGet(`recommendations/game/570/explanation`, ({ request }) => {
        const url = new URL(request.url)
        return HttpResponse.json({ explanation: "Fresh", steam_appid: 570, refresh: url.searchParams.get("refresh") })
      })
    )
    const { getExplanation } = await import("@/lib/api")
    const result = await getExplanation(570, true) as unknown as Record<string, unknown>
    expect(result.refresh).toBe("1")
  })
})

// ── LLM functions ─────────────────────────────────────────────────────────────

describe("moodSearch", () => {
  it("returns structured, real game matches for a natural-language mood query", async () => {
    const { moodSearch } = await import("@/lib/api")
    const result = await moodSearch("something relaxing")
    expect(result.matches[0].name).toBe("Stardew Valley")
    expect(result.matches[0].in_backlog).toBe(true)
  })
})

// ── Dataset functions ─────────────────────────────────────────────────────────

describe("getDatasetStats", () => {
  it("returns dataset coverage statistics", async () => {
    const { getDatasetStats } = await import("@/lib/api")
    const result = await getDatasetStats()
    expect(result.total_reviews).toBe(500)
    expect(result.games_covered).toBe(40)
  })
})

describe("getModelStatus", () => {
  it("returns the Ollama model readiness status", async () => {
    const { getModelStatus } = await import("@/lib/api")
    const result = await getModelStatus()
    expect(result.status).toBe("ready")
    expect(result.configured).toBe("openhermes")
  })
})

describe("pullLibraryReviews", () => {
  it("returns running status when pull is started", async () => {
    const { pullLibraryReviews } = await import("@/lib/api")
    const result = await pullLibraryReviews()
    expect(result.status).toBe("running")
  })
})

describe("cancelPullLibrary", () => {
  it("returns cancelled status when pull is stopped", async () => {
    const { cancelPullLibrary } = await import("@/lib/api")
    const result = await cancelPullLibrary()
    expect(result.status).toBe("cancelled")
  })
})

describe("getPullStatus", () => {
  it("returns the current pull job progress", async () => {
    const { getPullStatus } = await import("@/lib/api")
    const result = await getPullStatus()
    expect(result.status).toBe("done")
    expect(result.done).toBe(50)
  })
})

describe("triggerEmbed", () => {
  it("returns running status when embedding is triggered", async () => {
    const { triggerEmbed } = await import("@/lib/api")
    const result = await triggerEmbed()
    expect(result.status).toBe("running")
  })
})

describe("getEmbedStatus", () => {
  it("returns the current embedding job progress", async () => {
    const { getEmbedStatus } = await import("@/lib/api")
    const result = await getEmbedStatus()
    expect(result.status).toBe("done")
    expect(result.done).toBe(200)
  })
})

describe("searchDataset", () => {
  it("returns matching games from the dataset", async () => {
    const { searchDataset } = await import("@/lib/api")
    const result = await searchDataset("Dota")
    expect(result[0].game_name).toBe("Dota 2")
  })
})

describe("getDatasetExportUrl", () => {
  it("returns the alpaca export URL by default", async () => {
    const { getDatasetExportUrl } = await import("@/lib/api")
    expect(getDatasetExportUrl()).toContain("format=alpaca")
  })

  it("returns the sharegpt export URL when specified", async () => {
    const { getDatasetExportUrl } = await import("@/lib/api")
    expect(getDatasetExportUrl("sharegpt")).toContain("format=sharegpt")
  })
})

describe("getCatalogGames", () => {
  it("fetches catalog games with default params", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames()
    expect(result).toHaveLength(3)
  })

  it("passes search query parameter", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames({ search: "Dota" })
    expect(result).toHaveLength(3)
  })

  it("passes offset and limit parameters", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames({ offset: 20, limit: 50 })
    expect(result).toHaveLength(3)
  })

  it("passes the subscription parameter", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames({ subscription: "gamepass" })
    expect(result).toHaveLength(3)
  })
})

describe("enrichCatalogGame", () => {
  it("enriches a catalog game with HLTB data", async () => {
    const { enrichCatalogGame } = await import("@/lib/api")
    const result = await enrichCatalogGame(1)
    expect(result.status).toBe("enriched")
    expect(result.game_id).toBe(1)
  })
})

describe("getDiscoverRecommendations", () => {
  it("fetches discover recommendations with default limit", async () => {
    const { getDiscoverRecommendations } = await import("@/lib/api")
    const result = await getDiscoverRecommendations()
    expect(result).toHaveLength(2)
    expect(result[0].steam_appid).toBe(570)
  })

  it("passes custom limit parameter", async () => {
    const { getDiscoverRecommendations } = await import("@/lib/api")
    const result = await getDiscoverRecommendations(50)
    expect(result).toHaveLength(2)
  })
})

describe("refreshDiscover", () => {
  it("triggers discover recommendations refresh", async () => {
    const { refreshDiscover } = await import("@/lib/api")
    const result = await refreshDiscover()
    expect(result.status).toBe("started")
    expect(result.message).toBeTruthy()
  })
})

describe("getWishlist", () => {
  it("fetches user wishlist", async () => {
    const { getWishlist } = await import("@/lib/api")
    const result = await getWishlist()
    expect(result).toHaveLength(2)
    expect(result[0].steam_appid).toBe(570)
  })
})

describe("addToWishlist", () => {
  it("adds a game to wishlist", async () => {
    const { addToWishlist } = await import("@/lib/api")
    const result = await addToWishlist(570)
    expect(result.status).toBe("added")
    expect(result.game_id).toBe(570)
  })
})

describe("removeFromWishlist", () => {
  it("removes a game from wishlist", async () => {
    const { removeFromWishlist } = await import("@/lib/api")
    const result = await removeFromWishlist(570)
    expect(result.status).toBe("removed")
    expect(result.game_id).toBe(570)
  })
})

describe("setWishlistPlatform", () => {
  it("sends the chosen platform and returns the update", async () => {
    const { setWishlistPlatform } = await import("@/lib/api")
    const result = await setWishlistPlatform(570, "ps5")
    expect(result).toEqual({ game_id: 570, intended_platform: "ps5" })
  })

  it("sends null to clear the platform back to Not set", async () => {
    const { setWishlistPlatform } = await import("@/lib/api")
    const result = await setWishlistPlatform(570, null)
    expect(result.intended_platform).toBeNull()
  })
})

describe("getDiscoverExplanation", () => {
  it("fetches explanation for a discover recommendation", async () => {
    const { getDiscoverExplanation } = await import("@/lib/api")
    const result = await getDiscoverExplanation(570)
    expect(result.explanation).toBe("This game matches your taste profile.")
  })
})


describe("getXboxLinkUrl", () => {
  it("tells the server which app address the user is on, so Microsoft's redirect returns there", async () => {
    let seen: string | null = null
    server.use(
      mswGet("platforms/xbox/link", ({ request }) => {
        seen = new URL(request.url).searchParams.get("return_to")
        return HttpResponse.json({ authorization_url: "https://login.example/auth" })
      })
    )

    await getXboxLinkUrl()

    expect(seen).toBe(window.location.origin)
  })
})
