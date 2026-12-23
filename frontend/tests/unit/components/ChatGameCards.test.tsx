import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { ChatGameCards } from "@/components/chat/ChatGameCards"
import type { ChatGameRef } from "@/types"

const game = (over: Partial<ChatGameRef> = {}): ChatGameRef => ({
  game_id: 1, name: "Hades", status: "played", hours: 42.5, steam_appid: 1145360, header_image: null, igdb_cover_url: null, ...over,
})

describe("ChatGameCards", () => {
  it("shows nothing when the answer names no game", () => {
    const { container } = render(<ChatGameCards games={[]} />)
    expect(container).toBeEmptyDOMElement()
    const { container: c2 } = render(<ChatGameCards games={undefined} />)
    expect(c2).toBeEmptyDOMElement()
  })

  it("shows each game with its status and hours", () => {
    render(<ChatGameCards games={[game(), game({ game_id: 2, name: "Stray", status: "backlog", hours: 0 })]} />)
    const list = screen.getByRole("list", { name: /games in this answer/i })
    expect(list).toBeInTheDocument()
    expect(screen.getAllByRole("listitem")).toHaveLength(2)
    expect(screen.getByText("Hades")).toBeInTheDocument()
    expect(screen.getByText("played")).toBeInTheDocument()
    expect(screen.getByText("42.5 h")).toBeInTheDocument()
    expect(screen.getByText("Stray")).toBeInTheDocument()
  })

  it("shows no more than five", () => {
    const many = Array.from({ length: 8 }, (_, i) => game({ game_id: i + 1, name: `Game ${i + 1}` }))
    render(<ChatGameCards games={many} />)
    expect(screen.getAllByRole("listitem")).toHaveLength(5)
  })
})
