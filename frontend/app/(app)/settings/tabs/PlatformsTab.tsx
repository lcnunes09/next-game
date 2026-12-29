"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { useSearchParams } from "next/navigation"
import { AlertTriangle, CheckCircle2, Link2, Loader2, RefreshCw, Unlink } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import {
  getNintendoLinkUrl, getPlatforms, getXboxLinkUrl, getPlatformSyncStatus, linkNintendo, linkPlaystation,
  syncPlatform, unlinkPlatform,
  type PlatformAccount, type PlatformSyncStatus,
} from "@/lib/api"
import { nintendoLinkErrorMessage } from "@/lib/nintendoLink"
import { CallUsageLine } from "@/components/CallUsageLine"
import { emptySyncNote } from "@/lib/syncSources"
import { toast } from "sonner"

/** What the Xbox callback reports back through the URL when it redirects here.
 * PlayStation has no equivalent — it links inline, with no redirect round-trip. */
const LINK_RESULTS: Record<string, { ok: boolean; message: string }> = {
  linked: { ok: true, message: "Xbox account linked." },
  reconnected: { ok: true, message: "Xbox reconnected." },
  denied: { ok: false, message: "You declined the Xbox authorisation." },
  failed: { ok: false, message: "Xbox couldn't complete the link. Try again." },
  invalid: { ok: false, message: "That Xbox link request was incomplete. Start again." },
  unavailable: { ok: false, message: "Xbox isn't configured on this install." },
}

/** Platforms with a sync/unlink flow through /api/platforms/{platform}/... —
 * Steam is linked implicitly by signing in and has no equivalent here. */
const TOKEN_LINKED_PLATFORMS = new Set(["xbox", "playstation", "switch"])

const POLL_SYNCING_MS = 2000
const POLL_IDLE_MS = 15000
/** Mirrors the server's QUEUE_GRACE (3 min): a press no worker starts within it is reported as lost. */
const QUEUE_GRACE_MS = 180000
/** Margin for clock differences between this browser and the server. */
const CLOCK_SLACK_MS = 5000

/** What a platform looked like when Sync was pressed, to tell "finished" from "not started yet". */
interface PendingSync {
  pressedAt: number
  lastSyncAt: string | null
  error: string | null
  seenQueued: boolean
  seenRunning: boolean
}

/** The last pressed sync's outcome, kept on screen after the toast is gone. */
interface SyncOutcome {
  kind: "success" | "not-started"
  text: string
}

