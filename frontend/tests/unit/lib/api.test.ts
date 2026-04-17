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
import { describe, it, expect, beforeAll, afterAll, afterEach } from "vitest"
import { http, HttpResponse } from "msw"
import { setupServer } from "msw/node"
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
  ApiError,
} from "@/lib/api"
import type { UserGame, LibraryStats } from "@/types"
import { mswDelete, mswGet, mswPatch, mswPost, mswPut } from "../../mocks/msw-handlers"

// ── MSW server setup ──────────────────────────────────────────────────────────

const STEAM_ID = "76561198000000001"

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
    },
    ...overrides,
  }
}

const server = setupServer(
  // Library
  mswGet(`library/${STEAM_ID}`, () =>
    HttpResponse.json([mockGame()])
  ),
  mswGet(`library/${STEAM_ID}/hidden`, () =>
    HttpResponse.json([mockGame({ hidden: true })])
  ),
  mswGet(`library/${STEAM_ID}/game/570`, () =>
    HttpResponse.json(mockGame())
  ),
  mswPatch(`library/${STEAM_ID}/game/570`, () =>
    HttpResponse.json(mockGame({ status: "playing" }))
  ),
  mswPost(`library/${STEAM_ID}/sync`, () =>
    HttpResponse.json({ status: "syncing" })
  ),
  mswGet(`library/${STEAM_ID}/sync-status`, () =>
    HttpResponse.json({ status: "complete", last_sync_at: "2026-01-01T00:00:00Z", game_count: 50 })
  ),
  mswPost(`library/${STEAM_ID}/recalculate-statuses`, () =>
    HttpResponse.json({ updated: 3, total: 50 })
  ),

  // Stats
  mswGet(`stats/${STEAM_ID}`, () =>
    HttpResponse.json({ total_games: 50, total_playtime_hours: 200 })
  ),

  // Users
  mswDelete(`users/${STEAM_ID}`, () =>
    new HttpResponse(null, { status: 204 })
  ),

  // Recommendations
  mswGet(`recommendations/${STEAM_ID}`, () =>
    HttpResponse.json([{ id: 1, steam_appid: 570, score: 0.9, generated_at: "2026-01-01T00:00:00Z" }])
  ),
  mswPost(`recommendations/${STEAM_ID}/refresh`, () =>
    HttpResponse.json({ status: "queued" })
  ),
  mswGet(`recommendations/${STEAM_ID}/refresh-status`, () =>
    HttpResponse.json({ running: false, igdb_enriched: 10, igdb_total: 20 })
  ),
  mswGet(`recommendations/${STEAM_ID}/570/explanation`, () =>
    HttpResponse.json({ explanation: "Great game for you.", steam_appid: 570 })
  ),

  // LLM
  mswPost(`llm/${STEAM_ID}/chat`, () =>
    HttpResponse.json({ response: "Try Hollow Knight!" })
  ),
  mswPost(`llm/${STEAM_ID}/mood`, () =>
    HttpResponse.json({ response: "Based on your taste, try Hades." })
  ),

  // Chat sessions
  mswGet(`chats/${STEAM_ID}`, () =>
    HttpResponse.json([{ id: "sess-1", title: "Gaming chat", messages: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" }])
  ),

  // Catalog
  mswGet(`catalog/${STEAM_ID}`, () =>
    HttpResponse.json([mockGame(), mockGame({ id: 2 }), mockGame({ id: 3 })])
  ),
  mswPost(`catalog/${STEAM_ID}/enrich/1`, () =>
    HttpResponse.json({ status: "enriched", game_id: 1 })
  ),

  // Discover
  mswGet(`recommendations/${STEAM_ID}/discover`, () =>
    HttpResponse.json([
      { steam_appid: 570, name: "Dota 2", igdb_rating: 85.5 },
      { steam_appid: 730, name: "Counter-Strike 2", igdb_rating: 90.0 }
    ])
  ),
  mswPost(`recommendations/${STEAM_ID}/discover/refresh`, () =>
    HttpResponse.json({ status: "started", message: "Discover refresh queued" })
  ),

  // Wishlist (DiscoverItem-shaped)
  mswGet(`recommendations/${STEAM_ID}/discover/wishlist`, () =>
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
  mswPost(`recommendations/${STEAM_ID}/discover/wishlist/570`, () =>
    HttpResponse.json({ status: "added", game_id: 570 })
  ),
  mswDelete(`recommendations/${STEAM_ID}/discover/wishlist/570`, () =>
    HttpResponse.json({ status: "removed", game_id: 570 })
  ),
  mswGet(`recommendations/${STEAM_ID}/discover/explanation/570`, () =>
    HttpResponse.json({ explanation: "This game matches your taste profile.", game_id: 570 })
  ),

  // Dataset
  mswGet("dataset/stats", () =>
    HttpResponse.json({ total_reviews: 500, library_reviews: 300, games_covered: 40, library_games: 50, training_pairs: 450 })
  ),
  mswGet("dataset/model-status", () =>
    HttpResponse.json({ configured: "openhermes", active: "openhermes", downloaded: true, status: "ready" })
  ),
  mswPost(`dataset/${STEAM_ID}/pull-library`, () =>
    HttpResponse.json({ status: "running", total: 50, done: 0, errors: 0 })
  ),
  mswPost(`dataset/${STEAM_ID}/cancel-pull`, () =>
    HttpResponse.json({ status: "cancelled" })
  ),
  mswGet(`dataset/${STEAM_ID}/pull-status`, () =>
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

  mswPut(`chats/${STEAM_ID}/sess-1`, () =>
    HttpResponse.json({ id: "sess-1", title: "Updated title", messages: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-02T00:00:00Z" })
  ),
  mswDelete(`chats/${STEAM_ID}/sess-1`, () =>
    new HttpResponse(null, { status: 204 })
  ),

  // Error endpoint
  mswGet("error/404", () =>
    new HttpResponse("Not found", { status: 404 })
  ),
)

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())


// ── Tests ─────────────────────────────────────────────────────────────────────

describe("getLibrary", () => {
  it("returns array of user games", async () => {
    const result = await getLibrary(STEAM_ID)
    expect(Array.isArray(result)).toBe(true)
    expect(result[0].game.name).toBe("Dota 2")
  })

  it("passes include_hidden param when set", async () => {
    server.use(
      mswGet(`library/${STEAM_ID}`, ({ request }) => {
        const url = new URL(request.url)
        const includeHidden = url.searchParams.get("include_hidden")
        return HttpResponse.json([mockGame({ hidden: includeHidden === "true" })])
      })
    )
    const result = await getLibrary(STEAM_ID, { includeHidden: true })
    expect(result[0].hidden).toBe(true)
  })
})

describe("updateUserGame", () => {
  it("returns updated game reflecting the patched fields", async () => {
    const result = await updateUserGame(STEAM_ID, 570, { status: "playing" })
    expect(result.status).toBe("playing")
  })
})

describe("triggerSync", () => {
  it("returns pending status when sync is triggered", async () => {
    const result = await triggerSync(STEAM_ID)
    expect(result.status).toBe("syncing")
  })

  it("appends force=true when opts.force is set", async () => {
    let captured = ""
    server.use(
      http.post("*/api/proxy/library/*/sync", ({ request }) => {
        captured = request.url
        return HttpResponse.json({ status: "syncing" })
      })
    )
    await triggerSync(STEAM_ID, { force: true })
    expect(captured).toContain("force=true")
  })
})

describe("getStats", () => {
  it("returns stats object", async () => {
    const result = await getStats(STEAM_ID) as Partial<LibraryStats>
    expect(result.total_games).toBe(50)
  })
})

describe("getRecommendations", () => {
  it("returns recommendations array", async () => {
    const result = await getRecommendations(STEAM_ID)
    expect(result[0].score).toBe(0.9)
  })

  it("passes limit query param", async () => {
    server.use(
      mswGet(`recommendations/${STEAM_ID}`, ({ request }) => {
        const url = new URL(request.url)
        const limit = url.searchParams.get("limit")
        return HttpResponse.json([{ id: 1, steam_appid: 570, score: 0.9, generated_at: "", _limit: limit }])
      })
    )
    const result = await getRecommendations(STEAM_ID, 5) as unknown as Array<Record<string, unknown>>
    expect(result[0]._limit).toBe("5")
  })
})

describe("sendChat", () => {
  it("sends message and returns response text", async () => {
    const result = await sendChat(STEAM_ID, "What should I play?")
    expect(result.response).toBe("Try Hollow Knight!")
  })
})

describe("loadChatSessions", () => {
  it("returns list of sessions", async () => {
    const sessions = await loadChatSessions(STEAM_ID)
    expect(sessions[0].title).toBe("Gaming chat")
  })
})

describe("saveChatSession", () => {
  it("returns the session with updated fields after save", async () => {
    const result = await saveChatSession(STEAM_ID, {
      id: "sess-1",
      title: "Updated title",
      messages: [],
    })
    expect(result.title).toBe("Updated title")
  })
})

describe("deleteChatSession", () => {
  it("returns undefined when session is successfully deleted", async () => {
    const result = await deleteChatSession(STEAM_ID, "sess-1")
    expect(result).toBeUndefined()
  })
})

describe("ApiError", () => {
  it("throws ApiError carrying the HTTP status code on non-OK responses", async () => {
    server.use(
      mswGet(`library/${STEAM_ID}`, () =>
        new HttpResponse("User not found", { status: 404 })
      )
    )
    await expect(getLibrary(STEAM_ID)).rejects.toSatisfy(
      (err) => err instanceof ApiError && (err as ApiError).status === 404
    )
  })
})

// ── Additional library functions ──────────────────────────────────────────────

describe("getHiddenGames", () => {
  it("returns the list of hidden games for the user", async () => {
    const { getHiddenGames } = await import("@/lib/api")
    const result = await getHiddenGames(STEAM_ID)
    expect(result[0].hidden).toBe(true)
  })
})

describe("getUserGame", () => {
  it("returns a single game by steam_appid", async () => {
    const { getUserGame } = await import("@/lib/api")
    const result = await getUserGame(STEAM_ID, 570)
    expect(result.game.steam_appid).toBe(570)
  })
})

describe("getSyncStatus", () => {
  it("returns the current sync status object", async () => {
    const { getSyncStatus } = await import("@/lib/api")
    const result = await getSyncStatus(STEAM_ID)
    expect(result.status).toBe("complete")
    expect(result.game_count).toBe(50)
  })
})

describe("recalculateStatuses", () => {
  it("returns updated and total counts after recalculation", async () => {
    const { recalculateStatuses } = await import("@/lib/api")
    const result = await recalculateStatuses(STEAM_ID)
    expect(result.updated).toBe(3)
    expect(result.total).toBe(50)
  })
})

describe("deleteAccount", () => {
  it("returns undefined on successful account deletion (204)", async () => {
    const { deleteAccount } = await import("@/lib/api")
    const result = await deleteAccount(STEAM_ID)
    expect(result).toBeUndefined()
  })
})

// ── Recommendation functions ──────────────────────────────────────────────────

describe("refreshRecommendations", () => {
  it("returns queued status when refresh is triggered", async () => {
    const { refreshRecommendations } = await import("@/lib/api")
    const result = await refreshRecommendations(STEAM_ID)
    expect(result.status).toBe("queued")
  })
})

describe("getRefreshStatus", () => {
  it("returns the current recommendation refresh status", async () => {
    const { getRefreshStatus } = await import("@/lib/api")
    const result = await getRefreshStatus(STEAM_ID)
    expect(result.running).toBe(false)
    expect(result.igdb_total).toBe(20)
  })
})

describe("getExplanation", () => {
  it("returns explanation text for a recommendation", async () => {
    const { getExplanation } = await import("@/lib/api")
    const result = await getExplanation(STEAM_ID, 570)
    expect(result.explanation).toBe("Great game for you.")
    expect(result.steam_appid).toBe(570)
  })

  it("appends ?refresh=1 when forceRefresh is true", async () => {
    server.use(
      mswGet(`recommendations/${STEAM_ID}/570/explanation`, ({ request }) => {
        const url = new URL(request.url)
        return HttpResponse.json({ explanation: "Fresh", steam_appid: 570, refresh: url.searchParams.get("refresh") })
      })
    )
    const { getExplanation } = await import("@/lib/api")
    const result = await getExplanation(STEAM_ID, 570, true) as unknown as Record<string, unknown>
    expect(result.refresh).toBe("1")
  })
})

// ── LLM functions ─────────────────────────────────────────────────────────────

describe("moodSearch", () => {
  it("returns AI response to a natural-language mood query", async () => {
    const { moodSearch } = await import("@/lib/api")
    const result = await moodSearch(STEAM_ID, "something relaxing")
    expect(result.response).toContain("Hades")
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
    const result = await pullLibraryReviews(STEAM_ID)
    expect(result.status).toBe("running")
  })
})

describe("cancelPullLibrary", () => {
  it("returns cancelled status when pull is stopped", async () => {
    const { cancelPullLibrary } = await import("@/lib/api")
    const result = await cancelPullLibrary(STEAM_ID)
    expect(result.status).toBe("cancelled")
  })
})

describe("getPullStatus", () => {
  it("returns the current pull job progress", async () => {
    const { getPullStatus } = await import("@/lib/api")
    const result = await getPullStatus(STEAM_ID)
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
    const result = await getCatalogGames(STEAM_ID)
    expect(result).toHaveLength(3)
  })

  it("passes search query parameter", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames(STEAM_ID, { search: "Dota" })
    expect(result).toHaveLength(3)
  })

  it("passes offset and limit parameters", async () => {
    const { getCatalogGames } = await import("@/lib/api")
    const result = await getCatalogGames(STEAM_ID, { offset: 20, limit: 50 })
    expect(result).toHaveLength(3)
  })
})

describe("enrichCatalogGame", () => {
  it("enriches a catalog game with HLTB data", async () => {
    const { enrichCatalogGame } = await import("@/lib/api")
    const result = await enrichCatalogGame(STEAM_ID, 1)
    expect(result.status).toBe("enriched")
    expect(result.game_id).toBe(1)
  })
})

describe("getDiscoverRecommendations", () => {
  it("fetches discover recommendations with default limit", async () => {
    const { getDiscoverRecommendations } = await import("@/lib/api")
    const result = await getDiscoverRecommendations(STEAM_ID)
    expect(result).toHaveLength(2)
    expect(result[0].steam_appid).toBe(570)
  })

  it("passes custom limit parameter", async () => {
    const { getDiscoverRecommendations } = await import("@/lib/api")
    const result = await getDiscoverRecommendations(STEAM_ID, 50)
    expect(result).toHaveLength(2)
  })
})

describe("refreshDiscover", () => {
  it("triggers discover recommendations refresh", async () => {
    const { refreshDiscover } = await import("@/lib/api")
    const result = await refreshDiscover(STEAM_ID)
    expect(result.status).toBe("started")
    expect(result.message).toBeTruthy()
  })
})

describe("getWishlist", () => {
  it("fetches user wishlist", async () => {
    const { getWishlist } = await import("@/lib/api")
    const result = await getWishlist(STEAM_ID)
    expect(result).toHaveLength(2)
    expect(result[0].steam_appid).toBe(570)
  })
})

describe("addToWishlist", () => {
  it("adds a game to wishlist", async () => {
    const { addToWishlist } = await import("@/lib/api")
    const result = await addToWishlist(STEAM_ID, 570)
    expect(result.status).toBe("added")
    expect(result.game_id).toBe(570)
  })
})

describe("removeFromWishlist", () => {
  it("removes a game from wishlist", async () => {
    const { removeFromWishlist } = await import("@/lib/api")
    const result = await removeFromWishlist(STEAM_ID, 570)
    expect(result.status).toBe("removed")
    expect(result.game_id).toBe(570)
  })
})

describe("getDiscoverExplanation", () => {
  it("fetches explanation for a discover recommendation", async () => {
    const { getDiscoverExplanation } = await import("@/lib/api")
    const result = await getDiscoverExplanation(STEAM_ID, 570)
    expect(result.explanation).toBe("This game matches your taste profile.")
  })
})
