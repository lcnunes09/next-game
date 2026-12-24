import { describe, expect, it } from "vitest"
import { ApiError } from "@/lib/api"
import { NINTENDO_LINK_FALLBACK, nintendoLinkErrorMessage } from "@/lib/nintendoLink"

const apiError = (status: number, body: string) => new ApiError(status, `API error ${status}: ${body}`)

describe("nintendoLinkErrorMessage", () => {
  it("shows the specific reason the server gave", () => {
    const err = apiError(400, JSON.stringify({ detail: "That's the address of the Nintendo sign-in page." }))
    expect(nintendoLinkErrorMessage(err)).toBe("That's the address of the Nintendo sign-in page.")
  })

  it("shows the server's reason when the encryption key is missing", () => {
    const err = apiError(503, JSON.stringify({ detail: "The token encryption key is missing." }))
    expect(nintendoLinkErrorMessage(err)).toBe("The token encryption key is missing.")
  })

  it("falls back for a server error without a readable reason", () => {
    expect(nintendoLinkErrorMessage(apiError(500, "Internal Server Error"))).toBe(NINTENDO_LINK_FALLBACK)
  })

  it("falls back for a validation error shaped as a list", () => {
    expect(nintendoLinkErrorMessage(apiError(400, JSON.stringify({ detail: [{ msg: "x" }] })))).toBe(NINTENDO_LINK_FALLBACK)
  })

  it("falls back for errors that are not API errors", () => {
    expect(nintendoLinkErrorMessage(new TypeError("Failed to fetch"))).toBe(NINTENDO_LINK_FALLBACK)
  })
})
