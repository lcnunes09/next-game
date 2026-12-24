"use client"

import { useEffect, useId, useRef, useState } from "react"
import Link from "next/link"
import { AlertTriangle, Check, Clock, ExternalLink, Loader2, Minus } from "lucide-react"
import { Badge, badgeVariants, type BadgeProps } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import { SectionHeader } from "@/components/ui/section-header"
import type { SyncSource, SyncStatus } from "@/lib/api"
import { STEAM_PLATFORM } from "@/lib/platforms"
import { FOCUS_RING } from "@/lib/theme"
import { cn } from "@/lib/utils"
import {
  ACCOUNTS_HREF,
  chipFor,
  detailsLineFor,
  errorCopyFor,
  isOutdated,
  syncMilestone,
  type ChipIcon,
} from "@/lib/syncSources"

interface LibrarySourcesCardProps {
  status: SyncStatus | null
  /** The element id the header toggle points at. */
  id: string
  /** Hidden cards stay in the page so the toggle's `aria-controls` resolves. */
  visible: boolean
  /** The current time in ms, for "7h ago" and the outdated state. */
  now: number
  /** Runs a source's error action (retry). Reconnect is a link and never calls this. */
  onAction: (source: SyncSource) => Promise<void>
  /** The card itself, focusable from script (for example after the ready notice is dismissed). */
  ref?: React.Ref<HTMLDivElement>
}

const ICONS: Record<ChipIcon, React.ReactNode> = {
  check: <Check className="h-3.5 w-3.5" aria-hidden="true" />,
  spinner: <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />,
  alert: <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />,
  dash: <Minus className="h-3.5 w-3.5" aria-hidden="true" />,
  clock: <Clock className="h-3.5 w-3.5" aria-hidden="true" />,
}

const CHIP_VARIANT: Record<SyncSource["status"], NonNullable<BadgeProps["variant"]>> = {
  synced: "green",
  syncing: "default",
  needs_attention: "danger",
  not_connected: "outline",
}

function syncingLine(source: SyncSource): string {
  if (source.platform !== STEAM_PLATFORM) return `Syncing ${source.label}`
  return source.last_sync_at ? "Checking Steam for new games" : "Finding your games on Steam"
}

