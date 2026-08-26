/**
 * Unit tests for app/settings/tabs/AiDatasetTab.tsx — scoped to the
 * "Recheck Unmatched Games" section (RecheckUnmatchedSection), the newest
 * addition. The tab's other sections (dataset stats, pull/expand, HLTB
 * enrichment, embeddings, search, export) are stubbed to idle/empty so
 * they render without extra setup.
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AiDatasetTab } from "@/app/settings/tabs/AiDatasetTab"
import type { RecheckUnmatchedStatus } from "@/lib/api"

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
  getHltbEnrichmentStatus: vi.fn().mockResolvedValue({ status: "complete", total_unenriched: 0 }),
  triggerHltbEnrichment: vi.fn(),
  cancelHltbEnrichment: vi.fn(),
  getRecheckUnmatchedStatus: vi.fn(),
  triggerRecheckUnmatched: vi.fn(),
  cancelRecheckUnmatched: vi.fn(),
  getUnmatchedIgdbGames: vi.fn().mockResolvedValue({ games: [], total: 0 }),
  manualIgdbMatch: vi.fn(),
}))

function idleStatus(overrides: Partial<RecheckUnmatchedStatus> = {}): RecheckUnmatchedStatus {
  return {
    status: "idle",
    igdb_no_match: 3,
    hltb_no_match: 2,
    appid_no_match: 0,
    total: 5,
    ...overrides,
  }
}

describe("AiDatasetTab — HLTB Enrichment", () => {
  beforeEach(async () => {
    vi.resetAllMocks()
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
    ;(api.getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "complete", igdb_no_match: 0, hltb_no_match: 0, appid_no_match: 0, total: 0,
    })
  })

  it("shows the unenriched count when idle", async () => {
    const { getHltbEnrichmentStatus } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "idle", total_unenriched: 7,
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/7 games need HLTB enrichment/)
    })
  })

  it("clicking Enrich HLTB triggers the task", async () => {
    const { getHltbEnrichmentStatus, triggerHltbEnrichment } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "idle", total_unenriched: 3,
    })
    ;(triggerHltbEnrichment as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "queued" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => expect(screen.getByRole("button", { name: /Enrich HLTB/ })).not.toBeDisabled())
    await userEvent.click(screen.getByRole("button", { name: /Enrich HLTB/ }))

    await waitFor(() => {
      expect(triggerHltbEnrichment).toHaveBeenCalled()
    })
  })

  it("shows a Stop button while running, and clicking it cancels the task", async () => {
    const { getHltbEnrichmentStatus, cancelHltbEnrichment } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 3, total: 10, task_id: "abc", total_unenriched: 100,
    })
    ;(cancelHltbEnrichment as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "cancelling" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    const stopButton = await screen.findByRole("button", { name: "Stop" })
    await userEvent.click(stopButton)

    await waitFor(() => {
      expect(cancelHltbEnrichment).toHaveBeenCalled()
    })
  })

  it("explains that Recheck Unmatched is using the shared rate limit when blocked", async () => {
    const { getHltbEnrichmentStatus } = await import("@/lib/api")
    ;(getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "idle", total_unenriched: 50, blocked_by: "recheck_unmatched_task:abc",
      message: "50 games need HLTB enrichment. Waiting — Recheck Unmatched Games is currently using the HowLongToBeat rate limit.",
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/waiting on Recheck Unmatched Games/i)
    })
    // No "click Enrich HLTB to start" prompt while it's actually blocked, not just waiting
    expect(container.textContent).not.toMatch(/Click Enrich HLTB to start/i)
  })
})

describe("AiDatasetTab — Recheck Unmatched Games", () => {
  beforeEach(async () => {
    vi.resetAllMocks()
    // resetAllMocks wipes the module-level defaults set in vi.mock above —
    // re-establish the ones every render depends on so unrelated sections
    // (dataset stats, HLTB, pull/expand/search/embed) don't throw on
    // mount; each test overrides getRecheckUnmatchedStatus itself.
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
    ;(api.getHltbEnrichmentStatus as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "complete", total_unenriched: 0 })
    ;(api.getUnmatchedIgdbGames as ReturnType<typeof vi.fn>).mockResolvedValue({ games: [], total: 0 })
  })

  it("shows the breakdown of no-match counts when idle with games to recheck", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleStatus())

    // Interpolated numbers land in separate text nodes, so getByText (which
    // only matches within one node) can't see the full sentence — assert
    // against the combined textContent instead.
    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/3 with no IGDB match/)
    })
    expect(container.textContent).toMatch(/2 with no HLTB data/)
  })

  it("disables the button and shows nothing-to-recheck when complete", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "complete", igdb_no_match: 0, hltb_no_match: 0, appid_no_match: 0, total: 0,
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/Nothing to recheck/)
    })
    expect(screen.getByRole("button", { name: /Recheck Unmatched/ })).toBeDisabled()
  })

  it("clicking Recheck Unmatched triggers the task and refreshes status", async () => {
    const { getRecheckUnmatchedStatus, triggerRecheckUnmatched } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(idleStatus())
      .mockResolvedValueOnce({ status: "running", done: 0, batch_total: 5, task_id: "abc", igdb_no_match: 3, hltb_no_match: 2, appid_no_match: 0, total: 5 })
    ;(triggerRecheckUnmatched as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "queued" })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => expect(screen.getByRole("button", { name: /Recheck Unmatched/ })).not.toBeDisabled())
    await userEvent.click(screen.getByRole("button", { name: /Recheck Unmatched/ }))

    await waitFor(() => {
      expect(triggerRecheckUnmatched).toHaveBeenCalled()
    })
    // Interpolated numbers land in separate text nodes ("Rechecking ", "0",
    // "/", "5", " games…") — getByText only matches within one node, so
    // assert against the combined textContent instead.
    await waitFor(() => {
      expect(container.textContent).toMatch(/Rechecking 0\/5 games/)
    })
  })

  it("shows progress while running", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 2, batch_total: 5, task_id: "abc",
      igdb_no_match: 3, hltb_no_match: 2, appid_no_match: 0, total: 5,
    })

    const { container } = render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => {
      expect(container.textContent).toMatch(/Rechecking 2\/5 games \(40%\)/)
    })
    expect(screen.getByRole("button", { name: /Rechecking/ })).toBeDisabled()
  })

  it("shows a Stop button while running, and clicking it cancels the task", async () => {
    const { getRecheckUnmatchedStatus, cancelRecheckUnmatched } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue({
      status: "running", done: 2, batch_total: 5, task_id: "abc",
      igdb_no_match: 3, hltb_no_match: 2, appid_no_match: 0, total: 5,
    })
    ;(cancelRecheckUnmatched as ReturnType<typeof vi.fn>).mockResolvedValue({ status: "cancelling" })

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    const stopButton = await screen.findByRole("button", { name: "Stop" })
    await userEvent.click(stopButton)

    await waitFor(() => {
      expect(cancelRecheckUnmatched).toHaveBeenCalled()
    })
  })

  it("offers a manual-match link when there are IGDB-unmatched games, not when there are none", async () => {
    const { getRecheckUnmatchedStatus } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleStatus({ igdb_no_match: 0 }))

    render(<AiDatasetTab session={{ steamId: "1", name: "Test", avatar: "" }} />)

    await waitFor(() => expect(screen.getByRole("button", { name: /Recheck Unmatched/ })).not.toBeDisabled())
    expect(screen.queryByText(/Match .* games? manually/)).not.toBeInTheDocument()
  })

  it("opens the manual-match modal, lists unmatched games, and matching one refreshes the count", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, manualIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>)
      .mockResolvedValueOnce(idleStatus({ igdb_no_match: 1 }))
      .mockResolvedValueOnce(idleStatus({ igdb_no_match: 0, total: 4 }))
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
    await waitFor(() => {
      expect(getRecheckUnmatchedStatus).toHaveBeenCalledTimes(2)
    })
  })

  it("shows an inline error when a pasted link doesn't resolve, without removing the game", async () => {
    const { getRecheckUnmatchedStatus, getUnmatchedIgdbGames, manualIgdbMatch } = await import("@/lib/api")
    ;(getRecheckUnmatchedStatus as ReturnType<typeof vi.fn>).mockResolvedValue(idleStatus({ igdb_no_match: 1 }))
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
})
