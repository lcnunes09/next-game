/**
 * Unit tests for lib/tracking.ts
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import {
  logRecommendationViewed,
  logRecommendationInteracted,
} from "@/lib/tracking"

const mockApiFetch = vi.fn()

vi.mock("@/lib/api", () => ({
  apiFetch: (...args: unknown[]) => mockApiFetch(...args),
}))

describe("tracking", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockApiFetch.mockResolvedValue({})
  })

  describe("logRecommendationViewed", () => {
    it("sends viewed event to API", async () => {
      await logRecommendationViewed("76561198000000001", 123)
      
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/recommendations/76561198000000001/tracking/viewed",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ delivered_id: 123 }),
        }
      )
    })

    it("handles API error gracefully", async () => {
      mockApiFetch.mockRejectedValue(new Error("API Error"))
      const consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => {})
      
      await logRecommendationViewed("76561198000000001", 123)
      
      expect(consoleWarnSpy).toHaveBeenCalledWith(
        "Failed to log RecommendationViewed:",
        expect.any(Error)
      )
      
      consoleWarnSpy.mockRestore()
    })
  })

  describe("logRecommendationInteracted", () => {
    it("sends click interaction to API", async () => {
      await logRecommendationInteracted("76561198000000001", 123, "click")
      
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/recommendations/76561198000000001/tracking/interacted",
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            delivered_id: 123,
            interaction_type: "click",
          }),
        }
      )
    })

    it("sends dismiss interaction to API", async () => {
      await logRecommendationInteracted("76561198000000001", 123, "dismiss")
      
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/recommendations/76561198000000001/tracking/interacted",
        expect.objectContaining({
          body: JSON.stringify({
            delivered_id: 123,
            interaction_type: "dismiss",
          }),
        })
      )
    })

    it("sends save interaction to API", async () => {
      await logRecommendationInteracted("76561198000000001", 123, "save")
      
      expect(mockApiFetch).toHaveBeenCalledWith(
        "/recommendations/76561198000000001/tracking/interacted",
        expect.objectContaining({
          body: JSON.stringify({
            delivered_id: 123,
            interaction_type: "save",
          }),
        })
      )
    })

    it("handles API error gracefully", async () => {
      mockApiFetch.mockRejectedValue(new Error("API Error"))
      const consoleWarnSpy = vi.spyOn(console, "warn").mockImplementation(() => {})
      
      await logRecommendationInteracted("76561198000000001", 123, "click")
      
      expect(consoleWarnSpy).toHaveBeenCalledWith(
        "Failed to log RecommendationInteracted:",
        expect.any(Error)
      )
      
      consoleWarnSpy.mockRestore()
    })
  })
})
