"use client"

import { Suspense, useEffect, useState } from "react"
import { useSearchParams } from "next/navigation"
import { AlertTriangle } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { cn } from "@/lib/utils"
import { getSession, type SessionData } from "@/lib/session"
import { PerformancePanel } from "@/components/PerformancePanel"
import { MasterDatabaseSection } from "@/components/MasterDatabaseSection"
import { ProfileTab } from "./tabs/ProfileTab"
import { HiddenGamesTab } from "./tabs/HiddenGamesTab"
import { CategoriesTab } from "./tabs/CategoriesTab"
import { AiDatasetTab } from "./tabs/AiDatasetTab"
import { PlatformsTab } from "./tabs/PlatformsTab"
import { SubscriptionsTab } from "./tabs/SubscriptionsTab"

const TABS = [
  { id: "profile" as const, label: "Profile" },
  { id: "platforms" as const, label: "Platforms" },
  { id: "subscriptions" as const, label: "Subscriptions" },
  { id: "hidden" as const, label: "Hidden Games" },
  { id: "categories" as const, label: "Categories" },
  { id: "performance" as const, label: "Performance" },
  { id: "master-db" as const, label: "Master Database" },
  { id: "ai-dataset" as const, label: "AI Dataset" },
]

type TabId = (typeof TABS)[number]["id"]

const TAB_IDS = TABS.map((t) => t.id) as readonly string[]

function isTabId(value: string | null): value is TabId {
  return !!value && TAB_IDS.includes(value)
}

/**
 * Settings shell: owns the session and the active tab only. Each tab keeps its
 * own state and loads its own data when mounted, so switching tabs cannot
 * re-render the others.
 */
function SettingsContent() {
  // ?tab=<id> lets other pages deep-link straight to the relevant tab
  const requestedTab = useSearchParams().get("tab")
  const [session, setSession] = useState<SessionData | null>(null)
  const [activeTab, setActiveTab] = useState<TabId>(isTabId(requestedTab) ? requestedTab : "profile")

  useEffect(() => {
    getSession().then(setSession)
  }, [])

  return (
    <div className="min-h-screen bg-bg-base">
      {session && <NavBar session={session} />}

      <main data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        <h1 className="text-2xl font-orbitron font-bold text-text-primary mb-6">Settings</h1>

        {/* Tabs */}
        {/* Eight tabs don't fit a phone — confirmed live this strip pushed the
            document to 849px wide at 390px. Scrollable until the shared
            SegmentedControl replaces it. */}
        <div className="flex gap-1 overflow-x-auto no-scrollbar border-b border-bg-border mb-8">
          {TABS.map(({ id, label }) => (
            <button
              key={id}
              onClick={() => setActiveTab(id)}
              className={cn(
                "shrink-0 whitespace-nowrap px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors",
                activeTab === id
                  ? "border-purple-500 text-text-primary"
                  : "border-transparent text-text-muted hover:text-text-secondary"
              )}
            >
              {label}
            </button>
          ))}
        </div>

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
      </main>
    </div>
  )
}

/**
 * useSearchParams() opts a component out of static prerendering, so it has to
 * sit behind a Suspense boundary or `next build` fails on this route.
 */
export default function SettingsPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-bg-base" />}>
      <SettingsContent />
    </Suspense>
  )
}
