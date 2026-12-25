/** Unit tests for IgdbSearchNotice: "nothing matched" and "search failed" must read differently. */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"
import { IgdbSearchNotice } from "@/components/IgdbSearchNotice"

describe("IgdbSearchNotice", () => {
  it("says nothing was found when IGDB answered with no matches", () => {
    render(<IgdbSearchNotice error={false} />)
    expect(screen.getByText("Nothing found on IGDB either")).toBeInTheDocument()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("says the search failed, as an alert, when the lookup itself failed", () => {
    render(<IgdbSearchNotice error />)
    expect(screen.getByRole("alert")).toHaveTextContent("Couldn't search IGDB just now")
    expect(screen.queryByText("Nothing found on IGDB either")).not.toBeInTheDocument()
  })
})