function withoutKey<T>(record: Record<string, T>, key: string): Record<string, T> {
  return Object.fromEntries(Object.entries(record).filter(([k]) => k !== key))
}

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
  const [syncStatuses, setSyncStatuses] = useState<Record<string, PlatformSyncStatus>>({})
  const [busyPlatform, setBusyPlatform] = useState<string | null>(null)
  const [psnNpsso, setPsnNpsso] = useState("")
  const [psnLinking, setPsnLinking] = useState(false)
  // Tracks "the user has pressed Link" rather than deriving from server
  // state — unlike PlayStation's reconnect form, there is no prior
  // "invalid" response to key the paste form's visibility off before the
  // very first attempt.
  const [nintendoLinkStarted, setNintendoLinkStarted] = useState(false)
  const [nintendoStarting, setNintendoStarting] = useState(false)
  const [nintendoRedirectUrl, setNintendoRedirectUrl] = useState("")
  const [nintendoLinking, setNintendoLinking] = useState(false)
  const syncingRef = useRef(false)
  const pendingRef = useRef<Record<string, PendingSync>>({})
  // Platforms whose pressed Sync has not been reported on yet; drives the spinner.
  const [pendingSync, setPendingSync] = useState<Record<string, true>>({})
  const [outcomes, setOutcomes] = useState<Record<string, SyncOutcome>>({})

  /** Report how a pressed sync ended, once, and stop showing it as running. */
  const settlePending = useCallback(
    (list: PlatformAccount[], statuses: Record<string, PlatformSyncStatus>) => {
      let changed = false
      for (const [platform, pending] of Object.entries(pendingRef.current)) {
        const status = statuses[platform]
        if (!status) continue
        if (status.status === "syncing") {
          if (status.queued) pending.seenQueued = true
          else pending.seenRunning = true
          continue
        }
        const label = list.find((p) => p.platform === platform)?.label ?? platform
        const age = Date.now() - pending.pressedAt
        // A press that was queued and then left the queue before it expired was
        // started and finished between two polls (the worker clears the queue mark).
        const moved =
          pending.seenRunning ||
          (status.last_sync_at ?? null) !== pending.lastSyncAt ||
          (status.error ?? null) !== pending.error ||
          (pending.seenQueued && age < QUEUE_GRACE_MS - CLOCK_SLACK_MS)
        if (!moved && age < QUEUE_GRACE_MS - CLOCK_SLACK_MS) continue

        delete pendingRef.current[platform]
        changed = true
        if (!moved) {
          const text = `The ${label} sync didn't start. Check that the background worker is running, then try again.`
          toast.error(text)
          setOutcomes((prev) => ({ ...prev, [platform]: { kind: "not-started", text } }))
        } else if (status.status === "error" || status.error) {
          toast.error(status.error ?? `${label} sync failed.`)
          setOutcomes((prev) => withoutKey(prev, platform))
        } else {
          const note = emptySyncNote(platform, status.game_count ?? -1, true)
          const text = note
            ? `${label} synced. No games yet. ${note}`
            : `${label} synced${status.game_count != null ? ` · ${status.game_count} games` : ""}.`
          toast.success(text)
          setOutcomes((prev) => ({ ...prev, [platform]: { kind: "success", text } }))
        }
      }
      if (changed) {
        setPendingSync(Object.fromEntries(Object.keys(pendingRef.current).map((k) => [k, true as const])))
      }
    },
    []
  )

  const load = useCallback(async () => {
    const list = await getPlatforms().catch(() => null)
    if (!list) return
    setPlatforms(list)

    const linkedTokenPlatforms = list.filter((p) => TOKEN_LINKED_PLATFORMS.has(p.platform) && p.linked)
    const entries = await Promise.all(
      linkedTokenPlatforms.map(async (p) => [p.platform, await getPlatformSyncStatus(p.platform).catch(() => null)] as const)
    )
    const statuses: Record<string, PlatformSyncStatus> = {}
    for (const [platform, status] of entries) {
      if (status) statuses[platform] = status
    }
    setSyncStatuses(statuses)
    settlePending(list, statuses)
    syncingRef.current =
      Object.values(statuses).some((s) => s.status === "syncing") || Object.keys(pendingRef.current).length > 0
  }, [settlePending])

  // Poll for as long as the tab is open — fast while any platform is syncing.
  const timerRef = useRef<ReturnType<typeof setTimeout>>(undefined)
  const cancelledRef = useRef(false)
  const schedulePoll = useCallback(() => {
    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(async () => {
      await load()
      if (!cancelledRef.current) schedulePoll()
    }, syncingRef.current ? POLL_SYNCING_MS : POLL_IDLE_MS)
  }, [load])

  useEffect(() => {
    cancelledRef.current = false
    load().then(() => {
      if (!cancelledRef.current) schedulePoll()
    })
    return () => {
      cancelledRef.current = true
      clearTimeout(timerRef.current)
    }
  }, [load, schedulePoll])

  // Report the outcome of a link attempt once, on arrival back from Microsoft
  useEffect(() => {
    const result = linkResult ? LINK_RESULTS[linkResult] : undefined
    if (!result) return
    if (result.ok) toast.success(result.message)
    else toast.error(result.message)
    window.history.replaceState({}, "", "/settings?tab=platforms")
  }, [linkResult])

  async function handleXboxLink() {
    setBusyPlatform("xbox")
    try {
      const { authorization_url } = await getXboxLinkUrl()
      // A new tab, so Settings stays open here. The Microsoft sign-in ends in
      // the new tab, which lands on Settings again.
      window.open(authorization_url, "_blank", "noopener,noreferrer")
      setBusyPlatform(null)
    } catch {
      toast.error("Couldn't start the Xbox link. Check the server logs.")
      setBusyPlatform(null)
    }
  }

  async function handlePlaystationLink(e: React.FormEvent) {
    e.preventDefault()
    if (!psnNpsso.trim()) return
    setPsnLinking(true)
    try {
      const result = await linkPlaystation(psnNpsso.trim())
      setPsnNpsso("")
      toast.success(result.display_name ? `PlayStation linked as ${result.display_name}.` : "PlayStation account linked.")
      await load()
    } catch {
      toast.error("That code didn't work — it may be malformed or expired. Get a fresh one and try again.")
    } finally {
      setPsnLinking(false)
    }
  }

  async function handleNintendoStartLink() {
    setNintendoStarting(true)
    try {
      const { authorization_url } = await getNintendoLinkUrl()
      // A new tab, not a navigation of this one — the user has to come back
      // to this same Settings tab afterward to paste the result in, unlike
      // Xbox's redirect where this tab is where the flow ends.
      window.open(authorization_url, "_blank", "noopener,noreferrer")
      setNintendoLinkStarted(true)
    } catch {
      toast.error("Couldn't start the Nintendo link. Check the server logs.")
    } finally {
      setNintendoStarting(false)
    }
  }

  async function handleNintendoPasteSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!nintendoRedirectUrl.trim()) return
    setNintendoLinking(true)
    try {
      const result = await linkNintendo(nintendoRedirectUrl.trim())
      setNintendoRedirectUrl("")
      setNintendoLinkStarted(false)
      toast.success(
        result.display_name ? `Nintendo Switch linked as ${result.display_name}.` : "Nintendo Switch account linked."
      )
      await load()
    } catch (err) {
      toast.error(nintendoLinkErrorMessage(err))
    } finally {
      setNintendoLinking(false)
    }
  }

  async function handleSync(platform: string) {
    setBusyPlatform(platform)
    try {
      await syncPlatform(platform)
      pendingRef.current[platform] = {
        pressedAt: Date.now(),
        lastSyncAt: syncStatuses[platform]?.last_sync_at ?? null,
        error: syncStatuses[platform]?.error ?? null,
        seenQueued: false,
        seenRunning: false,
      }
      setOutcomes((prev) => withoutKey(prev, platform))
      setPendingSync((prev) => ({ ...prev, [platform]: true }))
      syncingRef.current = true
      toast.success(`${platforms?.find((p) => p.platform === platform)?.label ?? platform} sync started.`)
      await load()
      // The idle poll may be 15s away; switch to the fast one now.
      schedulePoll()
    } catch (error) {
      toast.error(error instanceof Error && error.message ? error.message : "Couldn't start the sync.")
    } finally {
      setBusyPlatform(null)
    }
  }

  async function handleUnlink(platform: string) {
    setBusyPlatform(platform)
    try {
      await unlinkPlatform(platform)
      toast.success("Account unlinked. Imported games were kept.")
      await load()
    } catch {
      toast.error("Couldn't unlink the account.")
    } finally {
      setBusyPlatform(null)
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

      <Card padded={false} className="divide-y divide-bg-border">
        {platforms.map((platform) => {
          const isTokenLinked = TOKEN_LINKED_PLATFORMS.has(platform.platform)
          const sync = syncStatuses[platform.platform]
          const emptyNote = emptySyncNote(platform.platform, sync?.game_count ?? -1, sync?.status === "complete")
          const syncRunning = sync?.status === "syncing" || Boolean(pendingSync[platform.platform])
          const busy = busyPlatform === platform.platform
          // A linked account whose last sync failed most likely means the
          // pasted code went stale — offering the paste form again, right
          // next to the error, is the actual fix. Without this, the error
          // said "link the account again" with no way to do that short of
          // unlinking first.
          const psnNeedsReconnect =
            platform.platform === "playstation" && platform.linked && platform.sync_outcome === "sign_in_failed"
          const nintendoNeedsReconnect =
            platform.platform === "switch" && platform.linked && platform.sync_outcome === "sign_in_failed"
          // Xbox re-links through Microsoft's redirect (no form to show), so the
          // fix is a button. It reuses the same account, so imported games stay.
          const xboxNeedsReconnect =
            platform.platform === "xbox" && platform.available && platform.linked && platform.sync_outcome === "sign_in_failed"

          return (
            <div key={platform.platform} className="flex items-start justify-between gap-4 px-5 py-4">
              <div className="min-w-0 flex-1">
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
                      {sync?.game_count != null && !emptyNote && <> · {sync.game_count} games</>}
                      {emptyNote && <> · No games yet. {emptyNote}</>}
                    </>
                  ) : platform.unavailable_reason === "not_implemented" ? (
                    "Not supported yet."
                  ) : platform.unavailable_reason === "not_configured" ? (
                    platform.unavailable_detail ??
                    "Needs a valid XBOX_CLIENT_ID and XBOX_CLIENT_SECRET (in .env, or in 1Password if you use it). See docs/platforms.md."
                  ) : (
                    "Not linked."
                  )}
                </p>
                {platform.linked && !platform.available && platform.unavailable_detail && (
                  <p className="mt-1 text-xs text-destructive">
                    Reconnecting is unavailable: {platform.unavailable_detail}
                  </p>
                )}

                {/* Always mounted, so screen readers announce what appears in it. */}
                <div role="status" aria-live="polite">
                  {syncRunning && (
                    <p className="mt-2 inline-flex items-center gap-2 text-sm text-info-300">
                      <span className="relative flex h-2 w-2">
                        <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-info-400 opacity-75" />
                        <span className="relative inline-flex h-2 w-2 rounded-full bg-info-500" />
                      </span>
                      {sync?.queued ? "Waiting for the background worker…" : "Importing your library…"}
                    </p>
                  )}
                  {!syncRunning && outcomes[platform.platform] && (
                    <p
                      className={cn(
                        "mt-2 text-sm",
                        outcomes[platform.platform].kind === "success" ? "text-success-300" : "text-warning-300"
                      )}
                    >
                      {outcomes[platform.platform].text}
                    </p>
                  )}
                </div>

                {platform.sync_last_error && (
                  <p className="mt-2 flex items-start gap-2 text-xs text-warning-300">
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    {platform.sync_last_error}
                  </p>
                )}

                {/* PlayStation has no redirect flow — the code is pasted in directly.
                    Shown both before the first link and again whenever a stale code
                    needs replacing — the error above says to do this; this is how. */}
                {platform.platform === "playstation" && platform.available && (!platform.linked || psnNeedsReconnect) && (
                  <form onSubmit={handlePlaystationLink} className="mt-3 flex flex-col gap-1.5 max-w-md">
                    <div className="flex gap-2">
                      <Input
                        value={psnNpsso}
                        onChange={(e) => setPsnNpsso(e.target.value)}
                        placeholder="Paste your PlayStation code"
                        type="password"
                        disabled={psnLinking}
                        className="text-sm"
                      />
                      <Button type="submit" size="sm" disabled={psnLinking || !psnNpsso.trim()} className="shrink-0 gap-1.5">
                        {psnLinking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />}
                        {psnNeedsReconnect ? "Reconnect" : "Link"}
                      </Button>
                    </div>
                    <p className="text-xs text-text-muted">
                      Sign in at{" "}
                      <a href="https://www.playstation.com/" target="_blank" rel="noopener noreferrer" className="underline">
                        playstation.com
                      </a>
                      , then visit{" "}
                      <a
                        href="https://ca.account.sony.com/api/v1/ssocookie"
                        target="_blank"
                        rel="noopener noreferrer"
                        className="underline"
                      >
                        this page
                      </a>{" "}
                      and copy the value after <code>&quot;npsso&quot;:</code>. It expires in about 10 days,
                      so you&apos;ll paste a fresh one each time it does.
                    </p>
                  </form>
                )}

                {/* Nintendo is a genuine hybrid: a real authorization URL is
                    built server-side (the Link button, on the right), but
                    the redirect target is a custom app URL scheme no
                    browser can hand back to this app automatically — the
                    user pastes the resulting address in here instead,
                    exactly like PlayStation's code above. */}
                {platform.platform === "switch" && platform.available && !platform.linked && (
                  <p className="mt-1 text-xs text-text-muted">
                    Before you begin: your Switch console needs to already be paired to this
                    Nintendo Account through the official{" "}
                    <a
                      href="https://www.nintendo.com/us/mobile-apps/parental-controls/"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="underline"
                    >
                      Nintendo Switch Parental Controls
                    </a>{" "}
                    app — this app can&apos;t do that pairing for you. No achievements or
                    trophies either — the Switch doesn&apos;t have them.
                  </p>
                )}
                {platform.platform === "switch" && platform.available && (nintendoLinkStarted || nintendoNeedsReconnect) && (
                  <form onSubmit={handleNintendoPasteSubmit} className="mt-3 flex flex-col gap-1.5 max-w-md">
                    <div className="flex gap-2">
                      <Input
                        value={nintendoRedirectUrl}
                        onChange={(e) => setNintendoRedirectUrl(e.target.value)}
                        placeholder="Paste the address Nintendo sent you back to"
                        disabled={nintendoLinking}
                        className="text-sm"
                      />
                      <Button
                        type="submit"
                        size="sm"
                        disabled={nintendoLinking || !nintendoRedirectUrl.trim()}
                        className="shrink-0 gap-1.5"
                      >
                        {nintendoLinking ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />}
                        {nintendoNeedsReconnect ? "Reconnect" : "Link"}
                      </Button>
                    </div>
                    <p className="text-xs text-text-muted">
                      On the Nintendo page, right-click the red button (&quot;Use this
                      account&quot;), choose Copy link, and paste it above. It starts with
                      npf. It only works once, so paste it right away.
                    </p>
                  </form>
                )}
              </div>

              <div className="flex shrink-0 gap-2">
                {platform.platform === "xbox" && platform.available && !platform.linked && (
                  <Button size="sm" onClick={handleXboxLink} disabled={busy} className="gap-1.5">
                    <Link2 className="h-3.5 w-3.5" />
                    Link
                  </Button>
                )}
                {xboxNeedsReconnect && (
                  <Button size="sm" onClick={handleXboxLink} disabled={busy} className="gap-1.5">
                    <Link2 className="h-3.5 w-3.5" />
                    Reconnect Xbox
                  </Button>
                )}
                {platform.platform === "switch" && platform.available && !platform.linked && (
                  <Button
                    size="sm"
                    onClick={handleNintendoStartLink}
                    disabled={nintendoStarting}
                    className="gap-1.5"
                  >
                    {nintendoStarting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Link2 className="h-3.5 w-3.5" />}
                    Link Nintendo Account
                  </Button>
                )}
                {isTokenLinked && platform.linked && (
                  <>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        if (!busy && !syncRunning) handleSync(platform.platform)
                      }}
                      // aria-disabled, not disabled: the button keeps keyboard focus while a sync runs.
                      aria-disabled={busy || syncRunning}
                      className="gap-1.5 aria-disabled:pointer-events-none aria-disabled:opacity-50"
                    >
                      <RefreshCw className={cn("h-3.5 w-3.5", syncRunning && "animate-spin")} />
                      Sync
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => handleUnlink(platform.platform)}
                      disabled={busy}
                      className="gap-1.5 border-danger-600/30 text-danger-400 hover:bg-danger-600/10"
                    >
                      <Unlink className="h-3.5 w-3.5" />
                      Unlink
                    </Button>
                  </>
                )}
                {busy && isTokenLinked && (
                  <Loader2 className="mt-2 h-4 w-4 animate-spin text-text-muted" />
                )}
              </div>
            </div>
          )
        })}
      </Card>

      <p className="text-xs text-text-muted">
        Unlinking keeps the games already imported — only the connection and its
        authorisation are removed. Nintendo Switch syncs only when you press Sync;
        Xbox and PlayStation also sync once a day by themselves while the app is running.
      </p>

      <CallUsageLine />
    </section>
  )
}
