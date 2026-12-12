import { describe, it, expect, beforeEach, vi } from "vitest"
import type { SyncDetails, SyncSource, SyncStatus } from "@/lib/api"
import {
  ACCOUNTS_HREF,
  chipFor,
  detailsLineFor,
  errorCopyFor,
  isBusy,
  loadSourcesCollapsed,
  saveSourcesCollapsed,
  isExpanded,
  errorSignature,
  summaryFor,
  syncMilestone,
} from "@/lib/syncSources"

function source(overrides: Partial<SyncSource> = {}): SyncSource {
  return {
    platform: "steam", label: "Steam", linked: true, status: "synced", game_count: 940,
    last_sync_at: "2026-12-12T10:00:00Z", error_code: null, error_detail: null, action: null,
    ...overrides,
  }
}

function details(overrides: Partial<SyncDetails> = {}): SyncDetails {
  return {
    total_games: 940, details_done: 312, hltb_done: 300, state: "running",
    blocked_reason: null, last_progress_at: null, ...overrides,
  }
}

function status(sources: SyncSource[], d: SyncDetails = details({ state: "done", details_done: 940 })): SyncStatus {
  return { status: "complete", sources, details: d }
}

const NEVER_SHOWN = /igdb|howlongtobeat|hltb/i

describe("chipFor", () => {
  it.each([
    [{ status: "synced", game_count: 940 }, "Synced, 940 games", "check"],
    [{ status: "synced", game_count: 1 }, "Synced, 1 game", "check"],
    [{ status: "syncing", game_count: 470 }, "Syncing, 470 games so far", "spinner"],
    [{ status: "syncing", game_count: 0 }, "Syncing", "spinner"],
    [{ status: "needs_attention", game_count: 0 }, "Needs attention", "alert"],
    [{ status: "not_connected", game_count: 0, linked: false }, "Not connected", "dash"],
  ] as const)("%j says %s with the %s icon", (over, text, icon) => {
    const chip = chipFor(source(over))
    expect(chip.text).toBe(text)
    expect(chip.icon).toBe(icon)
    expect(chip.label).toBe("Steam")
    expect(chip.text).not.toMatch(NEVER_SHOWN)
  })

  it("only a not-connected chip links to the accounts page", () => {
    expect(chipFor(source({ status: "not_connected", linked: false })).href).toBe(ACCOUNTS_HREF)
    expect(chipFor(source()).href).toBeNull()
    expect(ACCOUNTS_HREF).toBe("/settings?tab=platforms")
  })
})

