/**
 * API mock helpers for E2E tests.
 *
 * Routes /api/proxy/* requests to mock responses so E2E tests
 * don't require a running FastAPI backend or Steam API.
 *
 * IMPORTANT: Playwright matches routes in registration order — the FIRST
 * matching handler wins. Always register specific paths before generic globs.
 */
import { Page } from "@playwright/test"
import type { UserGame, Recommendation, LibraryStats } from "@/types"

// ── Fixtures ──────────────────────────────────────────────────────────────────

export const TEST_STEAM_ID = "76561198000000001"

function mockGame(overrides: Partial<UserGame["game"]> = {}): UserGame["game"] {
  return {
    id: 1,
    steam_appid: 570,
    igdb_id: 126459,
    name: "Hollow Knight",
    header_image: "https://cdn.cloudflare.steamstatic.com/steam/apps/570/header.jpg",
    capsule_image: null,
    description: "A challenging metroidvania set in an ancient underground kingdom.",
    genres: ["Platform", "Adventure", "Indie"],
    themes: ["Fantasy", "Action"],
    game_modes: ["Single player"],
    player_perspectives: ["Side view"],
    developer: "Team Cherry",
    publisher: "Team Cherry",
    release_year: 2017,
    igdb_rating: 90.0,
    igdb_rating_count: 5000,
    igdb_aggregated_rating: 92.0,
    hltb_main: 26.0,
    hltb_extra: 40.5,
    hltb_completionist: 55.0,
    igdb_enriched_at: null,
    hltb_enriched_at: null,
    ...overrides,
  }
}

function mockUserGame(overrides: Partial<UserGame> = {}): UserGame {
  return {
    id: 1,
    playtime_minutes: 360,
    playtime_2weeks: 0,
    achievement_count: 20,
    achievement_unlocked: 15,
    achievement_score: 75.0,
    status: "playing",
    status_locked: false,
    is_favorite: false,
    hidden: false,
    personal_rating: 8,
    notes: null,
    last_played: "2026-01-01T00:00:00Z",
    game: mockGame(),
    ...overrides,
  }
}

function mockRecommendation(overrides: Partial<Recommendation> = {}): Recommendation {
  return {
    id: 1,
    game_id: 1,
    steam_appid: 1145360,
    name: "Hades",
    header_image: "https://cdn.cloudflare.steamstatic.com/steam/apps/1145360/header.jpg",
    score: 0.91,
    als_score: 0.0,
    content_score: 0.91,
    learned_score: null,
    using_learned_ranker: null,
    diversity_badge: null,
    diversity_score: null,
    explanation_text: "Based on your love of challenging action games, Hades is a perfect fit.",
    generated_at: "2026-01-01T00:00:00Z",
    game: mockGame({
      steam_appid: 1145360,
      name: "Hades",
      genres: ["Action", "Indie", "RPG"],
    }),
    ...overrides,
  }
}

const MOCK_STATS: LibraryStats = {
  total_games: 3,
  total_playtime_hours: 26.0,
  avg_playtime_hours: 8.7,
  library_since_year: 2019,
  recently_active_count: 1,
  played_count: 1,
  playing_count: 1,
  backlog_count: 1,
  paused_count: 0,
  abandoned_count: 0,
  total_achievements_unlocked: 15,
  total_achievements_possible: 20,
  perfect_games: 0,
  perfect_games_achievement_count: 0,
  games_with_achievements: 2,
  games_no_achievement_system: 1,
  avg_achievement_completion: 75.0,
  avg_rarity_score: 0.5,
  top_played: [{ name: "Hollow Knight", steam_appid: 570, playtime_minutes: 360, header_image: null }],
  top_played_this_year: [],
  top_genres: [{ genre: "Platform", count: 2 }, { genre: "Adventure", count: 2 }],
}

// ── Route installer ───────────────────────────────────────────────────────────

// Shared feedback store across page reloads for persistence testing
export const sharedFeedbackStore = new Map<number, { feedback_type: string; created_at: string }>()

/**
 * Install API route mocks on a Playwright page.
 *
 * Must be called BEFORE page.goto() — routes registered after navigation
 * will not intercept already-in-flight requests.
 *
 * Routes are registered most-specific first because Playwright matches
 * in registration order and the first matching handler wins.
 */