export function LibrarySourcesCard({ status, id, visible, now, onAction, ref }: LibrarySourcesCardProps) {
  const headingId = useId()
  const detailsLabelId = useId()
  const [pending, setPending] = useState<string | null>(null)
  const [announcement, setAnnouncement] = useState("")
  const previous = useRef<SyncStatus | null>(null)

  useEffect(() => {
    if (!status) return
    const message = syncMilestone(previous.current, status)
    if (message) setAnnouncement(message)
    previous.current = status
  }, [status])

  if (!status) return null

  const sources = status.sources ?? []
  const errors = sources.filter((s) => s.status === "needs_attention")
  const syncing = sources.find((s) => s.status === "syncing")
  const detailsLine = detailsLineFor(status.details)
  const loading = status.details?.state === "running"
  const tone = errors.length > 0
    ? "danger"
    : !syncing && !loading && !detailsLine && sources.some((s) => s.status === "synced") && !sources.some((s) => isOutdated(s, now))
      ? "success"
      : undefined

  async function run(source: SyncSource) {
    setPending(source.platform)
    try {
      await onAction(source)
    } finally {
      setPending(null)
    }
  }

  return (
    <>
      <Card
        ref={ref}
        id={id}
        hidden={!visible}
        role="region"
        aria-labelledby={headingId}
        tabIndex={-1}
        tone={tone}
        className="space-y-3 focus:outline-none"
      >
        <SectionHeader
          title="Library sources"
          titleId={headingId}
          className="mb-0"
          action={
            <Link
              href={ACCOUNTS_HREF}
              className={cn("inline-flex items-center rounded-md text-xs text-purple-300 underline underline-offset-2 hover:text-purple-200 max-md:min-h-11", FOCUS_RING)}
            >
              Manage accounts
            </Link>
          }
        />

        <ul aria-label="Sources" className="flex flex-wrap gap-2">
          {sources.map((source) => {
            const chip = chipFor(source, now)
            const noteId = chip.note ? `${id}-${source.platform}-note` : undefined
            const content = (
              <>
                {ICONS[chip.icon]}
                <span>
                  <b className="font-semibold">{chip.label}:</b> {chip.text}
                </span>
              </>
            )
            return (
              <li key={source.platform}>
                {chip.href ? (
                  <Link
                    href={chip.href}
                    className={cn(
                      badgeVariants({ variant: CHIP_VARIANT[source.status] }),
                      "gap-1.5 border-dashed hover:text-text-primary",
                      FOCUS_RING
                    )}
                  >
                    {content}
                  </Link>
                ) : (
                  <Badge variant={chip.outdated ? "warning" : CHIP_VARIANT[source.status]} className="gap-1.5" aria-describedby={noteId}>
                    {content}
                    {chip.outdated && (
                      <button
                        type="button"
                        disabled={pending === source.platform}
                        onClick={() => run(source)}
                        className={cn("rounded-sm font-semibold underline underline-offset-2 disabled:opacity-40", FOCUS_RING)}
                      >
                        Sync now{" "}
                        <span className="sr-only">{source.label}</span>
                      </button>
                    )}
                  </Badge>
                )}
              </li>
            )
          })}
        </ul>

        {sources.map((source) => {
          const note = chipFor(source, now).note
          return note ? (
            <p key={`${source.platform}-note`} id={`${id}-${source.platform}-note`} className="text-xs text-text-secondary">
              <b className="font-semibold">{source.label}:</b> {note}
            </p>
          ) : null
        })}

        <div className="space-y-3">
          {syncing ? (
            <div className="space-y-1.5">
              <p id={detailsLabelId} className="text-xs text-text-secondary">{syncingLine(syncing)}</p>
              <Progress indeterminate size="lg" aria-labelledby={detailsLabelId} />
            </div>
          ) : (
            detailsLine && (
              <div className="space-y-1.5">
                <div className="flex justify-between gap-3 text-xs text-text-secondary">
                  <span id={detailsLabelId}>{detailsLine.text}</span>
                  {!detailsLine.paused && <span>{detailsLine.percent}%</span>}
                </div>
                {!detailsLine.paused && (
                  <Progress
                    value={detailsLine.percent}
                    size="lg"
                    aria-labelledby={detailsLabelId}
                    aria-valuetext={`${status.details?.details_done} of ${status.details?.total_games}`}
                  />
                )}
                <p className="text-xs text-text-muted">{detailsLine.helper}</p>
              </div>
            )
          )}
        </div>

        {errors.map((source) => {
          const copy = errorCopyFor(source)
          if (!copy) return null
          return (
            <div
              key={source.platform}
              className="flex flex-wrap items-start justify-between gap-3 border-t border-bg-border pt-3"
            >
              <div className="max-w-prose space-y-1 text-sm">
                <p className="font-semibold text-danger-300">{copy.title}</p>
                <p className="text-text-secondary">{copy.body}</p>
                {copy.helpHref && (
                  <a
                    href={copy.helpHref}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={cn("inline-flex items-center gap-1 rounded-md text-xs text-purple-300 underline underline-offset-2", FOCUS_RING)}
                  >
                    Open Steam privacy settings
                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                    <span className="sr-only">(opens in a new tab)</span>
                  </a>
                )}
              </div>
              {copy.action === "reconnect" ? (
                <Button asChild size="sm">
                  <Link href={ACCOUNTS_HREF}>{copy.actionLabel}</Link>
                </Button>
              ) : (
                <Button size="sm" disabled={pending === source.platform} onClick={() => run(source)}>
                  {copy.actionLabel}
                </Button>
              )}
            </div>
          )
        })}

      </Card>
      <div role="status" aria-live="polite" className="sr-only">{announcement}</div>
    </>
  )
}
