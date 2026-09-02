"use client"

import { useEffect, useState } from "react"
import { AlertTriangle, RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { cn } from "@/lib/utils"
import {
  getProfile, updateProfile, getPlatforms,
  syncPsPlusCatalog, getPsPlusCatalogStatus,
  type UserProfile, type PsPlusCatalogStatus,
} from "@/lib/api"
import { Skeleton } from "@/components/ui/skeleton"

const GAMEPASS_TIERS = [
  { value: "console", label: "Console" },
  { value: "pc", label: "PC" },
  { value: "ultimate", label: "Ultimate (Console + PC + EA Play)" },
] as const

/**
 * Subscription catalogs (Xbox Game Pass, PlayStation Plus) factored into
 * recommendations alongside the owned library. A plain preference toggle,
 * not an account link — PATCH /api/profile the same way ProfileTab's other
 * sliders do, not PlatformsTab's OAuth flow.
 */
export function SubscriptionsTab() {
  const [profile, setProfile] = useState<UserProfile | null>(null)
  const [psnLinked, setPsnLinked] = useState<boolean | null>(null)
  const [saving, setSaving] = useState(false)
  const [catalogStatus, setCatalogStatus] = useState<PsPlusCatalogStatus | null>(null)
  const [syncingCatalog, setSyncingCatalog] = useState(false)

  useEffect(() => {
    getProfile().then(setProfile)
    getPlatforms().then((platforms) => {
      const linked = platforms.some((p) => p.platform === "playstation" && p.linked)
      setPsnLinked(linked)
      if (linked) getPsPlusCatalogStatus().then(setCatalogStatus)
    })
  }, [])

  async function handleSyncCatalog() {
    setSyncingCatalog(true)
    try {
      const result = await syncPsPlusCatalog()
      toast.success(`Synced — ${result.seen} games in your PS Plus catalog.`)
      setCatalogStatus(await getPsPlusCatalogStatus())
    } catch (error) {
      console.error("Failed to sync PS Plus catalog:", error)
      toast.error("Couldn't sync the PS Plus catalog. Your PlayStation session may have expired.")
    } finally {
      setSyncingCatalog(false)
    }
  }

  async function save(patch: Parameters<typeof updateProfile>[0]) {
    if (!profile) return
    setSaving(true)
    try {
      const updated = await updateProfile(patch)
      setProfile(updated)
    } catch (error) {
      console.error("Failed to save subscription preferences:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSaving(false)
    }
  }

  if (!profile) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-24 w-full" />
      </div>
    )
  }

  return (
    <section className="space-y-6">
      <p className="text-sm text-text-muted">
        Tell us which subscriptions you have and we&apos;ll factor games included with them
        into your recommendations — not just what you own outright.
      </p>

      {/* Xbox Game Pass */}
      <div className="rounded-xl border border-bg-border bg-bg-surface p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-medium text-text-primary">Xbox Game Pass</h3>
            <p className="text-xs text-text-muted mt-1">
              Console, PC or Ultimate — the catalog is the same for everyone, no account
              linking needed.
            </p>
          </div>
          <button
            onClick={() => save({ has_gamepass: !profile.has_gamepass })}
            disabled={saving}
            className={cn(
              "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 disabled:opacity-50",
              profile.has_gamepass ? "bg-purple-600" : "bg-bg-elevated"
            )}
            role="switch"
            aria-checked={profile.has_gamepass}
            aria-label="I have Xbox Game Pass"
          >
            <span
              className={cn(
                "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                profile.has_gamepass ? "translate-x-4" : "translate-x-0"
              )}
            />
          </button>
        </div>

        {profile.has_gamepass && (
          <div className="flex gap-2">
            {GAMEPASS_TIERS.map(({ value, label }) => (
              <button
                key={value}
                onClick={() => save({ gamepass_tier: value })}
                disabled={saving}
                className={cn(
                  "rounded-md border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50",
                  profile.gamepass_tier === value
                    ? "border-purple-500 bg-purple-600/20 text-purple-300"
                    : "border-bg-border text-text-muted hover:text-text-secondary"
                )}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* PlayStation Plus */}
      <div className="rounded-xl border border-bg-border bg-bg-surface p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-medium text-text-primary">PlayStation Plus</h3>
            <p className="text-xs text-text-muted mt-1">
              Reflects whatever tier your linked PlayStation account actually has — no
              separate tier to choose.
            </p>
          </div>
          <button
            onClick={() => save({ has_ps_plus: !profile.has_ps_plus })}
            disabled={saving}
            className={cn(
              "relative inline-flex h-5 w-9 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors duration-200 disabled:opacity-50",
              profile.has_ps_plus ? "bg-purple-600" : "bg-bg-elevated"
            )}
            role="switch"
            aria-checked={profile.has_ps_plus}
            aria-label="I have PlayStation Plus"
          >
            <span
              className={cn(
                "pointer-events-none inline-block h-4 w-4 rounded-full bg-white shadow transform transition-transform duration-200",
                profile.has_ps_plus ? "translate-x-4" : "translate-x-0"
              )}
            />
          </button>
        </div>

        {profile.has_ps_plus && psnLinked === false && (
          <div className="rounded-lg border border-warning-600/20 bg-warning-600/5 px-4 py-3">
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-4 w-4 text-warning-400 shrink-0 mt-0.5" />
              <div className="text-sm text-warning-200/90">
                <p className="font-medium mb-1">No PlayStation account linked</p>
                <p className="text-xs text-warning-200/70">
                  Your preference is saved, but your PS Plus catalog won&apos;t show up until
                  you link your PlayStation account on the Platforms tab and sync.
                </p>
              </div>
            </div>
          </div>
        )}

        {profile.has_ps_plus && psnLinked === true && (
          <div className="flex items-center justify-between rounded-lg border border-bg-border bg-bg-elevated px-4 py-3">
            <div className="text-xs text-text-muted">
              {catalogStatus && catalogStatus.game_count > 0 ? (
                <>
                  <span className="text-text-secondary font-medium">{catalogStatus.game_count} games</span>
                  {" "}in your catalog
                  {catalogStatus.last_synced_at && (
                    <> · last synced {new Date(catalogStatus.last_synced_at).toLocaleDateString()}</>
                  )}
                </>
              ) : (
                "Not synced yet — the catalog refreshes only when you ask, to avoid burning your PlayStation session's request budget."
              )}
            </div>
            <button
              onClick={handleSyncCatalog}
              disabled={syncingCatalog}
              className="inline-flex items-center gap-1.5 rounded-md border border-bg-border px-3 py-1.5 text-xs font-medium text-text-secondary hover:border-purple-600/50 hover:bg-bg-card transition-colors disabled:opacity-50"
            >
              <RefreshCw className={cn("h-3 w-3", syncingCatalog && "animate-spin")} />
              {syncingCatalog ? "Syncing…" : "Sync catalog"}
            </button>
          </div>
        )}
      </div>
    </section>
  )
}
