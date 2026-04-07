"use strict"
/**
 * Preloaded via NODE_OPTIONS=--require before the Playwright CLI runs.
 * Fixes NO_COLOR + FORCE_COLOR both set (npm/terminals/CI) before any worker spawns.
 */
if (process.env.NO_COLOR && process.env.FORCE_COLOR) {
  delete process.env.FORCE_COLOR
}
