"use client"

import { useState } from "react"
import { PageHeader } from "@/components/layout/PageHeader"
import { navIcon } from "@/lib/nav"
import {
  SegmentedControl,
  segmentedPanelId,
  segmentedTabId,
  type SegmentedItem,
} from "@/components/ui/segmented-control"
import FeedbackHistoryTab from "@/components/FeedbackHistoryTab"
import LearnedPreferencesTab from "@/components/LearnedPreferencesTab"
import HowItWorksTab from "@/components/HowItWorksTab"
import RecommendationHealthTab from "@/components/RecommendationHealthTab"
import PatternsTab from "@/components/PatternsTab"

const TABS_ID = "insights"

const TABS: (SegmentedItem & { value: "feedback" | "learned" | "patterns" | "how" | "health" })[] = [
  { value: "feedback", label: "Feedback History" },
  { value: "learned", label: "What I've Learned" },
  { value: "patterns", label: "Patterns" },
  { value: "how", label: "How It Works" },
  { value: "health", label: "Recommendation Health" },
]

export default function InsightsPage() {
  const [activeTab, setActiveTab] = useState<(typeof TABS)[number]["value"]>("feedback")

  return (
    <>
      <PageHeader
        title="Insights"
        icon={navIcon("/insights")}
        subtitle="Understand how your recommendations work and what the system has learned about your taste"
      />

      <SegmentedControl
        id={TABS_ID}
        label="Insights sections"
        items={TABS}
        value={activeTab}
        onChange={(v) => setActiveTab(v as (typeof TABS)[number]["value"])}
        className="mb-8"
      />

      {TABS.map(({ value }) => (
        <div
          key={value}
          role="tabpanel"
          id={segmentedPanelId(TABS_ID, value)}
          aria-labelledby={segmentedTabId(TABS_ID, value)}
          hidden={activeTab !== value}
          className="space-y-6"
        >
          {activeTab === value && (
            value === "feedback" ? <FeedbackHistoryTab /> :
            value === "learned" ? <LearnedPreferencesTab /> :
            value === "patterns" ? <PatternsTab /> :
            value === "how" ? <HowItWorksTab /> :
            <RecommendationHealthTab />
          )}
        </div>
      ))}
    </>
  )
}
