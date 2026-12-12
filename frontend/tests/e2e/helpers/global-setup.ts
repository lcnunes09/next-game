import "../../../playwright-env.cjs"

/**
 * Playwright global setup — runs once before the test suite starts.
 *
 * Creates `e2e-auth-state.json` containing a valid ng_session JWT so every
 * browser context starts pre-authenticated without each test having to set
 * the cookie individually.
 *
 * AUTH_SECRET and BASE_URL are prepared by playwright.config.ts (tests/helpers/e2e-env.ts).
 */
import * as fs from "fs"
import * as path from "path"
import type { FullConfig } from "@playwright/test"
import { createTestJWT } from "./auth"
import { getBaseUrl, getCookieDomain } from "../../helpers/base-url"
import { warmUpRoutes } from "../../helpers/e2e-warmup"

/** Steam ID used by tests. When E2E_ENABLED=1, must match seeded user (76561198000000000). */
const E2E_STEAM_ID = process.env.E2E_ENABLED === "1" ? "76561198000000000" : "76561198000000001"

export default async function globalSetup(_config: FullConfig): Promise<void> {
  void _config
  const token = await createTestJWT({
    steamId: E2E_STEAM_ID,
    name: "E2E TestPlayer",
    avatar: "",
  })

  const storageState = {
    cookies: [
      {
        name: "ng_session",
        value: token,
        domain: getCookieDomain(),
        path: "/",
        httpOnly: true,
        secure: false,
        sameSite: "Lax" as const,
        // Expires in 1 hour from now
        expires: Math.floor(Date.now() / 1000) + 3600,
      },
    ],
    origins: [],
  }

  const outPath = path.resolve(process.cwd(), "e2e-auth-state.json")
  fs.writeFileSync(outPath, JSON.stringify(storageState, null, 2))

  await warmUpRoutes(getBaseUrl(), token)
}
