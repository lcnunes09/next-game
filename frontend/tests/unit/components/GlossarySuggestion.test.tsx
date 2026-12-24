import { describe, it, expect, vi } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { GlossarySuggestion } from "@/components/chat/GlossarySuggestion"

const options = { genres: ["card battler", "roguelike"], statuses: ["played", "abandoned"], platforms: ["xbox", "steam"] }
const game = { game_id: 7, name: "Hades", status: "played", hours: 10, steam_appid: null, header_image: null, igdb_cover_url: null }

function setup(over = {}) {
  const props = { word: "deckbuilder", games: [], loadOptions: vi.fn().mockResolvedValue(options), onSave: vi.fn().mockResolvedValue(undefined), ...over }
  render(<GlossarySuggestion {...props} />)
  return props
}

describe("GlossarySuggestion", () => {
  it("shows nothing without an unrecognised word", () => {
    const { container } = render(<GlossarySuggestion word={undefined} games={[]} loadOptions={vi.fn()} onSave={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("asks first and saves nothing until the player confirms", async () => {
    const props = setup()
    expect(screen.getByText(/didn.t recognise/i)).toHaveTextContent("deckbuilder")
    expect(props.onSave).not.toHaveBeenCalled()
    expect(props.loadOptions).not.toHaveBeenCalled()
  })

  it("saves a genre the player picks, with the words they used", async () => {
    const props = setup()
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/means/i), "card battler")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(props.onSave).toHaveBeenCalledWith({ phrase: "deckbuilder", kind: "genre", target: "card battler" })
    expect(await screen.findByText(/remembered/i)).toBeInTheDocument()
  })

  it("can map the word to a status or a platform", async () => {
    const props = setup()
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/kind/i), "status")
    await userEvent.selectOptions(screen.getByLabelText(/means/i), "abandoned")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(props.onSave).toHaveBeenCalledWith({ phrase: "deckbuilder", kind: "status", target: "abandoned" })
  })

  it("offers a nickname only for a game the answer named", async () => {
    const props = setup({ games: [game] })
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/kind/i), "game")
    await userEvent.selectOptions(screen.getByLabelText(/means/i), "7")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(props.onSave).toHaveBeenCalledWith({ phrase: "deckbuilder", kind: "game", game_id: 7 })
  })

  it("has no game choice when the answer named no game", async () => {
    setup()
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    const kind = await screen.findByLabelText(/kind/i)
    expect(Array.from((kind as HTMLSelectElement).options).map((o) => o.value)).not.toContain("game")
  })

  it("shows the reason when the entry is refused", async () => {
    const refused = Object.assign(new Error('API error 409: {"detail":{"code":"built_in","message":"The chat already means something by that word, so it cannot be changed."}}'), { status: 409 })
    setup({ onSave: vi.fn().mockRejectedValue(refused) })
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/means/i), "roguelike")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/already means something/i)
  })

  it("can be dismissed", async () => {
    setup()
    await userEvent.click(screen.getByRole("button", { name: /no thanks/i }))
    await waitFor(() => expect(screen.queryByText(/didn.t recognise/i)).not.toBeInTheDocument())
  })

  it("moves focus to the first field when the form opens", async () => {
    setup()
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await waitFor(() => expect(screen.getByLabelText(/kind/i)).toHaveFocus())
  })

  it("announces the saved word in a status region and tells the page it is done", async () => {
    const onDone = vi.fn()
    setup({ onDone })
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    await userEvent.selectOptions(await screen.findByLabelText(/means/i), "card battler")
    await userEvent.click(screen.getByRole("button", { name: /^save$/i }))
    expect(await screen.findByRole("status")).toHaveTextContent(/remembered/i)
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it("tells the page when the player says no thanks", async () => {
    const onDone = vi.fn()
    setup({ onDone })
    await userEvent.click(screen.getByRole("button", { name: /no thanks/i }))
    expect(onDone).toHaveBeenCalledTimes(1)
  })

  it("offers a retry when the choices could not be loaded", async () => {
    const loadOptions = vi.fn().mockRejectedValueOnce(new Error("down")).mockResolvedValue(options)
    setup({ loadOptions })
    await userEvent.click(screen.getByRole("button", { name: /remember/i }))
    expect(await screen.findByRole("alert")).toHaveTextContent(/could not be loaded/i)
    expect(screen.getByRole("alert")).toHaveClass("text-danger-400")
    await userEvent.click(screen.getByRole("button", { name: /try again/i }))
    expect(await screen.findByLabelText(/means/i)).toBeInTheDocument()
  })
})
