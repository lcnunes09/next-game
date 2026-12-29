import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, waitFor, act } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { NotebookExportCard } from "@/components/settings/NotebookExportCard"

vi.mock("@/lib/api", () => ({
  getNotebookExportStatus: vi.fn(),
  startNotebookExport: vi.fn(),
  downloadNotebookExport: vi.fn(),
}))

import {
  getNotebookExportStatus,
  startNotebookExport,
  downloadNotebookExport,
} from "@/lib/api"

describe("NotebookExportCard", () => {
  beforeEach(() => {
    vi.resetAllMocks()
    vi.mocked(getNotebookExportStatus).mockResolvedValue({
      status: "idle",
      progress: 0,
      step: "",
    })
    Object.defineProperty(URL, "createObjectURL", {
      writable: true,
      value: vi.fn().mockReturnValue("blob:mock-url"),
    })
    Object.defineProperty(URL, "revokeObjectURL", {
      writable: true,
      value: vi.fn(),
    })
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it("renders idle state with export button and privacy note", async () => {
    render(<NotebookExportCard />)
    expect(await screen.findByRole("button", { name: /export for notebooklm/i })).toBeInTheDocument()
    expect(screen.getByText(/no api keys, oauth tokens/i)).toBeInTheDocument()
  })

  it("shows live progress bar while running and completes with summary and download", async () => {
    vi.mocked(startNotebookExport).mockResolvedValue({
      status: "running",
      progress: 20,
      step: "Building project overview",
    })
    vi.mocked(getNotebookExportStatus)
      .mockResolvedValueOnce({ status: "idle", progress: 0, step: "" })
      .mockResolvedValueOnce({
        status: "running",
        progress: 65,
        step: "Analyzing taste profile",
      })
      .mockResolvedValueOnce({
        status: "done",
        progress: 100,
        step: "Export ready",
        summary: {
          generated_at: "2026-12-29T12:00:00Z",
          total_bytes: 20480,
          part_count: 1,
          files: [{ filename: "next-game-notebook-export.md", size_bytes: 20480 }],
          game_count: 42,
          wishlist_count: 5,
          review_count: 3,
          note_count: 7,
          recommendation_count: 10,
          feedback_count: 4,
          chat_session_count: 2,
          chat_message_count: 12,
        },
      })
    vi.mocked(downloadNotebookExport).mockResolvedValue({
      generated_at: "2026-12-29T12:00:00Z",
      total_bytes: 20480,
      part_count: 1,
      files: [{ filename: "next-game-notebook-export.md", content: "# Export", size_bytes: 20480 }],
    })

    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    render(<NotebookExportCard />)
    await userEvent.click(await screen.findByRole("button", { name: /export for notebooklm/i }))

    expect(await screen.findByRole("progressbar", { name: /notebooklm export progress/i })).toBeInTheDocument()
    expect(screen.getByText(/building project overview/i)).toBeInTheDocument()

    await waitFor(
      () => {
        expect(screen.getByText(/42 games, 3 reviews, 7 notes, 2 chat threads/i)).toBeInTheDocument()
      },
      { timeout: 3000 }
    )

    expect(screen.getByRole("button", { name: /download next-game-notebook-export\.md/i })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /regenerate export/i })).toBeInTheDocument()
    expect(clickSpy).toHaveBeenCalledTimes(1)
    clickSpy.mockRestore()
  })

  it("shows individual part download buttons for multi-part exports", async () => {
    vi.mocked(getNotebookExportStatus).mockResolvedValue({
      status: "done",
      progress: 100,
      step: "Export ready",
      summary: {
        generated_at: "2026-12-29T12:00:00Z",
        total_bytes: 900000,
        part_count: 2,
        files: [
          { filename: "next-game-notebook-export-part1.md", size_bytes: 480000 },
          { filename: "next-game-notebook-export-part2.md", size_bytes: 420000 },
        ],
        game_count: 200,
        wishlist_count: 10,
        review_count: 20,
        note_count: 30,
        recommendation_count: 20,
        feedback_count: 15,
        chat_session_count: 10,
        chat_message_count: 150,
      },
    })
    vi.mocked(downloadNotebookExport).mockResolvedValue({
      generated_at: "2026-12-29T12:00:00Z",
      total_bytes: 900000,
      part_count: 2,
      files: [
        { filename: "next-game-notebook-export-part1.md", content: "# Part 1", size_bytes: 480000 },
        { filename: "next-game-notebook-export-part2.md", content: "# Part 2", size_bytes: 420000 },
      ],
    })
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})

    render(<NotebookExportCard />)
    const downloadAll = await screen.findByRole("button", { name: /download all 2 parts/i })
    expect(screen.getByRole("button", { name: /part1\.md/i })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /part2\.md/i })).toBeInTheDocument()

    await userEvent.click(downloadAll)
    await waitFor(() => expect(clickSpy).toHaveBeenCalledTimes(2))
    clickSpy.mockRestore()
  })

  it("resumes showing progress when an export is already running on mount", async () => {
    vi.mocked(getNotebookExportStatus).mockResolvedValue({
      status: "running",
      progress: 55,
      step: "Exporting library games (100/180)",
    })

    render(<NotebookExportCard />)
    expect(await screen.findByText(/100\/180/)).toBeInTheDocument()
    expect(screen.getByText("55%")).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /exporting\.\.\./i })).toBeDisabled()
  })

  it("displays an alert when starting the export fails", async () => {
    vi.mocked(startNotebookExport).mockRejectedValue(new Error("boom"))

    render(<NotebookExportCard />)
    await act(async () => {
      await userEvent.click(await screen.findByRole("button", { name: /export for notebooklm/i }))
    })

    expect(await screen.findByRole("alert")).toHaveTextContent(/could not start the export/i)
  })
})
