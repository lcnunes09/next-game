import { describe, it, expect, beforeAll, afterEach, afterAll } from "vitest"
import { http, HttpResponse } from "msw"
import { setupServer } from "msw/node"
import {
  getProfile,
  updateProfile,
  getQuestionnaire,
  submitQuestionnaire,
  submitFeedback,
  getUserReviews,
  createReview,
  updateReview,
  deleteReview,
} from "@/lib/api"

const STEAM_ID = "76561198000000001"

const server = setupServer()

beforeAll(() => server.listen())
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

describe("Profile API", () => {
  it("getProfile calls correct endpoint", async () => {
    const mockProfile = {
      id: 1,
      user_id: 1,
      questionnaire_responses: null,
      taste_description: null,
      questionnaire_completed_at: null,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.get(`/api/proxy/profile/${STEAM_ID}`, () => {
        return HttpResponse.json(mockProfile)
      })
    )

    const result = await getProfile(STEAM_ID)
    expect(result).toEqual(mockProfile)
  })

  it("updateProfile sends PATCH request", async () => {
    const updated = {
      id: 1,
      user_id: 1,
      questionnaire_responses: null,
      taste_description: "I love RPGs",
      questionnaire_completed_at: null,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.patch(`/api/proxy/profile/${STEAM_ID}`, () => {
        return HttpResponse.json(updated)
      })
    )

    const result = await updateProfile(STEAM_ID, { taste_description: "I love RPGs" })
    expect(result).toEqual(updated)
  })

  it("getQuestionnaire calls correct endpoint", async () => {
    const mockQuestionnaire = { questions: [] }

    server.use(
      http.get("/api/proxy/profile/questionnaire", () => {
        return HttpResponse.json(mockQuestionnaire)
      })
    )

    const result = await getQuestionnaire()
    expect(result).toEqual(mockQuestionnaire)
  })

  it("submitQuestionnaire sends POST request", async () => {
    const responses = { q1: "answer1", q2: ["answer2a", "answer2b"] }
    const mockProfile = {
      id: 1,
      user_id: 1,
      questionnaire_responses: JSON.stringify(responses),
      taste_description: null,
      questionnaire_completed_at: "2024-01-01T00:00:00Z",
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.post(`/api/proxy/profile/${STEAM_ID}/questionnaire`, () => {
        return HttpResponse.json(mockProfile)
      })
    )

    const result = await submitQuestionnaire(STEAM_ID, responses)
    expect(result).toEqual(mockProfile)
  })

  it("submitFeedback sends POST request", async () => {
    const mockFeedback = {
      id: 1,
      user_id: 1,
      game_id: 570,
      feedback_type: "thumbs_up",
      created_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.post(`/api/proxy/profile/${STEAM_ID}/feedback`, () => {
        return HttpResponse.json(mockFeedback)
      })
    )

    const result = await submitFeedback(STEAM_ID, 570, "thumbs_up")
    expect(result).toEqual(mockFeedback)
  })
})

describe("Reviews API", () => {
  it("getUserReviews calls correct endpoint", async () => {
    const mockReviews = [
      {
        id: 1,
        user_id: 1,
        game_id: 570,
        review_text: "Great game",
        rating: 9,
        would_recommend: true,
        created_at: "2024-01-01T00:00:00Z",
        updated_at: "2024-01-01T00:00:00Z",
      },
    ]

    server.use(
      http.get(`/api/proxy/reviews/${STEAM_ID}`, () => {
        return HttpResponse.json(mockReviews)
      })
    )

    const result = await getUserReviews(STEAM_ID)
    expect(result).toEqual(mockReviews)
  })

  it("createReview sends POST request", async () => {
    const mockReview = {
      id: 1,
      user_id: 1,
      game_id: 570,
      review_text: "Amazing!",
      rating: 10,
      would_recommend: true,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.post(`/api/proxy/reviews/${STEAM_ID}`, () => {
        return HttpResponse.json(mockReview)
      })
    )

    const result = await createReview(STEAM_ID, {
      game_id: 570,
      review_text: "Amazing!",
      rating: 10,
      would_recommend: true,
    })
    expect(result).toEqual(mockReview)
  })

  it("updateReview sends PATCH request", async () => {
    const mockReview = {
      id: 1,
      user_id: 1,
      game_id: 570,
      review_text: "Updated review",
      rating: 9,
      would_recommend: true,
      created_at: "2024-01-01T00:00:00Z",
      updated_at: "2024-01-01T00:00:00Z",
    }

    server.use(
      http.patch(`/api/proxy/reviews/${STEAM_ID}/game/570`, () => {
        return HttpResponse.json(mockReview)
      })
    )

    const result = await updateReview(STEAM_ID, 570, { review_text: "Updated review" })
    expect(result).toEqual(mockReview)
  })

  it("deleteReview sends DELETE request", async () => {
    server.use(
      http.delete(`/api/proxy/reviews/${STEAM_ID}/game/570`, () => {
        return HttpResponse.json({ status: "deleted", game_id: 570 })
      })
    )

    const result = await deleteReview(STEAM_ID, 570)
    expect(result).toEqual({ status: "deleted", game_id: 570 })
  })
})
