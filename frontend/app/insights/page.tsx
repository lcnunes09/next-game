"use client"

import { useState, useEffect } from "react"
import { Lightbulb } from "lucide-react"
import { NavBar } from "@/components/NavBar"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { Skeleton } from "@/components/ui/skeleton"
import { getSession } from "@/lib/session"
import type { SessionData } from "@/lib/session"
import FeedbackHistoryTab from "@/components/FeedbackHistoryTab"
import LearnedPreferencesTab from "@/components/LearnedPreferencesTab"
import HowItWorksTab from "@/components/HowItWorksTab"

export default function InsightsPage() {
  const [session, setSession] = useState<SessionData | null>(null)
  const [activeTab, setActiveTab] = useState("feedback")

  useEffect(() => {
    getSession().then(setSession)
  }, [])

  if (!session) {
    return (
      <div data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        <div className="space-y-4">
          <Skeleton className="h-12 w-64" />
          <Skeleton className="h-6 w-96" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
      </div>
    )
  }

  return (
    <>
      <NavBar session={session} />
      <div data-testid="page-container" className="mx-auto w-full max-w-page px-4 md:px-6 py-6 space-y-6">
        {/* Page Header */}
        <div className="mb-8">
          <div className="flex items-center gap-3 mb-2">
            <Lightbulb className="h-8 w-8 text-purple-500" />
            {/* the previous heading utilities were never defined — this title
                rendered as unstyled Inter. Same recipe as every other page. */}
            <h1 className="font-orbitron text-2xl font-bold text-text-primary">
              <span className="gaming-gradient">Insights</span>
            </h1>
          </div>
          <p className="text-text-secondary">
            Understand how your recommendations work and what the system has learned about your taste
          </p>
        </div>

        {/* Tabs */}
        <Tabs value={activeTab} onValueChange={setActiveTab} className="w-full">
          <TabsList className="grid w-full grid-cols-3 mb-8">
            <TabsTrigger value="feedback">Feedback History</TabsTrigger>
            <TabsTrigger value="learned">What I&apos;ve Learned</TabsTrigger>
            <TabsTrigger value="how">How It Works</TabsTrigger>
          </TabsList>

          <TabsContent value="feedback" className="space-y-6">
            <FeedbackHistoryTab />
          </TabsContent>

          <TabsContent value="learned" className="space-y-6">
            <LearnedPreferencesTab />
          </TabsContent>

          <TabsContent value="how" className="space-y-6">
            <HowItWorksTab />
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}
