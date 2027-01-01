"use client"

import { CoverImage } from "@/components/cards/CoverImage"
import { useState, useEffect, useRef } from "react"
import { AlertTriangle, Clock, Star, Gamepad2, Building2, Calendar, EyeOff, Eye, RotateCcw, ExternalLink, Map, Monitor, Users, X, Play, Wrench, Check, Loader2, Joystick, Target } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ConfirmDialog } from "@/components/ConfirmDialog"
import { Skeleton } from "@/components/ui/skeleton"
import { DetailsPlaceholder } from "@/components/DetailsPlaceholder"
import { liveDetailsState } from "@/lib/detailsState"
import { ReviewForm } from "@/components/ReviewForm"
import { Badge } from "@/components/ui/badge"
import { GameAchievementDrawer } from "@/components/achievements/GameAchievementDrawer"
import { InfoTooltip } from "@/components/InfoTooltip"
import { MergeGameDialog } from "@/components/MergeGameDialog"
import { cn, formatPlaytime, formatHltb, formatRating, formatLocalDate, genreColors, displayIgdbRating, heroImageSrcs } from "@/lib/utils"
import { STATUS_CONFIG } from "@/lib/statuses"
import { ADDABLE_PLATFORM_CONFIG, PS_CONSOLE_CONFIG, platformConfig } from "@/lib/platforms"
import { isPlatformExclusive } from "@/lib/igdbPlatforms"
import type { UserGame, UserGameSource, GamePlatformRef, LibraryMergeResponse, GameStatus, TrophyHuntGoal, MergeHistoryEntry, GameAchievementsDetailResponse } from "@/types"
import { ApiError, updateUserGame, updateSourceFormat, addSource, removeSource, setSourceCurrent, correctSourcePlatform, recheckHltb, recheckIgdb, manualHltbMatch, manualIgdbMatch, retryEnrichment, getGamePlatformRefs, unlinkPlatformRef, getRecentMerges, undoLibraryMerge, extractUndoErrorMessage, getGameAchievements, getReviewForGame } from "@/lib/api"
import { toast } from "sonner"

// Mirrors IGDB_METADATA_STALENESS_DAYS in tasks/sync_tasks.py.
const IGDB_METADATA_STALENESS_DAYS = 90

// How long the grey placeholders may stay before the view says what is going
// on instead. The server's own lookup is capped at 8 seconds, so by now either
// it answered or something is wrong; waiting longer only hides that.
const DETAILS_PLACEHOLDER_TIMEOUT_MS = 20_000

// Cap release platforms shown before expanding to keep the metadata grid compact.
const AVAILABLE_ON_CAP = 6

// Collapse synopses longer than this behind a Show more toggle.
const SYNOPSIS_TRUNCATE_LENGTH = 280

interface GameDetailModalProps {
  userGame?: UserGame | null  // Optional - for library games
  game?: import("@/types").Game | null  // Optional - for recommendation games
  open: boolean
  onOpenChange: (open: boolean) => void
  onUpdate?: (updated: UserGame) => void
  libraryGames?: UserGame[]
  onMerge?: (survivor: LibraryMergeResponse, loserName?: string) => void
  onLibraryChanged?: () => void
}