describe("errorCopyFor", () => {
  it("explains a private Steam profile with one retry step", () => {
    const copy = errorCopyFor(source({
      status: "needs_attention", error_code: "steam_profile_private", action: "retry",
    }))!
    expect(copy.title).toBe("Steam can't see your games.")
    expect(copy.body).toBe(
      'Your Steam profile\'s game details are set to private. Set "Game details" to Public in Steam, then try again.'
    )
    expect(copy.actionLabel).toBe("Try again")
    expect(copy.action).toBe("retry")
    expect(copy.helpHref).toMatch(/^https:\/\/steamcommunity\.com\//)
  })

  it("gives a missing Steam profile the same actionable treatment", () => {
    const copy = errorCopyFor(source({
      status: "needs_attention", error_code: "steam_profile_not_found", action: "retry",
    }))!
    expect(copy.title).toBe("Steam can't find your profile.")
    expect(copy.body).toBe("Make sure your Steam profile is set to public, then try again.")
    expect(copy.actionLabel).toBe("Try again")
    expect(copy.helpHref).toMatch(/^https:\/\/steamcommunity\.com\//)
  })

  it("asks to reconnect on an expired token", () => {
    const copy = errorCopyFor(source({
      platform: "xbox", label: "Xbox", status: "needs_attention", error_code: "token_expired", action: "reconnect",
    }))!
    expect(copy.title).toBe("Xbox needs you to sign in again.")
    expect(copy.body).toBe("Your other sources are fine. Reconnect Xbox to keep it up to date.")
    expect(copy.actionLabel).toBe("Reconnect Xbox")
    expect(copy.action).toBe("reconnect")
    expect(copy.helpHref).toBeNull()
  })

  it.each(["sync_failed", "not_synced_yet", "something_new"])("has plain copy for %s", (code) => {
    const copy = errorCopyFor(source({
      label: "PlayStation", platform: "playstation", status: "needs_attention", error_code: code,
      error_detail: "Traceback IGDB boom", action: "retry",
    }))!
    expect(copy.title).toContain("PlayStation")
    expect(copy.actionLabel).toBeTruthy()
    expect(`${copy.title} ${copy.body}`).not.toMatch(NEVER_SHOWN)
    expect(`${copy.title} ${copy.body}`).not.toContain("Traceback")
  })

  it("is null when nothing needs attention", () => {
    expect(errorCopyFor(source())).toBeNull()
  })
})

describe("detailsLineFor", () => {
  it("counts the library's own games", () => {
    const line = detailsLineFor(details())!
    expect(line.text).toBe("Loading game details: 312 of 940")
    expect(line.helper).toBe("You can keep browsing. This can take a while.")
    expect(line.percent).toBe(33)
  })

  it.each(["done", "idle"] as const)("disappears when %s", (state) => {
    expect(detailsLineFor(details({ state }))).toBeNull()
  })

  it("says it is paused, without naming a service, when blocked", () => {
    const line = detailsLineFor(details({ state: "blocked" }))!
    expect(line.text).not.toMatch(NEVER_SHOWN)
    expect(line.text).toMatch(/paused/i)
  })
})

describe("isBusy", () => {
  it("is true while any source syncs", () => {
    expect(isBusy(status([source({ status: "syncing" })]))).toBe(true)
  })
  it("is true while details load", () => {
    expect(isBusy(status([source()], details()))).toBe(true)
  })
  it("is false when everything is idle, failing or blocked", () => {
    expect(isBusy(status([source()]))).toBe(false)
    expect(isBusy(status([source({ status: "needs_attention" })]))).toBe(false)
    expect(isBusy(status([source()], details({ state: "blocked" })))).toBe(false)
  })
  it("is false without a status", () => {
    expect(isBusy(null)).toBe(false)
  })
})

describe("summaryFor", () => {
  it("reports all synced", () => {
    expect(summaryFor(status([source()]))).toBe("All sources synced")
  })
  it("reports syncing first", () => {
    expect(summaryFor(status([source({ status: "syncing" })]))).toBe("Syncing your library")
  })
  it("counts sources needing attention", () => {
    expect(summaryFor(status([source({ status: "needs_attention" })]))).toBe("1 source needs attention")
    expect(summaryFor(status([
      source({ status: "needs_attention" }), source({ platform: "xbox", status: "needs_attention" }),
    ]))).toBe("2 sources need attention")
  })
  it("shows details progress when only details are loading", () => {
    expect(summaryFor(status([source()], details()))).toBe("Loading game details: 312 of 940")
  })
  it("says nothing is synced when no source has games", () => {
    expect(summaryFor(status([source({ status: "not_connected", linked: false })]))).toBe("No sources synced yet")
  })
})

describe("collapse memory", () => {
  beforeEach(() => localStorage.clear())

  it("starts unset, then reads back what was saved", () => {
    expect(loadSourcesCollapsed()).toBeNull()
    saveSourcesCollapsed(true)
    expect(loadSourcesCollapsed()).toBe(true)
    saveSourcesCollapsed(false)
    expect(loadSourcesCollapsed()).toBe(false)
  })

  it("does not throw when storage refuses the write", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError")
    })
    expect(() => saveSourcesCollapsed(true)).not.toThrow()
    spy.mockRestore()
  })

  it("ignores a corrupt value", () => {
    localStorage.setItem("ng_sources_collapsed", "banana")
    expect(loadSourcesCollapsed()).toBeNull()
  })

  const failingStatus = status([source({ status: "needs_attention", error_code: "sync_failed" })])
  const syncingStatus = status([source({ status: "syncing" })])
  const okStatus = status([source()])

  it.each([
    ["nothing stored, ok", null, okStatus, true],
    ["nothing stored, syncing", null, syncingStatus, true],
    ["nothing stored, failing", null, failingStatus, true],
    ["stored expanded, failing", false, failingStatus, true],
    ["stored collapsed, ok", true, okStatus, false],
    ["stored collapsed, syncing", true, syncingStatus, false],
    ["stored collapsed, details loading", true, status([source()], details()), false],
    ["stored collapsed, needs attention", true, failingStatus, true],
  ])("%s", (_name, stored, s, expected) => {
    expect(isExpanded(stored, s, null)).toBe(expected)
  })

  it("stays collapsed for an error the owner already collapsed, until the errors change", () => {
    const acked = errorSignature(failingStatus)
    expect(acked).toBeTruthy()
    expect(isExpanded(true, failingStatus, acked)).toBe(false)
    const other = status([source({ status: "needs_attention", error_code: "steam_profile_private" })])
    expect(isExpanded(true, other, acked)).toBe(true)
  })

  it("has no error signature when nothing needs attention", () => {
    expect(errorSignature(okStatus)).toBeNull()
    expect(errorSignature(null)).toBeNull()
  })
})

describe("syncMilestone", () => {
  const idle = status([source()])
  const steamSyncing = status([source({ status: "syncing", game_count: 0 })], details({ state: "idle", total_games: 0 }))

  it("is silent on first load", () => {
    expect(syncMilestone(null, idle)).toBeNull()
  })

  it("announces a sync starting", () => {
    expect(syncMilestone(idle, steamSyncing)).toBe("Syncing your Steam library.")
  })

  it("announces a sync finishing, and that details follow", () => {
    const after = status([source()], details())
    expect(syncMilestone(steamSyncing, after)).toBe("Steam synced. 940 games. Loading game details.")
  })

  it("announces a failure with the next step", () => {
    const failed = status([source({ status: "needs_attention", error_code: "steam_profile_private", action: "retry" })])
    expect(syncMilestone(steamSyncing, failed)).toBe(
      "Steam can't see your games. Set your profile to public, then try again."
    )
  })

  it("announces everything being loaded", () => {
    expect(syncMilestone(status([source()], details()), idle)).toBe("Your library is ready. All details loaded.")
  })

  it("stays silent on count ticks", () => {
    const a = status([source()], details({ details_done: 312 }))
    const b = status([source()], details({ details_done: 340 }))
    expect(syncMilestone(a, b)).toBeNull()
  })

  it("stays silent when a failure is merely still there", () => {
    const failed = status([source({ status: "needs_attention", error_code: "sync_failed" })])
    expect(syncMilestone(failed, failed)).toBeNull()
  })
})
