import { describe, it, expect, beforeEach, vi } from "vitest"
import type { SyncDetails, SyncSource, SyncStatus } from "@/lib/api"
import {
  ACCOUNTS_HREF,
  chipFor,
  emptySyncNote,
  SWITCH_NO_PLAY_DATA_NOTE,
  detailsLineFor,
  errorCopyFor,
  isBusy,
  syncTakesOverPage,
  loadSourcesHidden,
  saveSourcesHidden,
  isCardVisible,
  isQuiet,
  attentionDotFor,
  ageText,
  isOutdated,
  errorSignature,
  syncMilestone,
  readyNoticeFor,
  loadReadyNoticeDismissed,
  saveReadyNoticeDismissed,
} from "@/lib/syncSources"

const NOW = Date.parse("2026-12-12T12:00:00Z")
const DAY = 24 * 3_600_000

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
    [{ status: "synced", game_count: 940 }, "940 games · 2h ago", "check"],
    [{ status: "synced", game_count: 1 }, "1 game · 2h ago", "check"],
    [{ status: "synced", game_count: 5, last_sync_at: null }, "5 games", "check"],
    [{ status: "syncing", game_count: 470 }, "Syncing, 470 games so far", "spinner"],
    [{ status: "syncing", game_count: 0 }, "Syncing", "spinner"],
    [{ status: "needs_attention", game_count: 0 }, "Needs attention", "alert"],
    [{ status: "not_connected", game_count: 0, linked: false }, "Not connected", "dash"],
  ] as const)("%j says %s with the %s icon", (over, text, icon) => {
    const chip = chipFor(source(over), NOW)
    expect(chip.text).toBe(text)
    expect(chip.icon).toBe(icon)
    expect(chip.label).toBe("Steam")
    expect(chip.text).not.toMatch(NEVER_SHOWN)
  })

  it("marks an outdated source with a clock, its age and the word Outdated", () => {
    const chip = chipFor(source({ last_sync_at: new Date(NOW - 3 * DAY).toISOString() }), NOW)
    expect(chip).toMatchObject({ text: "940 games · 3d ago · Outdated", icon: "clock", outdated: true })
  })

  it("only a not-connected chip links to the accounts page", () => {
    expect(chipFor(source({ status: "not_connected", linked: false }), NOW).href).toBe(ACCOUNTS_HREF)
    expect(chipFor(source(), NOW).href).toBeNull()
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

  it("says details are waiting, without naming a service or sounding like a failure, when blocked", () => {
    const line = detailsLineFor(details({ state: "blocked" }))!
    expect(line.text).not.toMatch(NEVER_SHOWN)
    expect(line.text).toBe("Some game details are still waiting. They fill in on their own.")
    expect(line.text).not.toMatch(/paused|failed|error/i)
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

describe("hidden memory", () => {
  beforeEach(() => localStorage.clear())

  it("starts unset, then reads back what was saved", () => {
    expect(loadSourcesHidden()).toBeNull()
    saveSourcesHidden(true)
    expect(loadSourcesHidden()).toBe(true)
    saveSourcesHidden(false)
    expect(loadSourcesHidden()).toBe(false)
  })

  it("does not throw when storage refuses the write", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("quota", "QuotaExceededError")
    })
    expect(() => saveSourcesHidden(true)).not.toThrow()
    spy.mockRestore()
  })

  it("ignores a corrupt value", () => {
    localStorage.setItem("ng_sources_hidden", "banana")
    expect(loadSourcesHidden()).toBeNull()
  })

  const failingStatus = status([source({ status: "needs_attention", error_code: "sync_failed" })])
  const syncingStatus = status([source({ status: "syncing" })])
  const okStatus = status([source()])

  const idleStatus = status([source({ status: "not_connected", linked: false })])

  it.each([
    ["nothing stored, quiet: hidden", null, okStatus, false],
    ["nothing stored, nothing synced yet: shown", null, idleStatus, true],
    ["nothing stored, syncing: shown", null, syncingStatus, true],
    ["nothing stored, details loading: shown", null, status([source()], details()), true],
    ["nothing stored, failing: shown", null, failingStatus, true],
    ["stored shown, quiet: shown", false, okStatus, true],
    ["stored hidden, quiet: hidden", true, okStatus, false],
    ["stored hidden, syncing: hidden", true, syncingStatus, false],
    ["stored hidden, details loading: hidden", true, status([source()], details()), false],
    ["stored hidden, needs attention: shown", true, failingStatus, true],
  ])("%s", (_name, stored, s, expected) => {
    expect(isCardVisible(stored, s, NOW, null)).toBe(expected)
  })

  it("stays hidden for an error the owner already hid, until the errors change", () => {
    const acked = errorSignature(failingStatus)
    expect(acked).toBeTruthy()
    expect(isCardVisible(true, failingStatus, NOW, acked)).toBe(false)
    const other = status([source({ status: "needs_attention", error_code: "steam_profile_private" })])
    expect(isCardVisible(true, other, NOW, acked)).toBe(true)
  })

  it("is quiet only once something synced and nothing moves or fails", () => {
    expect(isQuiet(okStatus, NOW)).toBe(true)
    expect(isQuiet(idleStatus, NOW)).toBe(false)
    expect(isQuiet(syncingStatus, NOW)).toBe(false)
    expect(isQuiet(failingStatus, NOW)).toBe(false)
    expect(isQuiet(null, NOW)).toBe(false)
  })

  const staleSteam = status([source({ last_sync_at: new Date(NOW - 3 * DAY).toISOString() })])

  it("is not quiet and shows the card by default when a source is outdated", () => {
    expect(isQuiet(staleSteam, NOW)).toBe(false)
    expect(isCardVisible(null, staleSteam, NOW)).toBe(true)
  })

  it("does not force the card open for an outdated source when the owner hid it", () => {
    expect(isCardVisible(true, staleSteam, NOW)).toBe(false)
  })

  it("has an amber dot for outdated sources, and red wins over amber", () => {
    expect(attentionDotFor(staleSteam, NOW)).toEqual({ level: "warning", reason: "1 source outdated" })
    const both = status([
      source({ last_sync_at: new Date(NOW - 3 * DAY).toISOString() }),
      source({ platform: "xbox", status: "needs_attention" }),
    ])
    expect(attentionDotFor(both, NOW)?.level).toBe("danger")
    const two = status([
      source({ last_sync_at: new Date(NOW - 3 * DAY).toISOString() }),
      source({ platform: "xbox", last_sync_at: new Date(NOW - 15 * DAY).toISOString() }),
    ])
    expect(attentionDotFor(two, NOW)?.reason).toBe("2 sources outdated")
  })

  it("has no attention dot when nothing fails", () => {
    expect(attentionDotFor(okStatus, NOW)).toBeNull()
    expect(attentionDotFor(null, NOW)).toBeNull()
  })

  it("has a danger dot that counts failing sources", () => {
    expect(attentionDotFor(failingStatus, NOW)).toEqual({ level: "danger", reason: "1 source needs attention" })
    const two = status([source({ status: "needs_attention" }), source({ platform: "xbox", status: "needs_attention" })])
    expect(attentionDotFor(two, NOW)?.reason).toBe("2 sources need attention")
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

describe("freshness", () => {
  it.each([
    [30_000, "just now"],
    [5 * 60_000, "5m ago"],
    [7 * 3_600_000, "7h ago"],
    [3 * DAY, "3d ago"],
  ])("says how old %d ms is", (age, text) => {
    expect(ageText(new Date(NOW - age).toISOString(), NOW)).toBe(text)
  })

  it("has no age without a usable time", () => {
    expect(ageText(null, NOW)).toBeNull()
    expect(ageText("not a date", NOW)).toBeNull()
  })

  it.each([
    ["steam", 2 * DAY - 1000, false],
    ["steam", 2 * DAY + 1000, true],
    ["xbox", 13 * DAY, false],
    ["xbox", 14 * DAY + 1000, true],
    ["playstation", 14 * DAY + 1000, true],
    ["switch", 3 * DAY, false],
  ])("%s synced %d ms ago is outdated: %s", (platform, age, expected) => {
    const s = source({ platform, last_sync_at: new Date(NOW - age).toISOString() })
    expect(isOutdated(s, NOW)).toBe(expected)
  })

  it("never calls a source outdated unless it is synced with a time", () => {
    const old = new Date(NOW - 30 * DAY).toISOString()
    expect(isOutdated(source({ status: "syncing", last_sync_at: old }), NOW)).toBe(false)
    expect(isOutdated(source({ status: "needs_attention", last_sync_at: old }), NOW)).toBe(false)
    expect(isOutdated(source({ last_sync_at: null }), NOW)).toBe(false)
    expect(isOutdated(source({ last_sync_at: "garbage" }), NOW)).toBe(false)
  })
})

describe("readyNoticeFor", () => {
  it("names each synced source's games and says details are still loading", () => {
    const s = status(
      [source(), source({ platform: "xbox", label: "Xbox", game_count: 212 })],
      details({ state: "running" })
    )
    expect(readyNoticeFor(s)).toEqual({
      title: "Your library is ready.",
      body: "940 games from Steam and 212 from Xbox. Game details are still loading. You can keep browsing.",
    })
  })

  it("says all details are loaded once they are", () => {
    expect(readyNoticeFor(status([source()]))).toEqual({
      title: "Your library is ready.",
      body: "940 games from Steam. All game details are loaded.",
    })
  })

  it("treats paused details as still loading", () => {
    expect(readyNoticeFor(status([source()], details({ state: "blocked" })))?.body).toContain("still loading")
  })

  it("lists three sources with commas", () => {
    const s = status([
      source({ game_count: 1 }),
      source({ platform: "xbox", label: "Xbox", game_count: 2 }),
      source({ platform: "playstation", label: "PlayStation", game_count: 3 }),
    ])
    expect(readyNoticeFor(s)?.body).toMatch(/^1 game from Steam, 2 from Xbox and 3 from PlayStation\./)
  })

  it.each([
    ["no status", null],
    ["nothing synced yet", status([source({ status: "not_connected", linked: false, game_count: 0 })])],
    ["a source still syncing", status([source(), source({ platform: "xbox", label: "Xbox", status: "syncing" })])],
    ["a synced source with no games", status([source({ game_count: 0 })])],
  ])("is null with %s", (_name, s) => {
    expect(readyNoticeFor(s)).toBeNull()
  })

  it("never names the details providers", () => {
    const text = JSON.stringify([readyNoticeFor(status([source()])), readyNoticeFor(status([source()], details()))])
    expect(text).not.toMatch(/IGDB|HowLongToBeat/)
  })
})

describe("ready notice memory", () => {
  beforeEach(() => localStorage.clear())

  it("is not dismissed by default", () => {
    expect(loadReadyNoticeDismissed()).toBe(false)
  })

  it("remembers a dismissal", () => {
    saveReadyNoticeDismissed()
    expect(loadReadyNoticeDismissed()).toBe(true)
  })

  it("survives a storage that throws", () => {
    const spy = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("quota") })
    expect(() => saveReadyNoticeDismissed()).not.toThrow()
    spy.mockRestore()
  })
})

describe("isCardVisible with the ready notice up", () => {
  const ok = status([source()])

  it("keeps a quiet card shown until the notice is dismissed", () => {
    expect(isCardVisible(null, ok, NOW, null, true)).toBe(true)
    expect(isCardVisible(null, ok, NOW, null, false)).toBe(false)
  })

  it("lets a remembered hide win", () => {
    expect(isCardVisible(true, ok, NOW, null, true)).toBe(false)
  })
})

describe("syncTakesOverPage", () => {
  it("lets the progress screen replace an empty library", () => {
    expect(syncTakesOverPage(0)).toBe(true)
  })

  it("keeps games already loaded on screen during a sync", () => {
    expect(syncTakesOverPage(1)).toBe(false)
    expect(syncTakesOverPage(260)).toBe(false)
  })
})

describe("emptySyncNote", () => {
  it("explains a Switch that synced with no games", () => {
    expect(emptySyncNote("switch", 0, true)).toBe(SWITCH_NO_PLAY_DATA_NOTE)
    expect(SWITCH_NO_PLAY_DATA_NOTE).toBe(
      "Nintendo usually only reports games played after your console was paired. Play something, wait about a day, then sync again."
    )
  })

  it.each([
    ["a Switch that already has games", "switch", 3, true],
    ["a Switch that never synced", "switch", 0, false],
    ["another store with no games", "xbox", 0, true],
  ] as const)("says nothing for %s", (_name, platform, count, synced) => {
    expect(emptySyncNote(platform, count, synced)).toBeNull()
  })
})

describe("chipFor on a Switch with no games", () => {
  const sw = (over: Partial<SyncSource> = {}) =>
    source({ platform: "switch", label: "Nintendo Switch", game_count: 0, ...over })

  it("replaces the bare 0 games with a plain word and carries the note", () => {
    const chip = chipFor(sw(), NOW)
    expect(chip.text).toBe("No games yet · 2h ago")
    expect(chip.text).not.toMatch(/0 games/)
    expect(chip.note).toBe(SWITCH_NO_PLAY_DATA_NOTE)
    expect(chip.icon).toBe("dash")
  })

  it("keeps the normal count and no note once games exist", () => {
    const chip = chipFor(sw({ game_count: 4 }), NOW)
    expect(chip.text).toBe("4 games · 2h ago")
    expect(chip.note).toBeNull()
  })

  it("gives no note to other chips", () => {
    expect(chipFor(source({ platform: "xbox", label: "Xbox", game_count: 0 }), NOW).note).toBeNull()
    expect(chipFor(sw({ status: "needs_attention" }), NOW).note).toBeNull()
  })
})
