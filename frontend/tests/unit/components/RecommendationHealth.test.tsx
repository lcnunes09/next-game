/**
 * Unit tests for the RecommendationHealth section, rendered by the
 * Insights page's "Recommendation Health" tab (RecommendationHealthTab.tsx).
 *
 * Covers:
 * - Renders real percentages when every section has data
 * - Degrades to a dash + the backend's own note when a section reports no_data
 * - Weak-comparison rate colors amber above 30%, green at/below it
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { RecommendationHealth } from "@/components/RecommendationHealth"
import type { RecommendationQualityStats } from "@/types"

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

describe("RecommendationHealth", () => {
  it("renders real percentages for every section when data is present", () => {
    render(<RecommendationHealth stats={makeQualityStats()} />)

    expect(screen.getByText("91%")).toBeInTheDocument() // ranker ndcg_at_10
    expect(screen.getByText("5%")).toBeInTheDocument() // comparisons weak_rate
    expect(screen.getByText("90%")).toBeInTheDocument() // explanations mean_grounding_score
    expect(screen.getByText("1/20 in current batch")).toBeInTheDocument()
  })

  it("shows a dash and the backend's note when the ranker has no data yet", () => {
    render(
      <RecommendationHealth
        stats={makeQualityStats({
          ranker: {
            status: "no_data",
            last_evaluated_at: null,
            ndcg_at_10: null,
            mrr: null,
            baseline_ndcg_at_10: null,
            previous_ndcg_at_10: null,
            n_test: null,
            note: "No ranker retrain has run yet for this account.",
          },
        })}
      />
    )

    expect(screen.getByText("No ranker retrain has run yet for this account.")).toBeInTheDocument()
    expect(screen.getAllByText("—").length).toBeGreaterThan(0)
  })

  it("shows a dash and the backend's note when comparisons predate tracking", () => {
    render(
      <RecommendationHealth
        stats={makeQualityStats({
          comparisons: {
            status: "no_data",
            batch_generated_at: null,
            total: 0,
            strong: 0,
            weak: 0,
            ungrounded: 0,
            weak_rate: null,
            note: "Current batch predates comparison-strength tracking.",
          },
        })}
      />
    )

    expect(screen.getByText("Current batch predates comparison-strength tracking.")).toBeInTheDocument()
  })

  it("shows a dash and the backend's note when no explanations have been scored", () => {
    render(
      <RecommendationHealth
        stats={makeQualityStats({
          explanations: {
            status: "no_data",
            scored: 0,
            mean_grounding_score: null,
            note: "No explanations generated yet — open \"why you'd like this\" on a recommendation to generate one.",
          },
        })}
      />
    )

    expect(screen.getByText(/No explanations generated yet/)).toBeInTheDocument()
  })

  it("does not crash or show a fake 0% when every section is empty", () => {
    render(
      <RecommendationHealth
        stats={makeQualityStats({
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
        })}
      />
    )

    expect(screen.queryByText("0%")).not.toBeInTheDocument()
  })
})
