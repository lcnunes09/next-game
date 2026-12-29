import { describe, it, expect, beforeEach } from "vitest"
import { loadVisibleStatuses, saveVisibleStatuses } from "@/lib/statuses"

describe("visible statuses persistence", () => {
  beforeEach(() => {
    localStorage.clear()
  })

  it("includes active by default when nothing is saved", () => {
    expect(loadVisibleStatuses()).toContain("active")
  })

  it("prepends active once for pre-existing saved lists that lack it", () => {
    localStorage.setItem("ng_visible_statuses", JSON.stringify(["backlog", "playing", "played"]))
    expect(loadVisibleStatuses()).toEqual(["active", "backlog", "playing", "played"])
  })

  it("respects explicitly hiding active after saveVisibleStatuses", () => {
    saveVisibleStatuses(["backlog", "playing", "played"])
    expect(loadVisibleStatuses()).toEqual(["backlog", "playing", "played"])
  })
})
