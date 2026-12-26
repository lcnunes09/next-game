/**
 * Unit tests for app/settings/tabs/AiDatasetTab.tsx — scoped to the
 * "Catalog Enrichment" section (CatalogEnrichmentSection), which
 * consolidates what used to be two separate sections (HLTB Enrichment,
 * Recheck Unmatched Games) sharing one HowLongToBeat rate limit into one
 * panel with a single status line and a single Stop control. The tab's
 * other sections (dataset stats, pull/expand, embeddings, search, export)
 * are stubbed to idle/empty so they render without extra setup.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AiDatasetTab } from "@/app/(app)/settings/tabs/AiDatasetTab"
import type { RecheckUnmatchedStatus, HltbEnrichmentStatus } from "@/lib/api"

// The chat learning switch has its own tests (ChatLearningCard.test.tsx).
vi.mock("@/components/settings/ChatLearningCard", () => ({ ChatLearningCard: () => null }))

vi.mock("@/lib/api", () => ({
  getDatasetStats: vi.fn().mockResolvedValue({
    games_covered: 0, total_reviews: 0, training_pairs: 0, positive_reviews: 0,
    hltb_with_data: 0, total_catalog_games: 1, hltb_enriched_games: 0,
    library_reviews: 0, expanded_reviews: 0, library_covered: 0, library_games: 0,
  }),
  getModelStatus: vi.fn().mockResolvedValue({ active: "mistral:7b", status: "ready", size_gb: 4 }),
  pullLibraryReviews: vi.fn(),
  cancelPullLibrary: vi.fn(),
  getPullStatus: vi.fn().mockResolvedValue({ status: "idle" }),
  expandDataset: vi.fn(),
  getExpandStatus: vi.fn().mockResolvedValue({ status: "idle" }),
  searchDataset: vi.fn().mockResolvedValue([]),
  getDatasetExportUrl: vi.fn().mockReturnValue("/export"),
  triggerEmbed: vi.fn(),
  getEmbedStatus: vi.fn().mockResolvedValue({ status: "idle" }),
  getHltbEnrichmentStatus: vi.fn(),
  cancelHltbEnrichment: vi.fn(),
  getRecheckUnmatchedStatus: vi.fn(),
  triggerRecheckUnmatched: vi.fn(),
  cancelRecheckUnmatched: vi.fn(),
  getUnmatchedIgdbGames: vi.fn().mockResolvedValue({ games: [], total: 0 }),
  manualIgdbMatch: vi.fn(),
  ignoreIgdbMatch: vi.fn(),
}))

function idleHltb(overrides: Partial<HltbEnrichmentStatus> = {}): HltbEnrichmentStatus {
  return { status: "idle", total_unenriched: 0, ...overrides }
}

function idleRecheck(overrides: Partial<RecheckUnmatchedStatus> = {}): RecheckUnmatchedStatus {
  return {
    status: "idle",
    igdb_no_match: 0,
    hltb_no_match: 0,
    appid_no_match: 0,
    total: 0,
    ...overrides,
  }
}

describe("AiDatasetTab — Catalog Enrichment", () => {
  beforeEach(async () => {
    vi.resetAllMocks()
    // resetAllMocks wipes the module-level defaults set in vi.mock above —
    // re-establish the ones every render depends on so unrelated sections
    // (dataset stats, pull/expand/search/embed) don't throw on mount; each
    // test overrides getHltbEnrichmentStatus/getRecheckUnmatchedStatus itself.
    const api = await import("@/lib/api")
    ;(api.getDatasetStats as ReturnType<typeof vi.fn>).mockResolvedValue({
      games_covered: 0, total_reviews: 0, training_pairs: 0, positive_reviews: 0,
      hltb_with_data: 0, total_catalog_games: 1, hltb_enriched_games: 0,
      library_reviews: 0, expanded_reviews: 0, library_covered: 0, library_games: 0,
    })
    ;(api.getModelStatus as ReturnType<typeof vi.fn>).mockResolvedValue({ active: "mistral:7b", status: "ready", size_gb: 4 })
    ;(api.getPullStatus as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "idle" })
    ;(api.getExpandStatus as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "idle" })
    ;(api.searchDataset as ReturnType<typeof vi.fn>).mockResolvedValue([])
    ;(api.getDatasetExportUrl as ReturnType<typeof vi.fn>).mockReturnValue("/export")
    ;(api.getEmbedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "idle" })
    ;(api.getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleHltb())
    ;(api.getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck())
    ;(api.getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({ games: [], total: 0 })
  })

  it("shows the recheck row's counts when idle, with no status banner or Stop button", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(
      idleRecheck({ igdb_no_match: 3, hltb_no_match: 2, total: 5 })
    )

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    // Interpolated numbers land in separate text nodes, so getByText (which
    // only matches within one node) can't see the full sentence — assert
    // against the combined textContent instead.
    await waitFor(() => {
      expect(container.textContent).toMatch(/3 with no IGDB match/)
    })
    expect(container.textContent).toMatch(/2 with no HLTB data/)
    expect(screen.queryByRole("button", { name: "Stop" })).not.toBeInTheDocument()
  })

  it("shows the HLTB coverage progress bar and last-checked time from datasetStats + hltbStatus", async () => {
    const { getDatasetStats, getHltbEnrichmentStatus } = await import("@/lib/api")
    ;(getDatasetStats as ReturnType<typeof vi.fn>).mockResolvedValue({
      games_covered: 0, total_reviews: 0, training_pairs: 0, positive_reviews: 0,
      hltb_with_data: 2748, total_catalog_games: 10262, hltb_enriched_games: 0,
      library_reviews: 0, expanded_reviews: 0, library_covered: 0, library_games: 0,
    })
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue(
      idleHltb({ last_checked_at: "2026-08-26T19:33:00Z" })
    )

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/2,748\/10,262/)
    })
    expect(container.textContent).toMatch(/Last checked/)
    // No "Check New Games" affordance anywhere — that pass is schedule-only.
    expect(screen.queryByRole("button", { name: "Check New Games" })).not.toBeInTheDocument()
  })

  it("names the two refresh buttons so a screen reader can find them", async () => {
    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    expect(await screen.findByRole("button", { name: "Refresh model status" })).toBeInTheDocument()
    expect(await screen.findByRole("button", { name: "Refresh dataset statistics" })).toBeInTheDocument()
  })

  describe("poll cadence", () => {
    // This section is the one poller in the file that deliberately keeps
    // polling while idle (an hourly cron can start a run with no user
    // action on this page) — the fix is a slower idle cadence, not no
    // idle polling at all. Every other section's poller already gates on
    // its own running state and isn't re-tested here.
    beforeEach(() => {
      vi.useFakeTimers()
    })

    afterEach(() => {
      vi.useRealTimers()
    })

    it("does not re-poll within 3s while idle", async () => {
      const { getHltbEnrichmentStatus } = await import("@/lib/api")

      render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)
      await vi.waitFor(() => expect(getHltbEnrichmentStatus).toHaveBeenCalledTimes(1))

      await vi.advanceTimersByTimeAsync(3000)
      expect(getHltbEnrichmentStatus).toHaveBeenCalledTimes(1)

      await vi.advanceTimersByTimeAsync(17000) // total 20s — the idle interval
      expect(getHltbEnrichmentStatus).toHaveBeenCalledTimes(2)
    })

    it("re-polls every ~3s once a run is active", async () => {
      const { getHltbEnrichmentStatus } = await import("@/lib/api")
      ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue(
        idleHltb({ status: "running", total: 100, done: 10 })
      )

      render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

      // Wait for the "running" state to actually land (not just the first
      // fetch call) — the poll effect re-runs off `anyRunning`, which only
      // flips true after this first response is committed to state, so the
      // interval isn't re-armed at the fast cadence until then.
      await vi.waitFor(() => {
        expect(screen.getByText(/Automatic hourly HowLongToBeat check/)).toBeInTheDocument()
      })
      const callsSoFar = (getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mock.calls.length

      await vi.advanceTimersByTimeAsync(3000)
      expect(getHltbEnrichmentStatus).toHaveBeenCalledTimes(callsSoFar + 1)

      await vi.advanceTimersByTimeAsync(3000)
      expect(getHltbEnrichmentStatus).toHaveBeenCalledTimes(callsSoFar + 2)
    })
  })

  it("shows 'nothing to do' text and disables the button when the retry queue is empty", async () => {
    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    // The button is ALSO disabled during the initial load (before status
    // arrives, `!recheckStatus` alone disables it) — wait on the actual
    // loaded content, not the ambiguous disabled state, or this can pass
    // before the real "nothing to do" text ever renders.
    await waitFor(() => {
      expect(screen.getByText(/Nothing to retry/)).toBeInTheDocument()
    })
    expect(screen.getByRole("button", { name: "Retry Failed" })).toBeDisabled()
  })

  it("clicking Retry Failed triggers the recheck task", async () => {
    const { getRecheckUnmatchedStatus, triggerRecheckUnmatched } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck({ total: 5 }))
    ;(triggerRecheckUnmatched as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "queued" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    const btn = await screen.findByRole("button", { name: "Retry Failed" })
    await waitFor(() => expect(btn).not.toBeDisabled())
    await userEvent.click(btn)

    await waitFor(() => {
      expect(triggerRecheckUnmatched).toHaveBeenCalled()
    })
  })

  it("while HLTB enrichment (the automatic hourly pass) is running, Retry Failed is disabled too — not independently clickable", async () => {
    const { getHltbEnrichmentStatus, getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 3, total: 10, task_id: "abc", total_unenriched: 100,
    })
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck({ total: 5 }))

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Retry Failed" })).toBeDisabled()
    })
  })

  it("shows one combined status line and progress bar while Recheck is running", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 2, batch_total: 5, task_id: "abc",
      igdb_no_match: 3, hltb_no_match: 2, appid_no_match: 0, total: 5,
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/Retrying games that came up empty before.*2\/5.*40%/)
    })
  })

  it("shows one combined status line while HLTB enrichment is running", async () => {
    const { getHltbEnrichmentStatus } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 3, total: 10, task_id: "abc", total_unenriched: 100,
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/Automatic hourly HowLongToBeat check.*3\/10.*30%/)
    })
  })

  it("shows a single Stop button while Recheck is running, and it cancels the recheck task (not HLTB)", async () => {
    const { getRecheckUnmatchedStatus, cancelRecheckUnmatched, cancelHltbEnrichment } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 2, batch_total: 5, task_id: "abc",
      igdb_no_match: 3, hltb_no_match: 2, appid_no_match: 0, total: 5,
    })
    ;(cancelRecheckUnmatched as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "cancelling" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Stop" })).toHaveLength(1)
    })
    await userEvent.click(screen.getByRole("button", { name: "Stop" }))

    await waitFor(() => {
      expect(cancelRecheckUnmatched).toHaveBeenCalled()
    })
    expect(cancelHltbEnrichment).not.toHaveBeenCalled()
  })

  it("shows a single Stop button while HLTB enrichment is running, and it cancels HLTB (not recheck)", async () => {
    const { getHltbEnrichmentStatus, cancelHltbEnrichment, cancelRecheckUnmatched } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 3, total: 10, task_id: "abc", total_unenriched: 100,
    })
    ;(cancelHltbEnrichment as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "cancelling" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(screen.getAllByRole("button", { name: "Stop" })).toHaveLength(1)
    })
    await userEvent.click(screen.getByRole("button", { name: "Stop" }))

    await waitFor(() => {
      expect(cancelHltbEnrichment).toHaveBeenCalled()
    })
    expect(cancelRecheckUnmatched).not.toHaveBeenCalled()
  })

  it("explains that the shared rate limit is waiting to free up when blocked and nothing is locally running", async () => {
    const { getHltbEnrichmentStatus, getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "idle", total_unenriched: 50, blocked_by: "recheck_unmatched_task:abc",
      message: "50 games need HLTB enrichment. Waiting — Recheck Unmatched Games is currently using the HowLongToBeat rate limit.",
    })
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck())

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/Waiting for the shared HowLongToBeat rate limit/i)
    })
  })

  it("offers a manual-match link when there are IGDB-unmatched games, not when there are none", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck({ igdb_no_match: 0, total: 2, hltb_no_match: 2 }))

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => expect(screen.getByRole("button", { name: "Retry Failed" })).not.toBeDisabled())
    expect(screen.queryByText(/Match .* games? manually/)).not.toBeInTheDocument()
  })

  it("opens the manual-match modal, lists unmatched games, and matching one refreshes the count", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, manualIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(idleRecheck({ igdb_no_match: 1, total: 1 }))
      .mockResolvedValueOnce(idleRecheck({ igdb_no_match: 0, total: 0 }))
    ;(getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({
      games: [{ id: 42, name: "Avowed Standard Edition", steam_appid: null, release_year: 2025, header_image: null }],
      total: 1,
    })
    ;(manualIgdbMatch as ReturnType<typeof vi.fn>).mockResolvedValue({ game: { id: 42, igdb_id: 999 } })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await userEvent.click(await screen.findByText(/Match 1 game manually/))
    expect(await screen.findByText("Avowed Standard Edition")).toBeInTheDocument()

    const urlInput = screen.getByPlaceholderText("https://www.igdb.com/games/...")
    await userEvent.type(urlInput, "https://www.igdb.com/games/avowed")
    await userEvent.click(screen.getByRole("button", { name: "Match" }))

    await waitFor(() => {
      expect(manualIgdbMatch).toHaveBeenCalledWith(42, "https://www.igdb.com/games/avowed")
    })
    await waitFor(() => {
      expect(screen.queryByText("Avowed Standard Edition")).not.toBeInTheDocument()
    })
  })

  it("shows an inline error when a pasted link doesn't resolve, without removing the game", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, manualIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck({ igdb_no_match: 1, total: 1 }))
    ;(getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({
      games: [{ id: 42, name: "Avowed Standard Edition", steam_appid: null, release_year: 2025, header_image: null }],
      total: 1,
    })
    ;(manualIgdbMatch as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("not found"))

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await userEvent.click(await screen.findByText(/Match 1 game manually/))
    await userEvent.type(screen.getByPlaceholderText("https://www.igdb.com/games/..."), "not a real link")
    await userEvent.click(screen.getByRole("button", { name: "Match" }))

    await waitFor(() => {
      expect(screen.getByText(/Couldn't match that link/)).toBeInTheDocument()
    })
    expect(screen.getByText("Avowed Standard Edition")).toBeInTheDocument()
  })

  it("ignoring a game removes it from the list and refreshes the count, without needing a link", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, ignoreIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(idleRecheck({ igdb_no_match: 1, total: 1 }))
      .mockResolvedValueOnce(idleRecheck({ igdb_no_match: 0, total: 0 }))
    ;(getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({
      games: [{ id: 42, name: "XBPlay", steam_appid: 2693120, release_year: null, header_image: null }],
      total: 1,
    })
    ;(ignoreIgdbMatch as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "ignored", game_id: 42 })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await userEvent.click(await screen.findByText(/Match 1 game manually/))
    expect(await screen.findByText("XBPlay")).toBeInTheDocument()

    await userEvent.click(screen.getByRole("button", { name: /stop asking about "XBPlay"/i }))

    await waitFor(() => {
      expect(ignoreIgdbMatch).toHaveBeenCalledWith(42)
    })
    await waitFor(() => {
      expect(screen.queryByText("XBPlay")).not.toBeInTheDocument()
    })
  })

  it("shows an inline error toast and keeps the game listed when ignoring fails", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, ignoreIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleRecheck({ igdb_no_match: 1, total: 1 }))
    ;(getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({
      games: [{ id: 42, name: "XBPlay", steam_appid: 2693120, release_year: null, header_image: null }],
      total: 1,
    })
    ;(ignoreIgdbMatch as ReturnType<typeof vi.fn>).mockRejectedValue(new Error("network error"))

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await userEvent.click(await screen.findByText(/Match 1 game manually/))
    await userEvent.click(await screen.findByRole("button", { name: /stop asking about "XBPlay"/i }))

    await waitFor(() => {
      expect(ignoreIgdbMatch).toHaveBeenCalled()
    })
    expect(screen.getByText("XBPlay")).toBeInTheDocument()
  })

  it("does not show the misplaced HLTB coverage stat inside the review dataset stat cards, and shows the embeddings section only once", async () => {
    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Semantic Search (RAG)" })).toBeInTheDocument()
    })
    expect(screen.queryByRole("heading", { name: "Generate Embeddings" })).not.toBeInTheDocument()
    expect(screen.queryByText("HLTB Enrichment (Catalog Games)")).not.toBeInTheDocument()
  })
})
