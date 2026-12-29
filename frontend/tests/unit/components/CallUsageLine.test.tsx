/**
 * Unit tests for components/CallUsageLine.tsx: the Settings line that shows today's
 * outbound calls per service (specs/platform-call-safety.md, Phase 7).
 */
import { describe, it, expect, vi, beforeEach } from "vitest"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { CallUsageLine, usageState } from "@/components/CallUsageLine"
import * as api from "@/lib/api"
import type { CallUsage, CallUsageRow } from "@/lib/api"

vi.mock("@/lib/api")

function row(overrides: Partial<CallUsageRow> = {}): CallUsageRow {
  return {
    service: "xbox", label: "Xbox", calls_today: 3, day_cap: 600, state: "ok", paused_until: null,
    ...overrides,
  }
}

function usage(rows: CallUsageRow[]): CallUsage {
  return { day: "2026-12-29", services: rows }
}

describe("CallUsageLine", () => {
  beforeEach(() => vi.clearAllMocks())

  it("says every service is within its limits when none is slowed or resting", async () => {
    vi.mocked(api.getCallUsage).mockResolvedValue(usage([row(), row({ service: "psn", label: "PlayStation" })]))

    render(<CallUsageLine />)

    expect(await screen.findByText(/All services are within today's limits/)).toBeInTheDocument()
  })

  it("lists each service with its count against its daily cap", async () => {
    vi.mocked(api.getCallUsage).mockResolvedValue(usage([row({ calls_today: 42 })]))

    render(<CallUsageLine />)
    await userEvent.click(await screen.findByText(/Platform calls today/))

    expect(screen.getByText("Xbox")).toBeInTheDocument()
    expect(screen.getByText(/42 of 600/)).toBeInTheDocument()
  })

  it("names a service that is slowed or resting in the summary", async () => {
    vi.mocked(api.getCallUsage).mockResolvedValue(usage([
      row({ state: "slowed", calls_today: 500 }),
      row({ service: "igdb", label: "IGDB", state: "paused", paused_until: "2026-12-29T13:00:00+00:00" }),
    ]))

    render(<CallUsageLine />)

    const summary = await screen.findByText(/Platform calls today:/)
    expect(summary.textContent).toContain("Xbox: slowed down")
    expect(summary.textContent).toContain("IGDB: resting until 13:00 UTC")
  })

  it("shows a question mark, never zero, when a count cannot be read", async () => {
    vi.mocked(api.getCallUsage).mockResolvedValue(usage([row({ calls_today: null, state: "unknown" })]))

    render(<CallUsageLine />)
    await userEvent.click(await screen.findByText(/Platform calls today/))

    expect(screen.getByText(/\? · count unavailable/)).toBeInTheDocument()
    expect(screen.queryByText(/0 of 600/)).not.toBeInTheDocument()
  })

  it("shows nothing when the usage cannot be loaded", async () => {
    vi.mocked(api.getCallUsage).mockRejectedValue(new Error("down"))

    const { container } = render(<CallUsageLine />)

    await waitFor(() => expect(api.getCallUsage).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it("shows nothing when the answer has no services", async () => {
    vi.mocked(api.getCallUsage).mockResolvedValue(undefined as unknown as CallUsage)

    const { container } = render(<CallUsageLine />)

    await waitFor(() => expect(api.getCallUsage).toHaveBeenCalled())
    expect(container).toBeEmptyDOMElement()
  })

  it("says resting without a time when the end is unknown", () => {
    expect(usageState(row({ state: "paused", paused_until: null }))).toBe("resting")
  })
})
