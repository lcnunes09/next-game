import { describe, expect, it } from "vitest"
import { ApiError } from "@/lib/api"
import {
  NINTENDO_LINK_FALLBACK,
  NINTENDO_LINK_NETWORK,
  NINTENDO_LINK_SERVER,
  NINTENDO_LINK_SIGNED_OUT,
  nintendoLinkErrorMessage,
} from "@/lib/nintendoLink"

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

  it("shows the server's reason for any error status, not only 400 and 503", () => {
    const err = apiError(502, JSON.stringify({ detail: "Something went wrong on our side." }))
    expect(nintendoLinkErrorMessage(err)).toBe("Something went wrong on our side.")
  })

  it("says the app hit a problem (not that the link was wrong) for a bare server error", () => {
    expect(nintendoLinkErrorMessage(apiError(500, "Internal Server Error"))).toBe(NINTENDO_LINK_SERVER)
    expect(NINTENDO_LINK_SERVER).not.toMatch(/right-click/i)
  })

  it("says to sign in again when the app session has ended", () => {
    const err = apiError(401, JSON.stringify({ detail: "Unauthorized" }))
    expect(nintendoLinkErrorMessage(err)).toBe(NINTENDO_LINK_SIGNED_OUT)
  })

  it("says the app could not be reached when the request itself failed", () => {
    expect(nintendoLinkErrorMessage(new TypeError("Failed to fetch"))).toBe(NINTENDO_LINK_NETWORK)
  })

  it("falls back for a validation error shaped as a list", () => {
    expect(nintendoLinkErrorMessage(apiError(400, JSON.stringify({ detail: [{ msg: "x" }] })))).toBe(NINTENDO_LINK_FALLBACK)
  })

  it("does not call every TypeError a network problem", () => {
    expect(nintendoLinkErrorMessage(new TypeError("Cannot read properties of undefined"))).toBe(NINTENDO_LINK_FALLBACK)
  })

  it("treats an unreadable 200 reply as an app problem", () => {
    expect(nintendoLinkErrorMessage(new Error("Failed to parse JSON response from /api/x"))).toBe(NINTENDO_LINK_SERVER)
  })

  it("falls back for anything else", () => {
    expect(nintendoLinkErrorMessage("boom")).toBe(NINTENDO_LINK_FALLBACK)
  })
})