export async function mockApiRoutes(page: Page, options?: { clearFeedback?: boolean }): Promise<void> {
  const id = TEST_STEAM_ID
  
  // Optionally clear feedback store (default: keep for persistence testing)
  if (options?.clearFeedback) {
    sharedFeedbackStore.clear()
  }

  // ── Session ─────────────────────────────────────────────────────────────
  // Register first so the client-side session fetch always returns a user.
  await page.route("**/api/session", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ steamId: id, name: "E2E TestPlayer", avatar: "" }),
    })
  )

  // ── Profile ──────────────────────────────────────────────────────────────
  await page.route(`**/api/proxy/profile/${id}`, (route) => {
    const method = route.request().method()
    
    if (method === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          steam_id: id,
          display_name: "E2E TestPlayer",
          avatar_url: "https://avatars.steamstatic.com/test.jpg",
          questionnaire_completed_at: "2026-01-01T00:00:00Z", // IMPORTANT: Mark as completed
          created_at: "2026-01-01T00:00:00Z",
        }),
      })
    }
    
    // PATCH/POST for updates
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ success: true }),
    })
  })

  // ── Library — specific paths first ──────────────────────────────────────

  // Sync status (specific path — must come before generic library glob)
  await page.route(`**/api/proxy/library/${id}/sync-status`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "complete", last_sync_at: "2026-01-01T00:00:00Z", game_count: 3 }),
    })
  )

  // Hidden games list
  await page.route(`**/api/proxy/library/${id}/hidden`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([]),
    })
  )

  // Single game by appid
  await page.route(`**/api/proxy/library/${id}/game/**`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(mockUserGame()),
    })
  )

  // Library list + PATCH/POST — generic library catch-all (must come AFTER specific paths above)
  await page.route(`**/api/proxy/library/${id}**`, (route) => {
    const method = route.request().method()
    if (method === "PATCH") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(mockUserGame({ status: "playing" })),
      })
    }
    if (method === "POST") {
      return route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({ status: "syncing" }),
      })
    }
    // GET — return the library list
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify([
        mockUserGame(),
        mockUserGame({
          id: 2,
          status: "backlog",
          playtime_minutes: 0,
          game: mockGame({ steam_appid: 730, name: "CS2", genres: ["Shooter"], hltb_main: null }),
        }),
        mockUserGame({
          id: 3,
          status: "played",
          playtime_minutes: 1200,
          game: mockGame({ steam_appid: 292030, name: "The Witcher 3" }),
        }),
        // Include paused/abandoned so every status label is testable in E2E
        mockUserGame({
          id: 4,
          status: "paused",
          playtime_minutes: 90,
          game: mockGame({ steam_appid: 271590, name: "GTA V", hltb_main: null }),
        }),
        mockUserGame({
          id: 5,
          status: "abandoned",
          playtime_minutes: 20,
          game: mockGame({ steam_appid: 578080, name: "PUBG", hltb_main: null }),
        }),
      ]),
    })
  })

  // ── Stats ────────────────────────────────────────────────────────────────
  await page.route(`**/api/proxy/stats/${id}`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(MOCK_STATS),
    })
  )

  // ── Recommendations — explanation BEFORE generic recommendations glob ────

  // Explanation endpoint (specific — must come before the generic recs glob below)
  await page.route(`**/api/proxy/recommendations/${id}/*/explanation**`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        explanation: "You'd love this because of its action-packed gameplay.",
        steam_appid: 1145360,
      }),
    })
  )

  // Feedback endpoints (specific — must come before generic recommendations glob)
  // Use shared store for persistence across page reloads

  await page.route(`**/api/proxy/recommendations/${id}/feedback**`, (route) => {
    const method = route.request().method()
    const url = route.request().url()
    
    // DELETE /feedback/{game_id}
    if (method === "DELETE" && url.includes("/feedback/")) {
      const gameId = parseInt(url.split('/').pop() || '0')
      sharedFeedbackStore.delete(gameId)
      return route.fulfill({ status: 204 })
    }
    
    // GET /feedback
    if (method === "GET") {
      const feedbacks = Array.from(sharedFeedbackStore.values())
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(feedbacks),
      })
    }
    
    // POST /feedback
    if (method === "POST") {
      const body = route.request().postDataJSON()
      const feedback = {
        id: sharedFeedbackStore.size + 1,
        user_id: 1,
        game_id: body.game_id,
        recommendation_id: body.recommendation_id || null,
        feedback_type: body.feedback_type,
        model_version: body.model_version || null,
        rank_position: body.rank_position || null,
        created_at: new Date().toISOString(),
        removed_at: null,
      }
      sharedFeedbackStore.set(body.game_id, feedback)
      
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(feedback),
      })
    }
    
    return route.abort()
  })

  // Recommendations list + refresh — generic catch-all (after explanation and feedback)
  // This must come AFTER the more specific feedback and explanation routes
  // Use a more specific pattern to avoid matching feedback/explanation routes
  await page.route(new RegExp(`/api/proxy/recommendations/${id}(?:\\?|$)`), (route) => {
    const method = route.request().method()
    
    if (method === "GET") {
      // Filter out dismissed games
      const allRecs = [
        mockRecommendation(),
        mockRecommendation({ id: 2, game_id: 2, steam_appid: 1245620, name: "Elden Ring", score: 0.85 }),
        mockRecommendation({ id: 3, game_id: 3, steam_appid: 292030, name: "The Witcher 3", score: 0.80 }),
      ]
      
      const dismissedGameIds = Array.from(sharedFeedbackStore.values())
        .filter((f) => f.feedback_type === "dismiss")
        .map((f) => (f as { game_id: number }).game_id)
      
      const filteredRecs = allRecs.filter(rec => !dismissedGameIds.includes(rec.game_id))
      
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify(filteredRecs),
      })
    }
    // POST — refresh trigger
    if (method === "POST") {
      return route.fulfill({
        status: 202,
        contentType: "application/json",
        body: JSON.stringify({ status: "running" }),
      })
    }
    
    // Fallback
    return route.abort()
  })

  // ── LLM ──────────────────────────────────────────────────────────────────
  await page.route(`**/api/proxy/llm/${id}/**`, (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ response: "Try Hades — it's a perfect fit for your taste!" }),
    })
  )

  // ── Chat sessions ─────────────────────────────────────────────────────────
  await page.route(`**/api/proxy/chats/${id}**`, (route) => {
    const method = route.request().method()
    if (method === "GET") {
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify([]),
      })
    }
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        id: "sess-1",
        title: "New chat",
        messages: [],
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      }),
    })
  })

  // ── Dataset ───────────────────────────────────────────────────────────────
  await page.route("**/api/proxy/dataset/**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        total_reviews: 50,
        library_reviews: 50,
        expanded_reviews: 0,
        games_covered: 3,
        library_games: 3,
        library_covered: 3,
        training_pairs: 50,
        positive_reviews: 40,
        negative_reviews: 10,
        status: "idle",
        total: 0,
        done: 0,
        errors: 0,
      }),
    })
  )
}
