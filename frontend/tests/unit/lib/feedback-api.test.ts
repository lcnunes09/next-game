/**
 * Unit tests for feedback API functions (Phase 0A-v2).
 */
import { describe, it, expect, beforeAll, afterAll, afterEach } from "vitest"
import { HttpResponse } from "msw"
import { setupServer } from "msw/node"
import { giveFeedback, removeFeedback, getFeedbackHistory, getFeedbackStats } from "@/lib/api"
import {
  deleteRecommendationsFeedback,
  getRecommendationsFeedback,
  getRecommendationsFeedbackStats,
  postRecommendationsFeedback,
} from "../../mocks/msw-handlers"

const server = setupServer()

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe("giveFeedback", () => {
  it("should send like feedback", async () => {
    server.use(
      postRecommendationsFeedback(async ({ request }) => {
        const body = await request.json()
        expect(body).toEqual({
          game_id: 100,
          feedback_type: "like",
          recommendation_id: 5,
          rank_position: 0,
        })
        return HttpResponse.json({
          id: 1,
          user_id: 1,
          game_id: 100,
          feedback_type: "like",
          created_at: "2026-03-15T10:00:00Z",
        })
      })
    )

    const result = await giveFeedback(100, "like", 5, 0)
    expect(result.feedback_type).toBe("like")
    expect(result.game_id).toBe(100)
  })

  it("should send dislike feedback", async () => {
    server.use(
      postRecommendationsFeedback(async ({ request }) => {
        const body = await request.json()
        expect(body).toEqual({
          game_id: 200,
          feedback_type: "dislike",
          recommendation_id: undefined,
          rank_position: undefined,
        })
        return HttpResponse.json({
          id: 2,
          user_id: 1,
          game_id: 200,
          feedback_type: "dislike",
          created_at: "2026-03-15T10:00:00Z",
        })
      })
    )

    const result = await giveFeedback(200, "dislike")
    expect(result.feedback_type).toBe("dislike")
  })
})

describe("removeFeedback", () => {
  it("should remove feedback", async () => {
    server.use(
      deleteRecommendationsFeedback(100, () => {
        return new HttpResponse(null, { status: 204 })
      })
    )

    await expect(removeFeedback(100)).resolves.toBeUndefined()
  })
})

describe("getFeedbackHistory", () => {
  it("should fetch all feedback", async () => {
    server.use(
      getRecommendationsFeedback(() => {
        return HttpResponse.json([
          {
            id: 1,
            user_id: 1,
            game_id: 100,
            feedback_type: "like",
            created_at: "2026-03-15T10:00:00Z",
          },
          {
            id: 2,
            user_id: 1,
            game_id: 200,
            feedback_type: "dislike",
            created_at: "2026-03-15T11:00:00Z",
          },
        ])
      })
    )

    const result = await getFeedbackHistory()
    expect(result).toHaveLength(2)
    expect(result[0].feedback_type).toBe("like")
    expect(result[1].feedback_type).toBe("dislike")
  })

  it("should filter by type", async () => {
    server.use(
      getRecommendationsFeedback(({ request }) => {
        const url = new URL(request.url)
        const type = url.searchParams.get("type")
        expect(type).toBe("like")

        return HttpResponse.json([
          {
            id: 1,
            user_id: 1,
            game_id: 100,
            feedback_type: "like",
            created_at: "2026-03-15T10:00:00Z",
          },
        ])
      })
    )

    const result = await getFeedbackHistory("like")
    expect(result).toHaveLength(1)
    expect(result[0].feedback_type).toBe("like")
  })
})

describe("getFeedbackStats", () => {
  it("should fetch aggregated stats", async () => {
    server.use(
      getRecommendationsFeedbackStats(() => {
        return HttpResponse.json({
          liked_genres: [
            { genre: "RPG", count: 5 },
            { genre: "Adventure", count: 3 },
          ],
          disliked_genres: [{ genre: "Horror", count: 2 }],
          liked_themes: [{ theme: "Fantasy", count: 4 }],
          disliked_themes: [],
          liked_developers: [{ developer: "FromSoftware", count: 2 }],
          disliked_developers: [],
          total_likes: 8,
          total_dislikes: 2,
        })
      })
    )

    const result = await getFeedbackStats()
    expect(result.total_likes).toBe(8)
    expect(result.total_dislikes).toBe(2)
    expect(result.liked_genres).toHaveLength(2)
    expect(result.liked_genres[0].genre).toBe("RPG")
    expect(result.liked_themes[0].theme).toBe("Fantasy")
  })
})
