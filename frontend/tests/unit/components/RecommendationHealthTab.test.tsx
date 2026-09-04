/**
 * Unit tests for RecommendationHealthTab — the Insights tab that owns the
 * fetch/loading/error/empty states around the presentational
 * RecommendationHealth component.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import RecommendationHealthTab from "@/components/RecommendationHealthTab"
import type { RecommendationQualityStats } from "@/types"

const mockGetRecommendationQualityStats = vi.fn()

vi.mock("@/lib/api", () => ({
  getRecommendationQualityStats: (...args: unknown[]) => mockGetRecommendationQualityStats(...args),
}))

function makeQualityStats(overrides: Partial<RecommendationQualityStats> = {}): RecommendationQualityStats {
  return {
    ranker: {
      status: "evaluated",
      last_evaluated_at: "2026-09-01T00:00:00Z",
      ndcg_at_10: 0.91,
      mrr: 1.0,
      baseline_ndcg_at_10: 0.89,
      previous_ndcg_at_10: 0.85,
      n_test: 33,
      note: "From the most recently accepted model.",
    },
    comparisons: {
      status: "evaluated",
      batch_generated_at: "2026-09-01T00:00:00Z",
      total: 20,
      strong: 19,
      weak: 1,
      ungrounded: 0,
      weak_rate: 0.05,
      note: "Current batch of 20 recommendation(s).",
    },
    explanations: {
      status: "evaluated",
      scored: 5,
      mean_grounding_score: 0.9,
      note: "Across 5 generated explanation(s) in the current batch.",
    },
    ...overrides,
  }
}

const ALL_NO_DATA: RecommendationQualityStats = {
  ranker: {
    status: "no_data", last_evaluated_at: null, ndcg_at_10: null, mrr: null,
    baseline_ndcg_at_10: null, previous_ndcg_at_10: null, n_test: null,
    note: "No ranker retrain has run yet for this account.",
  },
  comparisons: {
    status: "no_data", batch_generated_at: null, total: 0, strong: 0, weak: 0,
    ungrounded: 0, weak_rate: null, note: "No recommendations generated yet.",
  },
  explanations: {
    status: "no_data", scored: 0, mean_grounding_score: null,
    note: "No explanations generated yet.",
  },
}

describe("RecommendationHealthTab", () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it("shows loading skeletons initially", () => {
    mockGetRecommendationQualityStats.mockReturnValue(new Promise(() => {}))
    const { container } = render(<RecommendationHealthTab />)
    expect(container.querySelectorAll(".skeleton-shimmer").length).toBeGreaterThan(0)
  })

  it("renders the real stats once loaded", async () => {
    mockGetRecommendationQualityStats.mockResolvedValue(makeQualityStats())
    render(<RecommendationHealthTab />)

    await waitFor(() => {
      expect(screen.getByText("91%")).toBeInTheDocument()
    })
  })

  it("shows a distinct empty state, not a dash grid, when every section reports no_data", async () => {
    mockGetRecommendationQualityStats.mockResolvedValue(ALL_NO_DATA)
    render(<RecommendationHealthTab />)

    await waitFor(() => {
      expect(screen.getByText("Not enough data yet")).toBeInTheDocument()
    })
    expect(screen.queryByText("Ranker Accuracy")).not.toBeInTheDocument()
  })

  it("still renders the stats grid when only some sections have no_data", async () => {
    mockGetRecommendationQualityStats.mockResolvedValue(
      makeQualityStats({ ranker: ALL_NO_DATA.ranker })
    )
    render(<RecommendationHealthTab />)

    await waitFor(() => {
      expect(screen.getByText("No ranker retrain has run yet for this account.")).toBeInTheDocument()
    })
    // A section with real data still renders its percentage.
    expect(screen.getByText("90%")).toBeInTheDocument()
  })

  it("shows an error state with retry when the fetch fails, distinct from the no-data state", async () => {
    mockGetRecommendationQualityStats.mockRejectedValueOnce(new Error("network error"))
    render(<RecommendationHealthTab />)

    await waitFor(() => {
      expect(screen.getByText("Couldn't load recommendation health")).toBeInTheDocument()
    })
    expect(screen.queryByText("Not enough data yet")).not.toBeInTheDocument()

    mockGetRecommendationQualityStats.mockResolvedValueOnce(makeQualityStats())
    const user = userEvent.setup()
    await user.click(screen.getByRole("button", { name: /try again/i }))

    await waitFor(() => {
      expect(screen.getByText("91%")).toBeInTheDocument()
    })
  })
})
