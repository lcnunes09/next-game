import { describe, it, expect, vi } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { AnswerFeedback } from "@/components/chat/AnswerFeedback"

const game = { game_id: 7, name: "Hades", status: "played", hours: 10, steam_appid: null, header_image: null, igdb_cover_url: null }

describe("AnswerFeedback", () => {
  it("shows nothing when the answer was not saved", () => {
    const { container } = render(<AnswerFeedback turnId={undefined} onSend={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("sends a thumbs up once and confirms it", async () => {
    const onSend = vi.fn().mockResolvedValue(undefined)
    render(<AnswerFeedback turnId={5} onSend={onSend} />)
    await userEvent.click(screen.getByRole("button", { name: /good answer/i }))
    expect(onSend).toHaveBeenCalledWith({ turn_id: 5, rating: 1 })
    expect(await screen.findByText(/thanks/i)).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /good answer/i })).not.toBeInTheDocument()
  })

  it("sends a thumbs down", async () => {
    const onSend = vi.fn().mockResolvedValue(undefined)
    render(<AnswerFeedback turnId={5} onSend={onSend} />)
    await userEvent.click(screen.getByRole("button", { name: /poor answer/i }))
    expect(onSend).toHaveBeenCalledWith({ turn_id: 5, rating: -1 })
  })

  it("sends a correction with an optional game, and says it stays on this computer", async () => {
    const onSend = vi.fn().mockResolvedValue(undefined)
    render(<AnswerFeedback turnId={5} games={[game]} onSend={onSend} />)
    await userEvent.click(screen.getByRole("button", { name: /this is wrong/i }))
    expect(screen.getByText(/stays on this computer/i)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText(/what is wrong/i), "I own 4")
    await userEvent.selectOptions(screen.getByLabelText(/which game/i), "7")
    await userEvent.click(screen.getByRole("button", { name: /send note/i }))
    expect(onSend).toHaveBeenCalledWith({ turn_id: 5, rating: -1, correction: "I own 4", correction_game_id: 7 })
  })

  it("will not send an empty note", async () => {
    const onSend = vi.fn()
    render(<AnswerFeedback turnId={5} onSend={onSend} />)
    await userEvent.click(screen.getByRole("button", { name: /this is wrong/i }))
    expect(screen.getByRole("button", { name: /send note/i })).toBeDisabled()
  })

  it("lets the player try again when sending fails", async () => {
    const onSend = vi.fn().mockRejectedValueOnce(new Error("x")).mockResolvedValue(undefined)
    render(<AnswerFeedback turnId={5} onSend={onSend} />)
    await userEvent.click(screen.getByRole("button", { name: /good answer/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be saved/i)
    await userEvent.click(screen.getByRole("button", { name: /good answer/i }))
    await waitFor(() => expect(screen.getByText(/thanks/i)).toBeInTheDocument())
  })

  it("says so when learning has been turned off, instead of a generic error", async () => {
    const off = Object.assign(new Error("API error 409: {}"), { status: 409 })
    render(<AnswerFeedback turnId={5} onSend={vi.fn().mockRejectedValue(off)} />)
    await userEvent.click(screen.getByRole("button", { name: /good answer/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/turned off/i)
    expect(screen.queryByRole("button", { name: /good answer/i })).not.toBeInTheDocument()
  })
})
