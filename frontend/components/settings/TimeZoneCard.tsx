"use client"

import { useId, useState } from "react"
import { Globe } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { SectionHeader } from "@/components/ui/section-header"

interface Props {
  /** The zone saved on the account (an IANA name such as "Europe/Lisbon"). */
  value: string
  /** Every zone the browser knows; the saved one is added if it is missing. */
  zones: string[]
  /** The zone this device is set to, for the one-click shortcut; null when unknown. */
  deviceZone: string | null
  onSave: (zone: string) => Promise<void>
}

/**
 * Time zone setting (specs/year-wrap-up-truthful-data.md). Platforms send times in
 * UTC; the year wrap-up cuts them into days at midnight in this zone, so a late
 * evening session counts on the day it happened. Presentational: the Profile tab
 * loads and saves the value.
 */
export function TimeZoneCard({ value, zones, deviceZone, onSave }: Props) {
  const selectId = useId()
  const [choice, setChoice] = useState(value)
  const [saved, setSaved] = useState(value)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState<"idle" | "saved" | "error">("idle")

  // A saved zone the browser's list lacks stays selectable instead of silently changing.
  const choices = zones.includes(choice) ? zones : [choice, ...zones]

  async function save() {
    setBusy(true)
    try {
      await onSave(choice)
      setSaved(choice)
      setStatus("saved")
    } catch {
      setStatus("error")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card className="p-6">
      <SectionHeader icon={Globe} title="Time zone" className="mb-2" />
      <p className="mb-4 text-sm text-text-muted">
        The year wrap-up counts a day of play from midnight to midnight in this zone, so an evening
        session lands on the day you played it. Platforms report times in UTC; until you set a zone, UTC is used.
      </p>
      <label htmlFor={selectId} className="mb-1 block text-xs text-text-secondary">Time zone</label>
      <select
        id={selectId}
        value={choice}
        onChange={(e) => { setChoice(e.target.value); setStatus("idle") }}
        className="w-full max-w-sm rounded-md border border-bg-border bg-bg-surface p-2 text-sm text-text-primary"
      >
        {choices.map((zone) => <option key={zone} value={zone}>{zone}</option>)}
      </select>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button size="sm" onClick={save} disabled={busy || choice === saved}>
          {busy ? "Saving…" : "Save"}
        </Button>
        {deviceZone && deviceZone !== choice && (
          <Button variant="outline" size="sm" onClick={() => { setChoice(deviceZone); setStatus("idle") }}>
            Use this device ({deviceZone})
          </Button>
        )}
        {status === "saved" && <span role="status" className="text-sm text-green-400">Saved</span>}
        {status === "error" && (
          <span role="alert" className="text-sm text-danger-400">Could not save. Please try again.</span>
        )}
      </div>
    </Card>
  )
}
