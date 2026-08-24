"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { useSearchParams } from "next/navigation"
import { AlertTriangle, CheckCircle2, Link2, Loader2, RefreshCw, Unlink } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import {
  getPlatforms, getXboxLinkUrl, getXboxSyncStatus, syncXbox, unlinkXbox,
  type PlatformAccount, type XboxSyncStatus,
} from "@/lib/api"
import { toast } from "sonner"

/** What the Xbox callback reports back through the URL when it redirects here. */
const LINK_RESULTS: Record<string, { ok: boolean; message: string }> = {
  linked: { ok: true, message: "Xbox account linked." },
  denied: { ok: false, message: "You declined the Xbox authorisation." },
  failed: { ok: false, message: "Xbox couldn't complete the link. Try again." },
  invalid: { ok: false, message: "That Xbox link request was incomplete. Start again." },
  unavailable: { ok: false, message: "Xbox isn't configured on this install." },
}

const POLL_SYNCING_MS = 2000
const POLL_IDLE_MS = 15000

function relativeTime(iso: string | null | undefined): string {
  if (!iso) return "never"
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  if (minutes < 1) return "just now"
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.round(hours / 24)}d ago`
}

export function PlatformsTab() {
  const linkResult = useSearchParams().get("xbox")
  const [platforms, setPlatforms] = useState<PlatformAccount[] | null>(null)
  const [xboxSync, setXboxSync] = useState<XboxSyncStatus | null>(null)
  const [busy, setBusy] = useState(false)
  const syncingRef = useRef(false)

  const load = useCallback(async () => {
    const list = await getPlatforms().catch(() => null)
    if (list) setPlatforms(list)

    const xbox = list?.find((p) => p.platform === "xbox")
    if (xbox?.linked) {
      const status = await getXboxSyncStatus().catch(() => null)
      if (status) {
        setXboxSync(status)
        syncingRef.current = status.status === "syncing"
      }
    } else {
      setXboxSync(null)
      syncingRef.current = false
    }
  }, [])

  // Poll for as long as the tab is open — fast while a sync runs. Gating this
  // on the last known status is what lets a panel freeze on a stale snapshot.
  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout>
    const tick = async () => {
      await load()
      if (cancelled) return
      timer = setTimeout(tick, syncingRef.current ? POLL_SYNCING_MS : POLL_IDLE_MS)
    }
    tick()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [load])

  // Report the outcome of a link attempt once, on arrival back from Microsoft
  useEffect(() => {
    const result = linkResult ? LINK_RESULTS[linkResult] : undefined
    if (!result) return
    if (result.ok) toast.success(result.message)
    else toast.error(result.message)
    window.history.replaceState({}, "", "/settings?tab=platforms")
  }, [linkResult])

  async function handleLink() {
    setBusy(true)
    try {
      const { authorization_url } = await getXboxLinkUrl()
      window.location.href = authorization_url
    } catch {
      toast.error("Couldn't start the Xbox link. Check the server logs.")
      setBusy(false)
    }
  }

  async function handleSync() {
    setBusy(true)
    try {
      await syncXbox()
      syncingRef.current = true
      setXboxSync((prev) => ({ ...(prev ?? { status: "syncing" }), status: "syncing" }))
      toast.success("Xbox sync started.")
      await load()
    } catch {
      toast.error("Couldn't start the Xbox sync.")
    } finally {
      setBusy(false)
    }
  }

  async function handleUnlink() {
    setBusy(true)
    try {
      await unlinkXbox()
      toast.success("Xbox account unlinked. Imported games were kept.")
      await load()
    } catch {
      toast.error("Couldn't unlink the Xbox account.")
    } finally {
      setBusy(false)
    }
  }

  if (!platforms) {
    return <Skeleton className="h-40 w-full" />
  }

  return (
    <section className="space-y-4">
      <p className="text-sm text-text-muted">
        Link a gaming account to bring its library in. Steam is linked by signing in;
        others need authorising once.
      </p>

      <div className="rounded-xl border border-bg-border bg-bg-surface divide-y divide-bg-border">
        {platforms.map((platform) => (
          <div key={platform.platform} className="flex items-start justify-between gap-4 px-5 py-4">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="font-medium text-text-primary">{platform.label}</span>
                {platform.linked && (
                  <span className="inline-flex items-center gap-1 text-xs text-green-400">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Linked
                  </span>
                )}
              </div>

              <p className="mt-1 text-sm text-text-muted">
                {platform.linked ? (
                  <>
                    {platform.display_name ?? "Connected"} · synced {relativeTime(platform.last_sync_at)}
                    {platform.platform === "xbox" && xboxSync?.game_count != null && (
                      <> · {xboxSync.game_count} games</>
                    )}
                  </>
                ) : platform.unavailable_reason === "not_implemented" ? (
                  "Not supported yet."
                ) : platform.unavailable_reason === "not_configured" ? (
                  "Needs XBOX_CLIENT_ID and XBOX_CLIENT_SECRET in your .env."
                ) : (
                  "Not linked."
                )}
              </p>

              {platform.platform === "xbox" && xboxSync?.status === "syncing" && (
                <p className="mt-2 inline-flex items-center gap-2 text-sm text-blue-300">
                  <span className="relative flex h-2 w-2">
                    <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-blue-400 opacity-75" />
                    <span className="relative inline-flex h-2 w-2 rounded-full bg-blue-500" />
                  </span>
                  Importing your library…
                </p>
              )}

              {platform.sync_last_error && (
                <p className="mt-2 flex items-start gap-2 text-xs text-amber-300">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  {platform.sync_last_error}
                </p>
              )}
            </div>

            <div className="flex shrink-0 gap-2">
              {platform.platform === "xbox" && platform.available && !platform.linked && (
                <Button size="sm" onClick={handleLink} disabled={busy} className="gap-1.5">
                  <Link2 className="h-3.5 w-3.5" />
                  Link
                </Button>
              )}
              {platform.platform === "xbox" && platform.linked && (
                <>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={handleSync}
                    disabled={busy || xboxSync?.status === "syncing"}
                    className="gap-1.5"
                  >
                    <RefreshCw className={cn("h-3.5 w-3.5", xboxSync?.status === "syncing" && "animate-spin")} />
                    Sync
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={handleUnlink}
                    disabled={busy}
                    className="gap-1.5 border-red-600/30 text-red-400 hover:bg-red-600/10"
                  >
                    <Unlink className="h-3.5 w-3.5" />
                    Unlink
                  </Button>
                </>
              )}
              {busy && platform.platform === "xbox" && (
                <Loader2 className="mt-2 h-4 w-4 animate-spin text-text-muted" />
              )}
            </div>
          </div>
        ))}
      </div>

      <p className="text-xs text-text-muted">
        Unlinking keeps the games already imported — only the connection and its
        authorisation are removed.
      </p>
    </section>
  )
}
