"use client"

import { Suspense, useState } from "react"
import { useSearchParams } from "next/navigation"
import { AlertTriangle, Settings } from "lucide-react"
import { useSession } from "@/components/SessionProvider"
import { PageHeader } from "@/components/layout/PageHeader"
import {
  SegmentedControl,
  segmentedPanelId,
  segmentedTabId,
  type SegmentedItem,
} from "@/components/ui/segmented-control"
import { PerformancePanel } from "@/components/PerformancePanel"
import { MasterDatabaseSection } from "@/components/MasterDatabaseSection"
import { ProfileTab } from "./tabs/ProfileTab"
import { HiddenGamesTab } from "./tabs/HiddenGamesTab"
import { CategoriesTab } from "./tabs/CategoriesTab"
import { AiDatasetTab } from "./tabs/AiDatasetTab"
import { PlatformsTab } from "./tabs/PlatformsTab"
import { SubscriptionsTab } from "./tabs/SubscriptionsTab"

const TABS_ID = "settings"

const TABS: (SegmentedItem & { value: TabId })[] = [
  { value: "profile", label: "Profile" },
  { value: "platforms", label: "Platforms" },
  { value: "subscriptions", label: "Subscriptions" },
  { value: "hidden", label: "Hidden Games" },
  { value: "categories", label: "Categories" },
  { value: "performance", label: "Performance" },
  { value: "master-db", label: "Master Database" },
  { value: "ai-dataset", label: "AI Dataset" },
]

type TabId =
  | "profile" | "platforms" | "subscriptions" | "hidden"
  | "categories" | "performance" | "master-db" | "ai-dataset"

const TAB_IDS = TABS.map((t) => t.value) as readonly string[]

function isTabId(value: string | null): value is TabId {
  return !!value && TAB_IDS.includes(value)
}

/**
 * Settings shell: owns the active tab only — the session comes from the app
 * shell now. Each tab keeps its own state and loads its own data when
 * mounted, so switching tabs cannot re-render the others.
 */
function SettingsContent() {
  const session = useSession()
  // ?tab=<id> lets other pages deep-link straight to the relevant tab
  const requestedTab = useSearchParams().get("tab")
  const [activeTab, setActiveTab] = useState<TabId>(isTabId(requestedTab) ? requestedTab : "profile")

  return (
    <>
      <PageHeader
        title="Settings"
        icon={Settings}
        subtitle="Accounts, platforms, taste profile and data"
      />

      <SegmentedControl
        id={TABS_ID}
        label="Settings sections"
        items={TABS}
        value={activeTab}
        onChange={(v) => setActiveTab(v as TabId)}
        className="mb-8"
      />

      <div
        role="tabpanel"
        id={segmentedPanelId(TABS_ID, activeTab)}
        aria-labelledby={segmentedTabId(TABS_ID, activeTab)}
      >
        {activeTab === "profile" && <ProfileTab session={session} />}
        {activeTab === "platforms" && <PlatformsTab />}
        {activeTab === "subscriptions" && <SubscriptionsTab />}
        {activeTab === "hidden" && <HiddenGamesTab session={session} />}
        {activeTab === "categories" && <CategoriesTab />}
        {activeTab === "performance" && (
          <div className="space-y-4">
            <div className="rounded-lg border border-warning-600/20 bg-warning-600/5 px-4 py-3">
              <div className="flex items-start gap-3">
                <AlertTriangle className="h-4 w-4 text-warning-400 shrink-0 mt-0.5" />
                <div className="text-sm text-warning-200/90">
                  <p className="font-medium mb-1">Performance metrics are page-specific</p>
                  <p className="text-xs text-warning-200/70">
                    Metrics reflect the most recent page navigation. First-time API calls (uncached)
                    typically take 1-2s for stats/library endpoints due to database aggregations.
                    Subsequent calls use Redis caching and respond in &lt;100ms.
                  </p>
                </div>
              </div>
            </div>
            <PerformancePanel />
          </div>
        )}
        {activeTab === "master-db" && <MasterDatabaseSection />}
        {activeTab === "ai-dataset" && <AiDatasetTab session={session} />}
      </div>
    </>
  )
}

/**
 * useSearchParams() opts a component out of static prerendering, so it has to
 * sit behind a Suspense boundary or `next build` fails on this route.
 */
export default function SettingsPage() {
  return (
    <Suspense fallback={null}>
      <SettingsContent />
    </Suspense>
  )
}