export function GameDetailModal({ userGame, game: gameOnly, open, onOpenChange, onUpdate, libraryGames, onMerge, onLibraryChanged }: GameDetailModalProps) {
  const [game, setGame] = useState(userGame?.game || gameOnly)
  // isLibraryGame: a userGame object exists at all — true for a real
  // library entry AND for a catalog row the user doesn't own yet (the
  // catalog page always passes one, with in_library: false), since both
  // need the Ownership section to add a copy.
  // inLibrary: the game is genuinely owned — false only for an explicit
  // in_library: false (a catalog row not yet owned, or a game just
  // created via "add a game" before its first source is recorded).
  // undefined means the normal /api/library route, which never returns
  // an unowned row at all, so it's always genuinely owned there.
  const isLibraryGame = !!userGame
  const inLibrary = isLibraryGame && userGame.in_library !== false
  // IGDB's own release-platform list, verbatim — distinct from the
  // Ownership section below, which is only where THIS USER owns a copy.
  const availableOn = game?.igdb_platforms ?? []
  const isPlatformExclusiveGame = isPlatformExclusive(game?.igdb_platforms)

  const [saving, setSaving] = useState(false)
  const [recheckingHltb, setRecheckingHltb] = useState(false)
  const [showHltbLinkInput, setShowHltbLinkInput] = useState(false)
  const [hltbLinkInput, setHltbLinkInput] = useState("")
  const [submittingHltbLink, setSubmittingHltbLink] = useState(false)
  const [showIgdbLinkInput, setShowIgdbLinkInput] = useState(false)
  const [igdbLinkInput, setIgdbLinkInput] = useState("")
  const [submittingIgdbLink, setSubmittingIgdbLink] = useState(false)
  const [recheckingIgdb, setRecheckingIgdb] = useState(false)
  // True once the placeholders have waited too long (or the lookup request
  // failed): the view then stops shimmering and explains instead. `retryNonce`
  // makes the lookup run again from Try again even when no game field changed.
  const [detailsStalled, setDetailsStalled] = useState(false)
  const [retryingDetails, setRetryingDetails] = useState(false)
  const [retryNonce, setRetryNonce] = useState(0)
  const [localStatus, setLocalStatus] = useState<GameStatus>(userGame?.status ?? "backlog")
  const [statusLocked, setStatusLocked] = useState(userGame?.status_locked ?? false)
  const [localRating, setLocalRating] = useState(userGame?.personal_rating ?? 0)
  const [localFavorite, setLocalFavorite] = useState(userGame?.is_favorite ?? false)
  const [localTrophyHunting, setLocalTrophyHunting] = useState(userGame?.trophy_hunting ?? false)
  const [localTrophyHuntGoal, setLocalTrophyHuntGoal] = useState<TrophyHuntGoal>(userGame?.trophy_hunt_goal ?? "full")
  const [localSources, setLocalSources] = useState<UserGameSource[]>(userGame?.sources ?? [])
  const [togglingSourceId, setTogglingSourceId] = useState<number | null>(null)
  const [removingSourceId, setRemovingSourceId] = useState<number | null>(null)
  const [pendingRemoval, setPendingRemoval] = useState<UserGameSource | null>(null)
  const [settingCurrentId, setSettingCurrentId] = useState<number | null>(null)
  const [fixingPlatformFor, setFixingPlatformFor] = useState<number | null>(null)
  const [correctingPlatformId, setCorrectingPlatformId] = useState<number | null>(null)
  const [showAddSource, setShowAddSource] = useState(false)
  const [addSourcePlatform, setAddSourcePlatform] = useState<string>(ADDABLE_PLATFORM_CONFIG[0].value)
  const [addSourceFormat, setAddSourceFormat] = useState<"digital" | "physical">("physical")
  const [submittingAddSource, setSubmittingAddSource] = useState(false)
  const [showMergeDialog, setShowMergeDialog] = useState(false)
  const [platformRefs, setPlatformRefs] = useState<GamePlatformRef[]>([])
  const [recentMerges, setRecentMerges] = useState<MergeHistoryEntry[]>([])
  const [undoingMergeId, setUndoingMergeId] = useState<number | null>(null)
  const [pendingUnlinkRef, setPendingUnlinkRef] = useState<GamePlatformRef | null>(null)
  const [unlinkingRefId, setUnlinkingRefId] = useState<number | null>(null)
  const [hoverRating, setHoverRating] = useState(0)
  const [, setShowRarityInfo] = useState(false)
  const [showAllPlatforms, setShowAllPlatforms] = useState(false)
  const [showFullDescription, setShowFullDescription] = useState(false)
  const [fieldsSaveState, setFieldsSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle")
  const [achievementDetail, setAchievementDetail] = useState<GameAchievementsDetailResponse | null>(null)
  const [loadingAchievements, setLoadingAchievements] = useState(false)
  const [activeTab, setActiveTab] = useState<"progress" | "about" | "review">("progress")
  const [hasReview, setHasReview] = useState(false)

  // Status/rating/favorite auto-save (see the debounced effect below) needs
  // to know what's already persisted, so it can skip a no-op save and so
  // the re-sync effect (switching games, or reopening) doesn't itself look
  // like an unsaved local change. Mirrored into a second ref for the
  // unmount-flush effect, which must read the latest values without being
  // re-armed on every keystroke/click the way including them in its own
  // deps would cause.
  type TrackedFields = {
    status: GameStatus
    statusLocked: boolean
    rating: number
    favorite: boolean
    trophyHunting: boolean
    trophyHuntGoal: TrophyHuntGoal | null
  }
  const initialGoal: TrophyHuntGoal | null = userGame?.trophy_hunting
    ? (userGame?.trophy_hunt_goal ?? "full")
    : null
  const lastSavedFieldsRef = useRef<TrackedFields>({
    status: userGame?.status ?? "backlog",
    statusLocked: userGame?.status_locked ?? false,
    rating: userGame?.personal_rating ?? 0,
    favorite: userGame?.is_favorite ?? false,
    trophyHunting: userGame?.trophy_hunting ?? false,
    trophyHuntGoal: initialGoal,
  })
  const latestFieldsRef = useRef<TrackedFields>(lastSavedFieldsRef.current)
  useEffect(() => {
    latestFieldsRef.current = {
      status: localStatus,
      statusLocked,
      rating: localRating,
      favorite: localFavorite,
      trophyHunting: localTrophyHunting,
      trophyHuntGoal: localTrophyHunting ? localTrophyHuntGoal : null,
    }
  }, [localStatus, statusLocked, localRating, localFavorite, localTrophyHunting, localTrophyHuntGoal])

  // Merges a partial game update into local state and, for a library game,
  // into the parent's list too. The second half is not optional: the
  // re-sync effect below resets `game` from the `userGame` prop every time
  // this modal opens, so an update that only touched local state (as both
  // callers below used to) looked correct in the moment but silently
  // vanished the instant the modal was closed and reopened — confirmed
  // live via a real Recheck HLTB click that "didn't persist". It did
  // persist server-side; nothing had told the library page's list about it.
  function applyGameUpdate(forGameId: number, updatedFields: Partial<import("@/types").Game>) {
    setGame(prev => {
      if (!prev || prev.id !== forGameId) return prev
      const merged = { ...prev, ...updatedFields }
      if (userGame) {
        onUpdate?.({ ...userGame, game: merged })
      }
      return merged
    })
  }

  // Re-sync all local state whenever a different game is opened or the modal re-opens
  useEffect(() => {
    if (userGame && open) {
      setLocalStatus(userGame.status)
      setStatusLocked(userGame.status_locked)
      setLocalRating(userGame.personal_rating ?? 0)
      setLocalFavorite(userGame.is_favorite)
      setLocalTrophyHunting(userGame.trophy_hunting ?? false)
      setLocalTrophyHuntGoal(userGame.trophy_hunt_goal ?? "full")
      setLocalSources(userGame.sources ?? [])
      setHoverRating(0)
      setShowRarityInfo(false)
      setShowAllPlatforms(false)
      setShowFullDescription(false)
      setActiveTab("progress")
      setGame(userGame.game)
      // The values above are what's already persisted — without this, the
      // auto-save effect would see them as "changed" relative to whatever
      // the *previous* game's tracked fields were and fire a spurious save.
      lastSavedFieldsRef.current = {
        status: userGame.status,
        statusLocked: userGame.status_locked,
        rating: userGame.personal_rating ?? 0,
        favorite: userGame.is_favorite,
        trophyHunting: userGame.trophy_hunting ?? false,
        trophyHuntGoal: userGame.trophy_hunting ? (userGame.trophy_hunt_goal ?? "full") : null,
      }
      setFieldsSaveState("idle")
    } else if (gameOnly && open) {
      setShowAllPlatforms(false)
      setShowFullDescription(false)
      setActiveTab("progress")
      setGame(gameOnly)
      setPlatformRefs([])
    }
  }, [userGame?.id, open, userGame, gameOnly])

  const activeGameIdRef = useRef<number | null>(game?.id ?? null)

  function refreshMergeAndRefData(
    targetGameId: number,
    options?: { isCancelled?: () => boolean; clearOnError?: boolean }
  ) {
    const isStale = () =>
      Boolean(options?.isCancelled?.()) || activeGameIdRef.current !== targetGameId
    getGamePlatformRefs(targetGameId)
      .then((refs) => {
        if (!isStale()) setPlatformRefs(refs ?? [])
      })
      .catch(() => {
        if (options?.clearOnError && !isStale()) setPlatformRefs([])
      })
    getRecentMerges({ winnerGameId: targetGameId, includeUndone: false, limit: 5 })
      .then((rows) => {
        if (!isStale()) {
          setRecentMerges(Array.isArray(rows) ? rows : [])
        }
      })
      .catch(() => {
        if (options?.clearOnError && !isStale()) setRecentMerges([])
      })
  }

  useEffect(() => {
    activeGameIdRef.current = open ? (game?.id ?? null) : null
    setPlatformRefs([])
    setRecentMerges([])
    setPendingUnlinkRef(null)
    setAchievementDetail(null)
    setHasReview(false)
    if (!open || !inLibrary || !game?.id) {
      setLoadingAchievements(false)
      return
    }
    const targetGameId = game.id
    let cancelled = false
    refreshMergeAndRefData(targetGameId, { isCancelled: () => cancelled, clearOnError: true })
    // Probe review existence once on open so the Review tab dot shows before the tab mounts.
    getReviewForGame(targetGameId)
      .then(() => {
        if (!cancelled && activeGameIdRef.current === targetGameId) {
          setHasReview(true)
        }
      })
      .catch(() => {
        if (!cancelled && activeGameIdRef.current === targetGameId) {
          setHasReview(false)
        }
      })
    setLoadingAchievements(true)
    getGameAchievements(targetGameId)
      .then((res) => {
        if (!cancelled && activeGameIdRef.current === targetGameId) {
          setAchievementDetail(res)
        }
      })
      .catch(() => {
        if (!cancelled && activeGameIdRef.current === targetGameId) {
          setAchievementDetail(null)
        }
      })
      .finally(() => {
        if (!cancelled && activeGameIdRef.current === targetGameId) {
          setLoadingAchievements(false)
        }
      })
    return () => {
      cancelled = true
    }
  }, [open, inLibrary, game?.id])

  // Trigger enrichment when the modal opens for a game still missing IGDB
  // data, HLTB times, or community tags — or whose IGDB data is stale (see
  // IGDB_METADATA_STALENESS_DAYS below: same rule the backend's own
  // periodic refresh uses, tasks/sync_tasks.py — a game that already has
  // IGDB data isn't exempt from this trigger forever, since IGDB's own
  // entry can be edited/expanded after the game was first enriched; the
  // backend re-checks match confidence before actually re-fetching
  // anything, so this is only a coarse "is it worth asking" gate here).
  // Steam appid backfill deliberately
  // is NOT part of this gate, even though the endpoint still attempts it as
  // a bonus: some games genuinely have no Steam listing IGDB can map to, so
  // steam_appid would never become truthy. Gating on it caused a confirmed
  // live infinite loop — every response hands back a fresh `steam_tags`
  // array (a new reference even when the content is identical), which
  // re-triggers this effect, which re-evaluated needsEnrichment as still
  // true forever because steam_appid could never resolve, so it just kept
  // calling the endpoint for the same game indefinitely.
  // `steam_tags == null` (not falsy): [] means "checked, found nothing" and
  // must not re-trigger a refetch every time the modal opens.
  useEffect(() => {
    if (!open || !game || !game.id) return
    const igdbIsStale =
      !!game.igdb_enriched_at &&
      Date.now() - new Date(game.igdb_enriched_at).getTime() > IGDB_METADATA_STALENESS_DAYS * 24 * 60 * 60 * 1000
    const needsEnrichment =
      !game.igdb_enriched_at || !game.hltb_enriched_at || game.steam_tags == null || igdbIsStale
    if (!needsEnrichment) return

    let cancelled = false
    const gameId = game.id
    const gameName = game.name

    type EnrichResponse = {
      game?: import("@/types").Game | null
      igdb_status?: string
      hltb_status?: string
    }

    import("@/lib/api").then(({ apiFetch }) => {
      if (cancelled) return
      apiFetch<EnrichResponse>(`/api/catalog/enrich/${gameId}`, { method: "POST" })
        .then((result) => {
          if (cancelled) return
          // A toast for IGDB specifically — it's the primary metadata (genres,
          // developer, description) and its absence is the one most worth
          // telling the user about explicitly, rather than the modal just
          // quietly staying empty with no explanation. HLTB's equivalent is
          // shown inline instead (see the "not on HowLongToBeat" note below) —
          // it's a single stat, not a whole missing section.
          if (result.igdb_status === "no_match") {
            toast(`No IGDB match found for "${gameName}"`)
          }
          if (!result.game) return
          // applyGameUpdate's own id check covers "still looking at the
          // same game" — without it, a slow response landing after the
          // user has already switched to a different game would overwrite
          // whatever is on screen with the stale game's data instead.
          applyGameUpdate(gameId, result.game)
        })
        .catch(() => {
          if (cancelled) return
          setDetailsStalled(true)
          toast.error(`Couldn't check for updated info on "${gameName}"`)
        })
    })

    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, game?.id, game?.igdb_enriched_at, game?.hltb_enriched_at, game?.steam_tags, retryNonce])

  // Placeholders must not wait for ever: after a while, say what is going on.
  // Switching to another game starts a fresh wait.
  const stillLoading = !!game && liveDetailsState(userGame?.details_state, game) === "pending"
  useEffect(() => {
    setDetailsStalled(false)
  }, [game?.id, open])
  useEffect(() => {
    if (!open || !stillLoading || detailsStalled) return
    const timer = setTimeout(() => setDetailsStalled(true), DETAILS_PLACEHOLDER_TIMEOUT_MS)
    return () => clearTimeout(timer)
  }, [open, stillLoading, detailsStalled, game?.id, retryNonce])

  // status/rating/favorite auto-save, batched into one PATCH — mirrors what
  // the old manual Save button sent, just triggered by the change itself.
  // A short debounce (not ReviewForm's 1200ms — these are discrete clicks,
  // not typing) coalesces "adjust everything in one sitting" into a single
  // request instead of one per field.
  const AUTOSAVE_FIELDS_DELAY_MS = 500

  // Build a PATCH payload containing only the fields that actually changed
  // so toggling Trophy Hunt (or switching its goal) never sends status or
  // status_locked and cannot trigger auto-status recomputation on the server.
  function buildFieldsPatch(fields: TrackedFields, prev: TrackedFields) {
    const patch: Parameters<typeof updateUserGame>[1] = {}
    if (fields.status !== prev.status || fields.statusLocked !== prev.statusLocked) {
      patch.status = fields.status
      patch.status_locked = fields.statusLocked
    }
    if (fields.rating !== prev.rating) {
      // 0 means "deselected" in this UI's star picker — sent as an explicit
      // null so the backend clears the rating.
      patch.personal_rating = fields.rating || null
    }
    if (fields.favorite !== prev.favorite) patch.is_favorite = fields.favorite
    if (
      fields.trophyHunting !== prev.trophyHunting ||
      fields.trophyHuntGoal !== prev.trophyHuntGoal
    ) {
      patch.trophy_hunting = fields.trophyHunting
      patch.trophy_hunt_goal = fields.trophyHunting ? (fields.trophyHuntGoal ?? "full") : null
    }
    return patch
  }

  async function saveFields(fields: TrackedFields) {
    if (!userGame || !game) return
    const patch = buildFieldsPatch(fields, lastSavedFieldsRef.current)
    if (Object.keys(patch).length === 0) return

    setFieldsSaveState("saving")
    try {
      const updated = await updateUserGame(game.id, patch)
      lastSavedFieldsRef.current = fields
      onUpdate?.(updated)
      if ("trophy_hunting" in patch || "trophy_hunt_goal" in patch) {
        onLibraryChanged?.()
      }
      setFieldsSaveState("saved")
    } catch {
      toast.error("Failed to save changes")
      setFieldsSaveState("error")
    }
  }

  useEffect(() => {
    // Skips the initial mount/re-sync — those values are already what's
    // persisted (see lastSavedFieldsRef's reset in the re-sync effect).
    const timer = setTimeout(() => {
      saveFields({
        status: localStatus,
        statusLocked,
        rating: localRating,
        favorite: localFavorite,
        trophyHunting: localTrophyHunting,
        trophyHuntGoal: localTrophyHunting ? localTrophyHuntGoal : null,
      })
    }, AUTOSAVE_FIELDS_DELAY_MS)
    return () => clearTimeout(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [localStatus, statusLocked, localRating, localFavorite, localTrophyHunting, localTrophyHuntGoal])

  // Flush a not-yet-debounced change when the modal closes (Radix unmounts
  // DialogContent's children) — closing right after a click must not
  // silently drop it.
  useEffect(() => {
    return () => {
      const fields = latestFieldsRef.current
      const patch = buildFieldsPatch(fields, lastSavedFieldsRef.current)
      if (Object.keys(patch).length === 0) return
      if (!userGame || !game) return
      const touchedHunt = "trophy_hunting" in patch || "trophy_hunt_goal" in patch
      updateUserGame(game.id, patch)
        .then(() => {
          if (touchedHunt) onLibraryChanged?.()
        })
        .catch((error) => console.error("Failed to save changes on close:", error))
    }
    // Keyed on game.id, not []: this modal is one persistent instance
    // reused across different games (no `key` prop at the call site), so
    // switching games without ever closing the modal must flush the game
    // being *left*, using that game's own id — not fire once against
    // whatever game happened to be open when this effect was first set up.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [game?.id])

  if (!game) return null

  // Which pill to mark "playing here". A user-set is_current always wins —
  // it exists specifically because a manually recorded copy has no
  // last_played at all (nothing synced it), so auto-detection alone could
  // never mark a physical-only game as being played. Falling back to
  // whichever source has the most recent last_played only applies when
  // nothing has been manually set. ISO date strings compare correctly as
  // plain strings as long as they're all the same (naive UTC) format,
  // which the backend guarantees, so no Date parsing is needed to find
  // the max.
  const manualCurrentId = localSources.find((s) => s.is_current)?.id ?? null
  const autoRecentId = localSources.reduce<{ id: number; last: string } | null>((acc, s) => {
    if (!s.last_played) return acc
    if (!acc || s.last_played > acc.last) return { id: s.id, last: s.last_played }
    return acc
  }, null)?.id ?? null
  const currentSourceId = manualCurrentId ?? autoRecentId

  // Derived from the game's own state, not a one-off request result — this
  // shows correctly whether HowLongToBeat was just checked this session or
  // was already like this from an earlier attempt, unlike a toast, which
  // only ever fires once, right when a fresh check happens. Empty across
  // all four fields can mean two different things — genuinely no match at
  // all, or a confident match with nothing submitted yet (see
  // hltb_listed_no_data's own docstring on the Game model) — so the caption
  // below branches on which, rather than telling the user "not found" for
  // a game that HLTB does list. hltb_coop counts too: an MMO or co-op-only
  // game can have real hours there with every single-player field empty.
  // Library rows say whether details are still loading (pending), found
  // (ready) or not found (unavailable); other rows carry no state.
  const detailsState = liveDetailsState(userGame?.details_state, game)
  // Placeholders only while waiting is still reasonable; after that the note
  // below explains and the boxes show "—" like any missing value.
  const detailsPending = detailsState === "pending" && !detailsStalled
  const detailsNotice: "stalled" | "gave_up" | null =
    game.enrichment_state === "gave_up" ? "gave_up" : detailsState === "pending" && detailsStalled ? "stalled" : null

  // Forget the earlier failures on the server, then ask for the details again.
  const handleRetryDetails = async () => {
    if (retryingDetails) return
    const gameId = game.id
    setRetryingDetails(true)
    try {
      const result = await retryEnrichment(gameId)
      applyGameUpdate(gameId, result.game)
      setDetailsStalled(false)
      setRetryNonce((n) => n + 1)
    } catch {
      toast.error(`Couldn't restart the lookup for "${game.name}"`)
    } finally {
      setRetryingDetails(false)
    }
  }

  const hltbNoTimes =
    !detailsPending && !!game.hltb_enriched_at && !game.hltb_main && !game.hltb_extra
    && !game.hltb_completionist && !game.hltb_coop

  // Manual escape hatch for hltbNoTimes: forces a fresh lookup even though
  // hltb_enriched_at is already set, unlike the on-demand effect above,
  // which only fires when a field is still empty. A past search failure
  // could have been wrongly recorded as a genuine miss, or HLTB could have
  // added the game since the last check — either way, the user decides
  // when it's worth asking again rather than this retrying on its own.
  const handleRecheckHltb = async () => {
    if (recheckingHltb) return
    const gameId = game.id
    const gameName = game.name
    setRecheckingHltb(true)
    try {
      const result = await recheckHltb(gameId)
      applyGameUpdate(gameId, result.game)
      if (result.status === "matched") {
        toast.success(`Found HowLongToBeat times for "${gameName}"`)
      } else if (result.status === "listed_no_data") {
        toast(`"${gameName}" is on HowLongToBeat, but no completion times have been submitted yet`)
      } else if (result.status === "no_match") {
        toast(`Still nothing on HowLongToBeat for "${gameName}"`)
      } else if (result.status === "rate_limited") {
        toast.error("HowLongToBeat is busy right now — try again in a moment.")
      }
    } catch {
      toast.error(`Couldn't recheck "${gameName}" on HowLongToBeat`)
    } finally {
      setRecheckingHltb(false)
    }
  }

  // The escape hatch for a game HLTB lists under a genuinely different
  // title Recheck can never bridge safely — a search can surface the
  // real listing at too low a similarity to accept automatically without
  // risking a match to a different game in the same numbered series.
  const handleManualHltbMatch = async () => {
    if (submittingHltbLink || !hltbLinkInput.trim()) return
    const gameId = game.id
    const gameName = game.name
    setSubmittingHltbLink(true)
    try {
      const result = await manualHltbMatch(gameId, hltbLinkInput.trim())
      applyGameUpdate(gameId, result.game)
      toast.success(`Matched "${gameName}" on HowLongToBeat`)
      setShowHltbLinkInput(false)
      setHltbLinkInput("")
    } catch {
      toast.error("Couldn't match that link — check it's a real howlongtobeat.com/game/... page.")
    } finally {
      setSubmittingHltbLink(false)
    }
  }

  const handleManualIgdbMatch = async () => {
    if (submittingIgdbLink || !igdbLinkInput.trim()) return
    const gameId = game.id
    const gameName = game.name
    setSubmittingIgdbLink(true)
    try {
      const result = await manualIgdbMatch(gameId, igdbLinkInput.trim())
      applyGameUpdate(gameId, result.game)
      toast.success(`Matched "${gameName}" on IGDB`)
      setShowIgdbLinkInput(false)
      setIgdbLinkInput("")
    } catch {
      toast.error("Couldn't match that link — check it's a real igdb.com/games/... page.")
    } finally {
      setSubmittingIgdbLink(false)
    }
  }

  // No rating shown doesn't distinguish "genuinely unrated" from "matched
  // to the wrong IGDB entry" — a game can match via steam_appid to an
  // IGDB placeholder entry with no rating data, while the real entry
  // (which IGDB's own external_games mapping for that Steam appid may
  // now correctly point to) has one. Recheck is phrased neutrally rather
  // than as a "not found" claim for the same reason: a small, unrated
  // indie game is a common, entirely correct case this would otherwise
  // misdiagnose.
  const igdbRating = displayIgdbRating(game)
  const igdbNoRating = !detailsPending && !!game.igdb_enriched_at && !igdbRating

  // Hero — candidates come from heroImageSrcs and are walked live by
  // CoverImage, so a 404 on one falls through to the next and finally to
  // the placeholder, exactly like the cards.
  const heroSrcs = heroImageSrcs(game)

  const handleRecheckIgdb = async () => {
    if (recheckingIgdb) return
    const gameId = game.id
    const gameName = game.name
    const previousIgdbId = game.igdb_id
    setRecheckingIgdb(true)
    try {
      const result = await recheckIgdb(gameId)
      applyGameUpdate(gameId, result.game)
      if (result.status === "matched") {
        const sameEntry = result.game.igdb_id === previousIgdbId
        const stillNoRating = result.game.igdb_rating == null && result.game.igdb_aggregated_rating == null
        if (sameEntry && stillNoRating) {
          // A genuinely unrated title on IGDB is a common, correct outcome,
          // not a failure to fix — "Refreshed" here would claim a fix that
          // didn't happen, since nothing about the match actually changed.
          toast(`"${gameName}" is still matched the same way on IGDB — it just has no rating there.`)
        } else {
          toast.success(`Refreshed IGDB match for "${gameName}"`)
        }
      } else if (result.status === "no_match") {
        toast(`No confident IGDB match for "${gameName}"`)
      } else if (result.status === "rate_limited") {
        toast.error("IGDB is busy right now — try again in a moment.")
      }
    } catch {
      toast.error(`Couldn't recheck "${gameName}" on IGDB`)
    } finally {
      setRecheckingIgdb(false)
    }
  }

  function handleStatusClick(value: GameStatus) {
    setLocalStatus(value)
    setStatusLocked(true)
  }

  function handleResetStatus() {
    if (!userGame) return
    setStatusLocked(false)
    const mins = userGame.playtime_minutes
    const total = userGame.achievement_count
    const score = userGame.achievement_score
    if (mins === 0) setLocalStatus("backlog")
    else if (total > 0 && score === 100) setLocalStatus("played")
    else setLocalStatus("playing")
  }

  // Corrects whether one ownership record is digital or physical — the one
  // fact no sync provider can report on its own (see the backend
  // UserGameSource.format docstring). Per-source, not per-game: a title can
  // be owned on the same platform both ways, or physically on one console
  // and digitally on another.
  async function handleToggleFormat(source: UserGameSource) {
    if (togglingSourceId !== null) return
    const nextFormat = source.format === "physical" ? "digital" : "physical"
    setTogglingSourceId(source.id)
    try {
      const updated = await updateSourceFormat(source.id, nextFormat)
      setLocalSources(updated.sources ?? [])
      onUpdate?.(updated)
    } catch {
      const label = platformConfig(source.platform)?.label ?? source.platform
      toast.error(`Couldn't update ${label} ownership`)
    } finally {
      setTogglingSourceId(null)
    }
  }

  // Records an additional copy of this game — the escape hatch for owning
  // it more than one way at once (Steam digital, and separately PS4
  // physical and PS4 digital, say). The toggle above can only flip an
  // *existing* source's format; it can't create the third record.
  async function handleAddSource() {
    if (submittingAddSource || !game) return
    setSubmittingAddSource(true)
    try {
      const updated = await addSource(game.id, addSourcePlatform, addSourceFormat)
      setLocalSources(updated.sources ?? [])
      onUpdate?.(updated)
      toast.success(`Added ${platformConfig(addSourcePlatform)?.label ?? addSourcePlatform} (${addSourceFormat}) to "${game.name}"`)
      setShowAddSource(false)
    } catch {
      toast.error("Couldn't add that copy")
    } finally {
      setSubmittingAddSource(false)
    }
  }

  // Drops one ownership record entirely — distinct from the toggle above,
  // which only flips an *existing* source's format and fails with a
  // collision error if the target format already exists as its own
  // source (the real case that surfaced this: no way to say "I no longer
  // have the physical copy" once the digital one was also on record).
  // The actual removal happens in confirmRemoveSource, via the in-app
  // ConfirmDialog below — this just opens it.
  function handleRemoveSource(source: UserGameSource) {
    if (removingSourceId !== null) return
    setPendingRemoval(source)
  }

  async function confirmRemoveSource() {
    const source = pendingRemoval
    if (!source || !game) return
    const label = platformConfig(source.platform)?.label ?? source.platform
    const formatLabel = source.format === "physical" ? "Physical" : "Digital"
    setRemovingSourceId(source.id)
    try {
      const updated = await removeSource(source.id)
      setLocalSources(updated.sources ?? [])
      onUpdate?.(updated)
      toast.success(`Removed ${label} · ${formatLabel}`)
    } catch {
      toast.error(`Couldn't remove ${label} · ${formatLabel}`)
    } finally {
      setRemovingSourceId(null)
    }
  }

  // Sets (or clears) the user-facing "playing here" marker on one source —
  // see currentSourceId's own comment for why this can't be inferred alone.
  // Clicking the marker on the already-current pill clears it, reverting
  // to auto-detection from last_played; clicking a different pill's marker
  // moves it there instead (the backend clears every sibling first).
  async function handleSetCurrent(source: UserGameSource) {
    if (settingCurrentId !== null) return
    const label = platformConfig(source.platform)?.label ?? source.platform
    const nextCurrent = !source.is_current
    setSettingCurrentId(source.id)
    try {
      const updated = await setSourceCurrent(source.id, nextCurrent)
      setLocalSources(updated.sources ?? [])
      onUpdate?.(updated)
    } catch {
      toast.error(`Couldn't update ${label}`)
    } finally {
      setSettingCurrentId(null)
    }
  }

  // Corrects a source stuck on the generic "playstation" bucket (a real
  // sync can still land there when trophy data had nothing console-
  // specific) to whichever console the user actually owns it on. Updates
  // the existing source in place — unlike remove-then-add-copy, this
  // can't lose whatever playtime/trophies already synced onto it.
  async function handleCorrectPlatform(source: UserGameSource, platform: string) {
    if (correctingPlatformId !== null || !platform) return
    setCorrectingPlatformId(source.id)
    try {
      const updated = await correctSourcePlatform(source.id, platform)
      setLocalSources(updated.sources ?? [])
      onUpdate?.(updated)
      toast.success(`Set to ${platformConfig(platform)?.label ?? platform}`)
      setFixingPlatformFor(null)
    } catch {
      toast.error("Couldn't update the console")
    } finally {
      setCorrectingPlatformId(null)
    }
  }

  async function confirmUnlinkRef() {
    const ref = pendingUnlinkRef
    if (!ref || !game) return
    const targetGameId = game.id
    setUnlinkingRefId(ref.id)
    try {
      const result = await unlinkPlatformRef(targetGameId, ref.id)
      if (activeGameIdRef.current === targetGameId) {
        setPlatformRefs(result.remaining_refs)
      }
      toast.success(result.message)
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        toast.error(`Can't unlink ${ref.platform_game_id}: it's the last platform ID for this platform.`)
        getGamePlatformRefs(targetGameId)
          .then((refs) => {
            if (activeGameIdRef.current === targetGameId) setPlatformRefs(refs ?? [])
          })
          .catch(() => {})
      } else if (err instanceof ApiError && err.status === 404) {
        toast.error(`${ref.platform_game_id} was already removed.`)
        getGamePlatformRefs(targetGameId)
          .then((refs) => {
            if (activeGameIdRef.current === targetGameId) setPlatformRefs(refs ?? [])
          })
          .catch(() => {})
      } else {
        toast.error(`Couldn't unlink ${ref.platform_game_id}`)
      }
    } finally {
      setUnlinkingRefId(null)
    }
  }

  async function handleUndoMerge(merge: MergeHistoryEntry) {
    if (!game) return
    const targetGameId = game.id
    setUndoingMergeId(merge.id)
    try {
      const res = await undoLibraryMerge(merge.id)
      refreshMergeAndRefData(targetGameId)
      onUpdate?.(res.winner)
      onLibraryChanged?.()
      toast.success(`Undid merge: restored "${res.restored.game.name}" and "${res.winner.game.name}"`)
    } catch (err) {
      toast.error(extractUndoErrorMessage(err))
    } finally {
      setUndoingMergeId(null)
    }
  }

  const reversibleMerges = recentMerges.filter((m) => !m.undone_at && m.can_undo)

  const duplicatePlatformGroups = (() => {
    const byPlatform: Record<string, GamePlatformRef[]> = {}
    for (const ref of platformRefs) {
      ;(byPlatform[ref.platform] ??= []).push(ref)
    }
    return Object.entries(byPlatform).filter(([, refs]) => refs.length > 1)
  })()

  async function toggleHidden() {
    if (!userGame || !game) return
    setSaving(true)
    try {
      const updated = await updateUserGame(game.id, {
        hidden: !userGame.hidden,
      })
      onUpdate?.(updated)
    } catch {
      toast.error(userGame.hidden ? "Failed to unhide game" : "Failed to hide game")
    } finally {
      setSaving(false)
    }
  }

  const isLongDescription = (game.description?.length ?? 0) > SYNOPSIS_TRUNCATE_LENGTH
  const visiblePlatforms = showAllPlatforms ? availableOn : availableOn.slice(0, AVAILABLE_ON_CAP)
  const hiddenPlatformCount = Math.max(0, availableOn.length - AVAILABLE_ON_CAP)
  const headerMetaLine = [game.release_year, game.developer].filter(Boolean).join(" · ")
  const hasMetadataGrid =
    Boolean(game.developer) ||
    Boolean(game.release_year) ||
    availableOn.length > 0 ||
    (game.themes?.length ?? 0) > 0 ||
    (game.game_modes?.length ?? 0) > 0 ||
    (game.player_perspectives?.length ?? 0) > 0
  const canMerge = Boolean(inLibrary && libraryGames && libraryGames.length > 1 && onMerge)
  const progressCounts = (() => {
    if (achievementDetail && achievementDetail.platforms.length > 0) {
      const unlocked = achievementDetail.platforms.reduce((sum, p) => sum + p.achievements_unlocked, 0)
      const total = achievementDetail.platforms.reduce((sum, p) => sum + p.achievements_total, 0)
      return total > 0 ? { unlocked, total } : null
    }
    if (userGame && userGame.achievement_count > 0) {
      return { unlocked: userGame.achievement_unlocked ?? 0, total: userGame.achievement_count }
    }
    return null
  })()

  const catalogContent = (
    <>
      {/* IGDB & HLTB catalog strip — balanced 4-up grid */}
      <section aria-label="IGDB & HLTB" className="mb-4">
        <h3 className="text-xs font-medium uppercase tracking-wide text-text-muted mb-2">
          IGDB &amp; HLTB
        </h3>
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mb-4">
          {/* An MMO or co-op-only game has no "Main Story" at all on HLTB;
              its real time sits under hltb_coop instead. Swaps the label
              rather than adding a 5th box. */}
          <StatBox
            icon={Gamepad2}
            label={game.hltb_main || !game.hltb_coop ? "Main Story" : "Co-Op"}
            value={game.hltb_main ? formatHltb(game.hltb_main) : (game.hltb_coop ? formatHltb(game.hltb_coop) : "—")}
            color="green"
            loading={detailsPending}
          />
          <StatBox icon={Gamepad2} label="Main + Extra" value={game.hltb_extra ? formatHltb(game.hltb_extra) : "—"} color="green" loading={detailsPending} />
          <StatBox icon={Gamepad2} label="Completionist" value={game.hltb_completionist ? formatHltb(game.hltb_completionist) : "—"} loading={detailsPending} />
          <StatBox
            icon={Star}
            label={igdbRating?.isCritic ? "IGDB Crit." : "IGDB"}
            value={igdbRating ? formatRating(igdbRating.value) : "—"}
            color="warning"
            loading={detailsPending}
          />
        </div>
        {detailsNotice && (
          <div className="-mt-2 mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-text-muted" role="status">
            <p>
              {detailsNotice === "gave_up"
                ? "We couldn't load details for this game after several tries."
                : "Details for this game are taking longer than usual. The app keeps trying in the background."}
            </p>
            <button
              type="button"
              onClick={handleRetryDetails}
              disabled={retryingDetails}
              className="inline-flex items-center gap-1 text-catalog-400 hover:text-catalog-300 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <RotateCcw className={cn("h-3 w-3", retryingDetails && "animate-spin")} aria-hidden="true" />
              Try again
            </button>
          </div>
        )}
        {hltbNoTimes && (
          <div className="-mt-2 mb-4">
            <p className="text-xs text-text-muted flex items-center gap-1.5 flex-wrap">
              {game.hltb_listed_no_data
                ? "Listed on HowLongToBeat, but no completion times submitted yet."
                : "Not found on HowLongToBeat."}
              <button
                type="button"
                onClick={handleRecheckHltb}
                disabled={recheckingHltb}
                className="inline-flex items-center gap-1 text-catalog-400 hover:text-catalog-300 disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <RotateCcw className={cn("h-3 w-3", recheckingHltb && "animate-spin")} />
                {recheckingHltb ? "Rechecking…" : "Recheck"}
              </button>
              {!game.hltb_listed_no_data && !showHltbLinkInput && (
                <button
                  type="button"
                  onClick={() => setShowHltbLinkInput(true)}
                  className="text-text-muted underline decoration-dotted hover:text-text-secondary"
                >
                  Paste a link instead
                </button>
              )}
            </p>
            {showHltbLinkInput && (
              <div className="mt-1.5 flex items-center gap-1.5">
                <input
                  type="text"
                  value={hltbLinkInput}
                  onChange={(e) => setHltbLinkInput(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && handleManualHltbMatch()}
                  placeholder="https://howlongtobeat.com/game/..."
                  aria-label="HowLongToBeat game URL"
                  className="flex-1 min-w-0 rounded border border-bg-border bg-bg-elevated px-2 py-1 text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-1 focus:ring-catalog-500"
                />
                <button
                  type="button"
                  onClick={handleManualHltbMatch}
                  disabled={submittingHltbLink || !hltbLinkInput.trim()}
                  className="shrink-0 text-xs text-catalog-400 hover:text-catalog-300 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {submittingHltbLink ? "Matching…" : "Match"}
                </button>
                <button
                  type="button"
                  onClick={() => { setShowHltbLinkInput(false); setHltbLinkInput("") }}
                  className="shrink-0 text-xs text-text-muted hover:text-text-secondary"
                >
                  Cancel
                </button>
              </div>
            )}
          </div>
        )}
        {igdbNoRating && (
          <p className="-mt-2 mb-4 text-xs text-text-muted flex items-center gap-1.5">
            No IGDB rating available.
            <button
              type="button"
              onClick={handleRecheckIgdb}
              disabled={recheckingIgdb}
              className="inline-flex items-center gap-1 text-catalog-400 hover:text-catalog-300 disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <RotateCcw className={cn("h-3 w-3", recheckingIgdb && "animate-spin")} />
              {recheckingIgdb ? "Rechecking…" : "Recheck match"}
            </button>
          </p>
        )}
      </section>

      {/* Synopsis */}
      {game.description && (
        <div className="mb-4">
          <p
            className={cn(
              "text-sm text-text-secondary leading-relaxed",
              isLongDescription && !showFullDescription && "line-clamp-4"
            )}
          >
            {game.description}
          </p>
          {isLongDescription && (
            <button
              type="button"
              aria-expanded={showFullDescription}
              onClick={() => setShowFullDescription((prev) => !prev)}
              className="mt-1 rounded text-xs text-catalog-400 hover:text-catalog-300 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-catalog-400"
            >
              {showFullDescription ? "Show less" : "Show more"}
            </button>
          )}
        </div>
      )}

      {/* Compact 2-column Metadata Grid */}
      {hasMetadataGrid && (
        <div className="mb-4 grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 rounded-xl border border-bg-border/70 bg-bg-elevated/30 p-3.5">
          {game.developer && (
            <MetadataField icon={Building2} label="Developer">
              <span className="text-sm text-text-primary">{game.developer}</span>
            </MetadataField>
          )}
          {game.release_year && (
            <MetadataField icon={Calendar} label="Year">
              <span className="text-sm text-text-primary">{game.release_year}</span>
            </MetadataField>
          )}
          {availableOn.length > 0 && (
            <MetadataField icon={Joystick} label="Available On" className="sm:col-span-2">
              <div className="flex flex-wrap items-center gap-1.5">
                {isPlatformExclusiveGame ? (
                  <Badge variant="secondary" className="text-xs font-medium" title={`Only released on ${availableOn[0]}`}>
                    {availableOn[0]} Exclusive
                  </Badge>
                ) : (
                  <>
                    {visiblePlatforms.map((platform) => (
                      <Badge key={platform} variant="outline" className="text-xs" title={`Available on ${platform}`}>
                        {platform}
                      </Badge>
                    ))}
                    {hiddenPlatformCount > 0 && (
                      <button
                        type="button"
                        aria-expanded={showAllPlatforms}
                        onClick={() => setShowAllPlatforms((prev) => !prev)}
                        className="rounded-full border border-dashed border-bg-border px-2.5 py-0.5 text-xs text-text-muted hover:border-catalog-400/50 hover:text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-catalog-400"
                      >
                        {showAllPlatforms ? "Show less" : `+${hiddenPlatformCount} more`}
                      </button>
                    )}
                  </>
                )}
              </div>
            </MetadataField>
          )}
          {game.themes && game.themes.length > 0 && (
            <MetadataField icon={Map} label="Themes">
              <div className="flex flex-wrap gap-1.5">
                {game.themes.map((theme) => (
                  <Badge key={theme} variant="outline" className="text-xs">
                    {theme}
                  </Badge>
                ))}
              </div>
            </MetadataField>
          )}
          {game.game_modes && game.game_modes.length > 0 && (
            <MetadataField icon={Monitor} label="Game Modes">
              <div className="flex flex-wrap gap-1.5">
                {game.game_modes.map((mode) => (
                  <Badge key={mode} variant="outline" className="text-xs">
                    {mode}
                  </Badge>
                ))}
              </div>
            </MetadataField>
          )}
          {game.player_perspectives && game.player_perspectives.length > 0 && (
            <MetadataField icon={Users} label="Perspectives">
              <div className="flex flex-wrap gap-1.5">
                {game.player_perspectives.map((perspective) => (
                  <Badge key={perspective} variant="outline" className="text-xs">
                    {perspective}
                  </Badge>
                ))}
              </div>
            </MetadataField>
          )}
        </div>
      )}

      {/* External Links */}
      <div className="flex flex-wrap gap-2">
        {game.steam_appid && (
          <a
            href={`https://store.steampowered.com/app/${game.steam_appid}`}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs text-text-secondary hover:text-text-primary bg-bg-elevated hover:bg-bg-elevated/80 transition-colors border border-bg-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            View on Steam
          </a>
        )}
        {game.igdb_id && game.name && (
          <a
            href={`https://www.igdb.com/games/${game.name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "")}`}
            target="_blank"
            rel="noopener noreferrer"
            className="flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs text-text-secondary hover:text-text-primary bg-bg-elevated hover:bg-bg-elevated/80 transition-colors border border-bg-border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            View on IGDB
          </a>
        )}
      </div>
    </>
  )

  return (
    <>
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        {/*
          Radix expects DialogDescription in the tree when Content mounts; keep it
          first so aria-describedby resolves (avoids console warning).
        */}
        <DialogDescription className="sr-only">
          Library details for {game.name}: playtime, achievements, status, and personal rating.
        </DialogDescription>
        <div className="relative h-44 sm:h-48 w-full overflow-hidden rounded-t-xl">
          <CoverImage
            srcs={heroSrcs}
            alt={game.name}
            sizes="(max-width: 48rem) 100vw, 48rem"
            priority
          />
          <div className="absolute inset-0 bg-linear-to-t from-bg-card via-bg-card/60 to-transparent" />
        </div>

        <div className="px-6 pb-6 -mt-12 relative">
          <DialogHeader className="px-0 pb-3">
            <DialogTitle className="text-xl">{game.name}</DialogTitle>
            <div className="flex flex-wrap items-center gap-1.5 mt-2">
              {detailsPending && <DetailsPlaceholder className="h-6" />}
              {detailsState === "unavailable" && !game.genres?.length && (
                <p className="text-xs text-text-muted">No extra details found for this game.</p>
              )}
              {game.genres?.map((g) => (
                <span key={g} className={cn("rounded-full border px-2.5 py-0.5 text-xs", genreColors(g))}>
                  {g}
                </span>
              ))}
              {headerMetaLine && (
                <span className="text-xs text-text-muted">
                  {headerMetaLine}
                </span>
              )}
            </div>
            {/* Real player-voted tags (Souls-like, Roguelike, Difficult, ...) —
                kept visually distinct (plain outline, no genre coloring) since
                these describe how the game plays, not what category it's in. */}
            {game.steam_tags && game.steam_tags.length > 0 && (
              <div className="flex flex-wrap gap-1.5 mt-1.5">
                {game.steam_tags.slice(0, 6).map((tag) => (
                  <span
                    key={tag}
                    className="rounded-full border border-bg-border px-2.5 py-0.5 text-xs text-text-muted"
                  >
                    {tag}
                  </span>
                ))}
              </div>
            )}
          </DialogHeader>

          {/* Ownership — Library only. Placed directly above Your Game so owned
              copies and the "+ Add another copy" prompt stay above the fold. */}
          {isLibraryGame && (
            <div className="mb-4">
              {!inLibrary && (
                <p className="mb-1.5 text-xs text-text-muted">
                  Not in your library yet — add a copy below to start tracking it.
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2">
                {localSources.map((source) => {
                  const isPhysical = source.format === "physical"
                  const label = platformConfig(source.platform)?.label ?? source.platform
                  const isCurrent = source.id === currentSourceId
                  const isGenericPlaystation = source.platform === "playstation"
                  const busy =
                    togglingSourceId === source.id ||
                    removingSourceId === source.id ||
                    settingCurrentId === source.id ||
                    correctingPlatformId === source.id
                  return (
                    <div key={source.id} className="contents">
                    <div
                      className={cn(
                        "flex items-center gap-1 rounded-full border py-1 pl-2.5 pr-1 text-xs transition-colors",
                        // "Playing here" is the highlight that matters — digital
                        // vs physical is real information but shouldn't compete
                        // for attention, so it's a muted text tint on the word
                        // itself (below) rather than a colored pill background.
                        isCurrent
                          ? "bg-purple-500/20 text-purple-100 border-purple-500/50"
                          : "bg-bg-elevated text-text-secondary border-bg-border"
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => handleToggleFormat(source)}
                        disabled={busy}
                        title={`Mark ${label} as ${isPhysical ? "digital" : "physical"}`}
                        className="hover:underline disabled:opacity-50 disabled:cursor-not-allowed"
                      >
                        {label} ·{" "}
                        <span className={isPhysical && !isCurrent ? "text-warning-400" : undefined}>
                          {isPhysical ? "Physical" : "Digital"}
                        </span>
                        {isCurrent && <span className="ml-1 font-semibold"> · playing here</span>}
                      </button>
                      {/* Generic "playstation" is PSN sync's own fallback when
                          trophy data had nothing console-specific. */}
                      {isGenericPlaystation && (
                        <button
                          type="button"
                          onClick={() => setFixingPlatformFor(fixingPlatformFor === source.id ? null : source.id)}
                          disabled={busy}
                          aria-label={`Set which PlayStation console ${game.name} is on`}
                          title="Which console is this on?"
                          className="rounded-full p-0.5 text-text-muted hover:bg-purple-500/20 hover:text-purple-400 disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          <Wrench className="h-3 w-3" />
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => handleSetCurrent(source)}
                        disabled={busy}
                        aria-pressed={isCurrent}
                        aria-label={isCurrent ? `Stop marking ${label} as playing here` : `Mark ${label} as playing here`}
                        title={isCurrent ? "Playing here — click to unset" : "Mark as playing here"}
                        className={cn(
                          "rounded-full p-0.5 disabled:opacity-50 disabled:cursor-not-allowed",
                          isCurrent ? "text-purple-100" : "text-text-muted hover:bg-purple-500/20 hover:text-purple-400"
                        )}
                      >
                        <Play className="h-3 w-3" fill={isCurrent ? "currentColor" : "none"} />
                      </button>
                      {localSources.length > 1 && (
                        <button
                          type="button"
                          onClick={() => handleRemoveSource(source)}
                          disabled={busy}
                          aria-label={`Remove ${label} ${isPhysical ? "physical" : "digital"} copy`}
                          className="rounded-full p-0.5 text-text-muted hover:bg-danger-500/20 hover:text-danger-400 disabled:opacity-50 disabled:cursor-not-allowed"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      )}
                    </div>
                    {isGenericPlaystation && fixingPlatformFor === source.id && (
                      <select
                        autoFocus
                        disabled={busy}
                        defaultValue=""
                        onChange={(e) => handleCorrectPlatform(source, e.target.value)}
                        aria-label="Which console?"
                        className="rounded-full border border-purple-500/40 bg-bg-elevated px-2 py-1 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500 disabled:opacity-50"
                      >
                        <option value="" disabled>Which console?</option>
                        {PS_CONSOLE_CONFIG.map((p) => (
                          <option key={p.value} value={p.value}>{p.label}</option>
                        ))}
                      </select>
                    )}
                    </div>
                  )
                })}
                {!showAddSource && (
                  <button
                    type="button"
                    onClick={() => setShowAddSource(true)}
                    className="rounded-full border border-dashed border-bg-border px-2.5 py-1 text-xs text-text-muted hover:border-purple-500/40 hover:text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
                  >
                    + Add another copy
                  </button>
                )}
                {localSources.length > 1 && (
                  <InfoTooltip ariaLabel="Where these totals come from">
                    <p className="mb-1.5 font-medium text-text-primary">
                      Combined from {localSources.length} sources
                    </p>
                    <div className="space-y-1">
                      {localSources.map((s) => {
                        const label = platformConfig(s.platform)?.label ?? s.platform
                        const formatLabel = s.format === "physical" ? "Physical" : "Digital"
                        return (
                          <div key={s.id}>
                            <div className="flex items-center justify-between gap-3">
                              <span>
                                {label} · {formatLabel}
                                {s.id === currentSourceId && <span className="text-purple-400"> — playing here</span>}
                              </span>
                              <span className="shrink-0 text-text-muted">
                                {s.playtime_minutes != null ? formatPlaytime(s.playtime_minutes) : "no data"}
                              </span>
                            </div>
                            {s.last_played && (
                              <p className="text-2xs text-text-muted">Last played {formatLocalDate(s.last_played)}</p>
                            )}
                          </div>
                        )
                      })}
                    </div>
                  </InfoTooltip>
                )}
              </div>
              {showAddSource && (
                <div className="mt-2 flex items-center gap-1.5">
                  <select
                    value={addSourcePlatform}
                    onChange={(e) => setAddSourcePlatform(e.target.value)}
                    className="rounded border border-bg-border bg-bg-elevated px-2 py-1 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500"
                  >
                    {ADDABLE_PLATFORM_CONFIG.map((p) => (
                      <option key={p.value} value={p.value}>{p.label}</option>
                    ))}
                  </select>
                  <select
                    value={addSourceFormat}
                    onChange={(e) => setAddSourceFormat(e.target.value as "digital" | "physical")}
                    className="rounded border border-bg-border bg-bg-elevated px-2 py-1 text-xs text-text-primary focus:outline-none focus:ring-1 focus:ring-purple-500"
                  >
                    <option value="physical">Physical</option>
                    <option value="digital">Digital</option>
                  </select>
                  <button
                    type="button"
                    onClick={handleAddSource}
                    disabled={submittingAddSource}
                    className="shrink-0 text-xs text-purple-400 hover:text-purple-300 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                    {submittingAddSource ? "Adding…" : "Add"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowAddSource(false)}
                    className="shrink-0 text-xs text-text-muted hover:text-text-secondary"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Your Game action bar — owned games only, placed above the fold */}
          {inLibrary && userGame && (
            <section
              aria-label="Your game"
              className="mb-4 rounded-xl border border-bg-border bg-bg-elevated/40 p-3.5 space-y-3"
            >
              {/* Row 1: Playtime, Status pills, save state */}
              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-primary">
                      <Clock className="h-3.5 w-3.5 text-text-muted" aria-hidden="true" />
                      {formatPlaytime(userGame.playtime_minutes)} played
                    </span>
                    <div className="flex flex-wrap gap-1.5" role="group" aria-label="Status">
                      <span className="sr-only">Status</span>
                      {STATUS_CONFIG.map(({ value, label, modalClass }) => {
                        const isSelected = localStatus === value
                        return (
                          <button
                            key={value}
                            type="button"
                            aria-pressed={isSelected}
                            onClick={() => handleStatusClick(value)}
                            className={cn(
                              "rounded-lg px-2.5 py-1 text-xs font-medium transition-all duration-300 motion-reduce:transition-none relative focus:outline-none focus-visible:ring-2 focus-visible:ring-catalog-400",
                              isSelected
                                ? cn(modalClass, "border border-current/60 ring-2 ring-offset-2 ring-offset-bg-card ring-current/70 shadow-lg")
                                : "text-text-muted border border-transparent bg-bg-elevated/40 hover:bg-bg-elevated hover:text-text-primary"
                            )}
                          >
                            {label}
                          </button>
                        )
                      })}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs text-text-muted" aria-live="polite">
                    {fieldsSaveState === "saving" && (
                      <>
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        Saving…
                      </>
                    )}
                    {fieldsSaveState === "saved" && (
                      <>
                        <Check className="h-3.5 w-3.5 text-green-400" />
                        Saved
                      </>
                    )}
                    {fieldsSaveState === "error" && <span className="text-danger-400">Failed to save</span>}
                  </div>
                </div>
                {userGame.auto_pause_skipped_no_date && !statusLocked && localStatus === "playing" && (
                  <p className="flex items-center gap-1.5 text-xs text-warning-300">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-warning-400" aria-hidden="true" />
                    <span>
                      No last-played date on record, so auto-pause skipped this game. Choose a status
                      above to set it manually.
                    </span>
                  </p>
                )}
              </div>

              {/* Row 2: 10-star Rating, Favorite, Trophy Hunt */}
              <div className="flex flex-wrap items-center gap-2 border-t border-bg-border/60 pt-2.5">
                <div
                  role="group"
                  aria-label="Rating"
                  className="flex items-center gap-0.5"
                  onMouseLeave={() => setHoverRating(0)}
                >
                  {[...Array(10)].map((_, i) => (
                    <button
                      key={i}
                      type="button"
                      aria-label={`Rate ${i + 1} out of 10`}
                      aria-pressed={i + 1 === localRating}
                      onClick={() => setLocalRating(i + 1 === localRating ? 0 : i + 1)}
                      onMouseEnter={() => setHoverRating(i + 1)}
                      className={cn(
                        "h-5 w-5 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400 rounded",
                        i < (hoverRating || localRating) ? "text-warning-400" : "text-text-muted hover:text-warning-600"
                      )}
                    >
                      ★
                    </button>
                  ))}
                  {localRating > 0 && (
                    <span className="ml-1 text-xs text-text-muted">{localRating}/10</span>
                  )}
                </div>

                <div className="ml-auto flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    aria-pressed={localFavorite}
                    onClick={() => setLocalFavorite(!localFavorite)}
                    className={cn(
                      "flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs transition-colors border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-card",
                      localFavorite
                        ? "text-warning-400 border-warning-500/30 bg-warning-500/10 hover:bg-warning-500/20"
                        : "text-text-muted border-bg-border hover:text-warning-400 hover:border-warning-500/30 hover:bg-warning-500/10"
                    )}
                    title={localFavorite ? "Remove from favorites" : "Mark as favorite"}
                  >
                    <Star className={cn("h-3.5 w-3.5", localFavorite && "fill-warning-400")} />
                    {localFavorite ? "Favorited" : "Favorite"}
                  </button>

                  <button
                    type="button"
                    aria-pressed={localTrophyHunting}
                    onClick={() => {
                      const next = !localTrophyHunting
                      setLocalTrophyHunting(next)
                      if (next && localTrophyHuntGoal !== "base" && localTrophyHuntGoal !== "full") {
                        setLocalTrophyHuntGoal("full")
                      }
                    }}
                    className={cn(
                      "flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs transition-colors border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-card",
                      localTrophyHunting
                        ? "text-warning-300 border-warning-500/40 bg-warning-500/15 hover:bg-warning-500/20"
                        : "text-text-muted border-bg-border hover:text-warning-300 hover:border-warning-500/30 hover:bg-warning-500/10"
                    )}
                    title={localTrophyHunting ? "Turn off Trophy Hunt" : "Pin to Active Trophy Hunts"}
                  >
                    <Target className="h-3.5 w-3.5" aria-hidden="true" />
                    Trophy Hunt
                  </button>
                </div>
              </div>

              {localTrophyHunting && (
                <div className="flex flex-wrap items-center justify-end gap-2">
                  <span className="text-xs text-text-muted">Hunt goal:</span>
                  <div
                    role="group"
                    aria-label="Trophy Hunt goal"
                    className="inline-flex items-center gap-1 rounded-lg border border-warning-500/25 bg-bg-elevated p-0.5"
                  >
                    <button
                      type="button"
                      aria-pressed={localTrophyHuntGoal === "base"}
                      onClick={() => setLocalTrophyHuntGoal("base")}
                      className={cn(
                        "rounded-md px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400",
                        localTrophyHuntGoal === "base"
                          ? "bg-warning-500/20 text-warning-300"
                          : "text-text-muted hover:text-text-primary"
                      )}
                    >
                      Base Game
                    </button>
                    <button
                      type="button"
                      aria-pressed={localTrophyHuntGoal === "full"}
                      onClick={() => setLocalTrophyHuntGoal("full")}
                      className={cn(
                        "rounded-md px-2.5 py-1 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-warning-400",
                        localTrophyHuntGoal === "full"
                          ? "bg-warning-500/20 text-warning-300"
                          : "text-text-muted hover:text-text-primary"
                      )}
                    >
                      Full 100%
                    </button>
                  </div>
                </div>
              )}
            </section>
          )}

          {inLibrary && userGame ? (
            <Tabs
              value={activeTab}
              onValueChange={(value) => setActiveTab(value as "progress" | "about" | "review")}
            >
              <TabsList aria-label="Game details">
                <TabsTrigger value="progress">
                  <span>My Progress</span>
                  {progressCounts && (
                    <span className="text-xs font-normal text-text-muted">
                      ({progressCounts.unlocked}/{progressCounts.total})
                    </span>
                  )}
                </TabsTrigger>
                <TabsTrigger value="about">About</TabsTrigger>
                <TabsTrigger value="review">
                  <span>Review</span>
                  {hasReview && (
                    <span
                      aria-label="Has saved review"
                      className="h-1.5 w-1.5 rounded-full bg-purple-400"
                    />
                  )}
                </TabsTrigger>
              </TabsList>

              <TabsContent value="progress" className="space-y-4">
                <GameAchievementDrawer
                  key={achievementDetail?.game_id ?? game.id}
                  detail={achievementDetail}
                  loading={loadingAchievements && userGame.achievement_count > 0}
                  onLibraryChanged={onLibraryChanged}
                  onMythicChange={(updated) => {
                    setAchievementDetail((prev) =>
                      prev
                        ? {
                            ...prev,
                            platforms: prev.platforms.map((p) =>
                              p.platform === "xbox"
                                ? {
                                    ...p,
                                    mythic_unlocked: updated.mythic_unlocked,
                                    mythic_manual: updated.mythic_manual,
                                    mythic_unlocked_at: updated.mythic_unlocked_at,
                                  }
                                : p,
                            ),
                          }
                        : prev,
                    )
                  }}
                />

                {(reversibleMerges.length > 0 || duplicatePlatformGroups.length > 0) && (
                  <div className="space-y-2.5 rounded-lg border border-bg-border/80 bg-bg-elevated/50 px-3 py-2">
                    {reversibleMerges.length > 0 && (
                      <div className="space-y-1.5">
                        {reversibleMerges.map((merge) => (
                          <div
                            key={merge.id}
                            className="flex flex-wrap items-center justify-between gap-2 text-xs"
                          >
                            <span className="text-text-secondary">
                              Merged with{" "}
                              <span className="font-medium text-text-primary">{merge.loser_name}</span>{" "}
                              <span className="text-text-muted">({formatLocalDate(merge.created_at)})</span>
                            </span>
                            <button
                              type="button"
                              onClick={() => void handleUndoMerge(merge)}
                              disabled={undoingMergeId === merge.id}
                              aria-label={`Undo merge with ${merge.loser_name}`}
                              className="inline-flex items-center gap-1 rounded border border-purple-500/40 bg-purple-500/10 px-2 py-0.5 text-2xs font-medium text-purple-300 hover:bg-purple-500/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-400 disabled:opacity-50 disabled:cursor-not-allowed"
                            >
                              {undoingMergeId === merge.id ? (
                                <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                              ) : (
                                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                              )}
                              Undo merge
                            </button>
                          </div>
                        ))}
                      </div>
                    )}
                    {duplicatePlatformGroups.length > 0 && (
                      <div>
                        <p className="text-2xs font-medium uppercase tracking-wide text-text-muted mb-1.5">
                          Split / Unlink duplicate platform IDs
                        </p>
                        <div className="space-y-1.5">
                          {duplicatePlatformGroups.map(([platform, refs]) => {
                            const label = platformConfig(platform)?.label ?? platform
                            return (
                              <div key={platform} className="flex flex-wrap items-center gap-1.5 text-xs">
                                <span className="text-text-secondary">{label}:</span>
                                {refs.map((ref) => (
                                  <span
                                    key={ref.id}
                                    className="inline-flex items-center gap-1 rounded border border-bg-border bg-bg-card px-2 py-0.5 text-text-secondary"
                                  >
                                    <code className="font-mono text-2xs text-text-primary">{ref.platform_game_id}</code>
                                    <button
                                      type="button"
                                      onClick={() => setPendingUnlinkRef(ref)}
                                      disabled={unlinkingRefId === ref.id}
                                      aria-label={`Unlink ${ref.platform_game_id}`}
                                      className="ml-0.5 rounded text-2xs text-warning-400 hover:text-warning-300 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-warning-400 disabled:opacity-50 disabled:cursor-not-allowed"
                                    >
                                      Unlink
                                    </button>
                                  </span>
                                ))}
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Always-visible quiet maintenance row — no hidden overflow menu */}
                <div className="border-t border-bg-border/70 pt-3">
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-text-muted">
                    <span className="font-medium text-text-secondary">Manage:</span>
                    {canMerge && (
                      <button
                        type="button"
                        onClick={() => setShowMergeDialog(true)}
                        className="rounded px-1.5 py-0.5 hover:text-text-primary hover:bg-bg-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
                      >
                        Merge duplicate
                      </button>
                    )}
                    {statusLocked && (
                      <button
                        type="button"
                        onClick={handleResetStatus}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:text-text-primary hover:bg-bg-elevated transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
                        title="Reset to auto-detected"
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        Reset to auto
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={toggleHidden}
                      disabled={saving}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:text-text-primary hover:bg-bg-elevated transition-colors disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
                      title={userGame.hidden ? "Show in library" : "Hide from library"}
                    >
                      {userGame.hidden ? <Eye className="h-3 w-3" aria-hidden="true" /> : <EyeOff className="h-3 w-3" aria-hidden="true" />}
                      {userGame.hidden ? "Unhide" : "Hide"}
                    </button>
                    {game.igdb_id && !showIgdbLinkInput && (
                      <button
                        type="button"
                        onClick={() => setShowIgdbLinkInput(true)}
                        className="rounded px-1.5 py-0.5 underline decoration-dotted hover:text-text-primary transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500"
                      >
                        Wrong match?
                      </button>
                    )}
                  </div>
                  {showIgdbLinkInput && (
                    <div className="mt-2 flex items-center gap-1.5">
                      <input
                        type="text"
                        value={igdbLinkInput}
                        onChange={(e) => setIgdbLinkInput(e.target.value)}
                        onKeyDown={(e) => e.key === "Enter" && handleManualIgdbMatch()}
                        placeholder="https://www.igdb.com/games/..."
                        aria-label="IGDB game URL"
                        className="flex-1 min-w-0 rounded border border-bg-border bg-bg-elevated px-2 py-1 text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-1 focus:ring-catalog-500"
                      />
                      <button
                        type="button"
                        onClick={handleManualIgdbMatch}
                        disabled={submittingIgdbLink || !igdbLinkInput.trim()}
                        className="shrink-0 text-xs text-catalog-400 hover:text-catalog-300 disabled:opacity-50 disabled:cursor-not-allowed focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-catalog-400 rounded"
                      >
                        {submittingIgdbLink ? "Matching…" : "Match"}
                      </button>
                      <button
                        type="button"
                        onClick={() => { setShowIgdbLinkInput(false); setIgdbLinkInput("") }}
                        className="shrink-0 text-xs text-text-muted hover:text-text-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500 rounded"
                      >
                        Cancel
                      </button>
                    </div>
                  )}
                </div>
              </TabsContent>

              <TabsContent value="about">
                {catalogContent}
              </TabsContent>

              <TabsContent value="review">
                <ReviewForm gameId={game.id} gameName={game.name} onHasReviewChange={setHasReview} />
              </TabsContent>
            </Tabs>
          ) : (
            catalogContent
          )}
        </div>
      </DialogContent>
    </Dialog>
    {userGame && inLibrary && libraryGames && onMerge && (
      <MergeGameDialog
        open={showMergeDialog}
        onOpenChange={setShowMergeDialog}
        currentGame={userGame}
        libraryGames={libraryGames}
        onMerged={(survivor, loserName) => {
          refreshMergeAndRefData(survivor.game.id)
          onMerge(survivor, loserName)
        }}
      />
    )}
    <ConfirmDialog
      open={pendingUnlinkRef !== null}
      onOpenChange={(next) => {
        if (!next) setPendingUnlinkRef(null)
      }}
      title="Unlink platform ID?"
      description={
        pendingUnlinkRef
          ? `Unlink "${pendingUnlinkRef.platform_game_id}" (${platformConfig(pendingUnlinkRef.platform)?.label ?? pendingUnlinkRef.platform}) from "${game.name}"? The next platform sync will recreate it as a separate card. This does not restore manual notes, ratings, or review text from before a merge.`
          : ""
      }
      confirmLabel="Unlink"
      onConfirm={confirmUnlinkRef}
    />
    <ConfirmDialog
      open={pendingRemoval !== null}
      onOpenChange={(next) => {
        if (!next) setPendingRemoval(null)
      }}
      title="Remove this copy?"
      description={
        pendingRemoval
          ? `Remove ${platformConfig(pendingRemoval.platform)?.label ?? pendingRemoval.platform} · ${pendingRemoval.format === "physical" ? "Physical" : "Digital"} from "${game.name}"? This can't be undone.`
          : ""
      }
      confirmLabel="Remove"
      destructive
      onConfirm={confirmRemoveSource}
    />
    </>
  )
}

function MetadataField({
  icon: Icon,
  label,
  className,
  children,
}: {
  icon: React.ElementType
  label: string
  className?: string
  children: React.ReactNode
}) {
  return (
    <div className={cn("min-w-0", className)}>
      <div className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-text-muted mb-1.5">
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        <span>{label}</span>
      </div>
      {children}
    </div>
  )
}

function StatBox({
  icon: Icon, label, value, color, loading = false,
}: {
  icon: React.ElementType
  label: string
  value: string
  color?: "green" | "warning"
  /** Details still loading: show a hidden shimmer instead of a misleading "—". */
  loading?: boolean
}) {
  return (
    <div className="rounded-lg bg-bg-elevated px-3 py-2">
      <div className="flex items-center gap-1.5 text-xs text-text-muted mb-1">
        <Icon className="h-3 w-3" />
        {label}
      </div>
      {loading ? (
        <Skeleton aria-hidden="true" className="h-5 w-12" />
      ) : (
        <span className={cn(
          "text-sm font-semibold",
          color === "green" ? "text-green-400" : color === "warning" ? "text-warning-400" : "text-text-primary"
        )}>
          {value}
        </span>
      )}
    </div>
  )
}
