"use client"

import { useId } from "react"
import { Check } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import type { ReadyNotice as ReadyNoticeCopy } from "@/lib/syncSources"

interface ReadyNoticeProps {
  notice: ReadyNoticeCopy
  onDismiss: () => void
}

/**
 * One-time "library ready" notice. Not a live region: the sources card's
 * status region already announces the milestone, so this would say it twice.
 */
export function ReadyNotice({ notice, onDismiss }: ReadyNoticeProps) {
  const titleId = useId()
  return (
    <Card
      tone="success"
      role="region"
      aria-labelledby={titleId}
      className="flex flex-wrap items-start justify-between gap-3"
    >
      <div className="flex min-w-0 items-start gap-2 text-sm">
        <Check className="mt-0.5 h-4 w-4 shrink-0 text-green-400" aria-hidden="true" />
        <div className="max-w-prose space-y-1">
          <p id={titleId} className="font-semibold text-text-primary">{notice.title}</p>
          <p className="text-text-secondary">{notice.body}</p>
        </div>
      </div>
      <Button size="sm" variant="secondary" onClick={onDismiss}>
        Dismiss
      </Button>
    </Card>
  )
}
