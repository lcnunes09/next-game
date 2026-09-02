"use client"

import { useState } from "react"
import { Lightbulb } from "lucide-react"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { PageHeader } from "@/components/layout/PageHeader"
import FeedbackHistoryTab from "@/components/FeedbackHistoryTab"
import LearnedPreferencesTab from "@/components/LearnedPreferencesTab"
import HowItWorksTab from "@/components/HowItWorksTab"

export default function InsightsPage() {
  const [activeTab, setActiveTab] = useState("feedback")

  return (
    <>
      <PageHeader
        title="Insights"
        icon={Lightbulb}
        subtitle="Understand how your recommendations work and what the system has learned about your taste"
      />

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
    </>
  )
}
