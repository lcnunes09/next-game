/**
 * Unit tests for lib/detailsState.ts — the front-end twin of the backend's
 * game_details_state rule (backend/schemas.py).
 */
import { describe, it, expect } from "vitest"
import { settledDetailsState, liveDetailsState } from "@/lib/detailsState"
import type { Game } from "@/types"

const base = {
  genres: [] as string[],
  hltb_main: null,
  hltb_extra: null,
  hltb_completionist: null,
  hltb_coop: null,
  igdb_enriched_at: null as string | null,
  hltb_enriched_at: null as string | null,
} as unknown as Game

const done = { igdb_enriched_at: "2026-01-01T00:00:00", hltb_enriched_at: "2026-01-01T00:00:00" }

describe("settledDetailsState", () => {
  it("is pending until both lookups ran", () => {
    expect(settledDetailsState(base)).toBe("pending")
    expect(settledDetailsState({ ...base, igdb_enriched_at: done.igdb_enriched_at })).toBe("pending")
    expect(settledDetailsState({ ...base, hltb_enriched_at: done.hltb_enriched_at })).toBe("pending")
  })

  it("is ready when either lookup found something", () => {
    expect(settledDetailsState({ ...base, ...done, genres: ["RPG"] })).toBe("ready")
    expect(settledDetailsState({ ...base, ...done, hltb_coop: 12 })).toBe("ready")
  })

  it("is unavailable when both ran and neither found anything", () => {
    expect(settledDetailsState({ ...base, ...done })).toBe("unavailable")
  })

  it("treats a zero play-time as found, like the backend", () => {
    expect(settledDetailsState({ ...base, ...done, hltb_main: 0 })).toBe("ready")
  })
})

describe("liveDetailsState", () => {
  it("returns undefined for rows that carry no state (catalog)", () => {
    expect(liveDetailsState(undefined, base)).toBeUndefined()
  })

  it("keeps a settled state from the server", () => {
    expect(liveDetailsState("ready", base)).toBe("ready")
    expect(liveDetailsState("unavailable", base)).toBe("unavailable")
  })

  it("settles a pending row once the open modal's own lookup filled the game in", () => {
    expect(liveDetailsState("pending", base)).toBe("pending")
    expect(liveDetailsState("pending", { ...base, ...done, genres: ["RPG"] })).toBe("ready")
    expect(liveDetailsState("pending", { ...base, ...done })).toBe("unavailable")
  })
})
