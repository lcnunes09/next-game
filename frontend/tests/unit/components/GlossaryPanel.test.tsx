import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { GlossaryPanel } from "@/components/chat/GlossaryPanel"

const entry = (over = {}) => ({ id: 1, phrase: "binned", kind: "status", target_label: "abandoned", state: "ok", ...over })

describe("GlossaryPanel", () => {
  it("explains an empty glossary", () => {
    render(<GlossaryPanel enabled entries={[]} onDelete={vi.fn()} />)
    expect(screen.getByText(/nothing saved yet/i)).toBeInTheDocument()
  })

  it("lists each entry with what it means", () => {
    render(<GlossaryPanel enabled entries={[entry(), entry({ id: 2, phrase: "ds3", kind: "game", target_label: "Dark Souls III" })]} onDelete={vi.fn()} />)
    expect(screen.getByText("binned")).toBeInTheDocument()
    expect(screen.getByText(/abandoned/)).toBeInTheDocument()
    expect(screen.getByText("Dark Souls III")).toBeInTheDocument()
  })

  it("marks an entry that no longer matches the library", () => {
    render(<GlossaryPanel enabled entries={[entry({ state: "no_longer_matches" })]} onDelete={vi.fn()} />)
    expect(screen.getByText(/no longer matches/i)).toBeInTheDocument()
    expect(screen.getByText(/no longer matches/i)).toHaveClass("text-warning-400")
  })

  it("deletes an entry by its id", async () => {
    const onDelete = vi.fn().mockResolvedValue(undefined)
    render(<GlossaryPanel enabled entries={[entry()]} onDelete={onDelete} />)
    await userEvent.click(screen.getByRole("button", { name: /remove binned/i }))
    expect(onDelete).toHaveBeenCalledWith(1)
  })

  it("says nothing is used or saved while learning is off", () => {
    render(<GlossaryPanel enabled={false} entries={[entry()]} onDelete={vi.fn()} />)
    expect(screen.getByText(/turned off/i)).toBeInTheDocument()
  })
})
