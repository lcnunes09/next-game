"use client"

import { Target, Zap, Sparkles } from "lucide-react"
import { StatCard } from "@/components/StatCard"
import { SectionHeader } from "@/components/ui/section-header"
import type { RecommendationQualityStats } from "@/types"

/**
 * The app's own recommendation health (Phase 4 of the Recommender
 * Overhaul — "prove it with numbers"). Every field degrades to a dash +
 * the backend's own note when a section reports no_data, rather than a
 * misleading 0%.
 */
export function RecommendationHealth({ stats }: { stats: RecommendationQualityStats }) {
  const { ranker, comparisons, explanations } = stats

  const rankerColor: "green" | "muted" = ranker.status === "evaluated" ? "green" : "muted"
  const comparisonsColor: "green" | "warning" | "muted" =
    comparisons.status !== "evaluated" ? "muted" : (comparisons.weak_rate ?? 0) > 0.3 ? "warning" : "green"
  const explanationsColor: "green" | "muted" = explanations.status === "evaluated" ? "green" : "muted"

  return (
    <section>
      <SectionHeader icon={Sparkles} title="Recommendation Health" />
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        <StatCard
          icon={Target}
          label="Ranker Accuracy"
          value={ranker.ndcg_at_10 !== null ? `${Math.round(ranker.ndcg_at_10 * 100)}%` : "—"}
          sub={ranker.note}
          color={rankerColor}
          infoText="nDCG@10: how well the learned-ranker component orders your highly-rated games on held-out data, as of its most recent retrain. This grades one component of the ranking on its own — it doesn't reflect the taste-fit score shown on each recommendation card."
        />
        <StatCard
          icon={Zap}
          label="Weak Comparisons"
          value={comparisons.weak_rate !== null ? `${Math.round(comparisons.weak_rate * 100)}%` : "—"}
          sub={
            comparisons.status === "evaluated"
              ? `${comparisons.weak}/${comparisons.total} in current batch`
              : comparisons.note
          }
          color={comparisonsColor}
          infoText="How often a recommendation's 'most similar to' comparison is only a shallow, generic match (e.g. sharing a single common theme) rather than a genuinely similar game — measured on your current recommendation batch. Lower is better."
        />
        <StatCard
          icon={Sparkles}
          label="Explanation Grounding"
          value={explanations.mean_grounding_score !== null ? `${Math.round(explanations.mean_grounding_score * 100)}%` : "—"}
          sub={explanations.note}
          color={explanationsColor}
          infoText="What fraction of each 'why you'd like this' explanation's own sentences survive automatic fact-checking (no facts misattributed to the wrong game, no fabricated ratings or hours) — averaged across explanations you've generated in the current batch."
        />
      </div>
    </section>
  )
}
