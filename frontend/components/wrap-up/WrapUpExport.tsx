"use client"

import { useState } from "react"
import { Download } from "lucide-react"
import { getCurrentUser } from "@/lib/api"
import { buildExportPlan, saveExport, type ExportKind } from "@/lib/wrapUpExport"
import type { WrapUpRead } from "@/types"

const SIZES: { kind: ExportKind; label: string; hint: string }[] = [
  { kind: "story", label: "Save story image", hint: "1080 × 1920" },
  { kind: "poster", label: "Save poster image", hint: "1080 × 1350" },
]

/**
 * Saves the wrap-up as a PNG drawn on this device. The player name is left off
 * unless the switch is on, and the account is only read at that moment.
 */
export function WrapUpExport({ data }: { data: WrapUpRead }) {
  const [showName, setShowName] = useState(false)
  const [busy, setBusy] = useState<ExportKind | null>(null)
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null)

  async function save(kind: ExportKind) {
    setBusy(kind)
    setMessage(null)
    try {
      let name: string | null = null
      if (showName) name = (await getCurrentUser()).display_name
      await saveExport(buildExportPlan(data, kind, name))
      setMessage({ kind: "ok", text: "Saved on this device. Nothing was uploaded." })
    } catch {
      setMessage({ kind: "error", text: "The image could not be saved. Try again." })
    } finally {
      setBusy(null)
    }
  }

  return (
    <section
      aria-labelledby="wrap-up-export-heading"
      aria-busy={busy !== null}
      className="mt-4 flex flex-wrap items-center gap-3"
    >
      <h2 id="wrap-up-export-heading" className="sr-only">Save as an image</h2>
      {SIZES.map(({ kind, label, hint }) => (
        <button
          key={kind}
          type="button"
          disabled={!data.has_activity || busy !== null}
          onClick={() => save(kind)}
          title={hint}
          className="flex items-center gap-2 rounded-md border border-bg-border px-3 py-1.5 text-xs text-text-primary hover:bg-bg-elevated disabled:opacity-50 max-md:min-h-11"
        >
          <Download aria-hidden className="size-3.5" />
          {label}
        </button>
      ))}
      <label className="flex items-center gap-2 text-xs text-text-secondary max-md:min-h-11">
        <input type="checkbox" checked={showName} onChange={(e) => setShowName(e.target.checked)} />
        Show my name on saved images
      </label>
      <p className="basis-full text-2xs text-text-muted">
        Story images are 1080 × 1920 and poster images are 1080 × 1350.
        {!data.has_activity && " There is nothing to save for a quiet year."}
      </p>
      {/* Always in the page so a screen reader announces the text when it changes. */}
      <p role="status" className="text-xs text-text-muted">
        {busy ? "Saving…" : message?.kind === "ok" ? message.text : ""}
      </p>
      {message?.kind === "error" && <p role="alert" className="text-xs text-danger-400">{message.text}</p>}
    </section>
  )
}
