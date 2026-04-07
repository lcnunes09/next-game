import "../../../playwright-env.cjs"

/**
 * Playwright global setup — runs once before the test suite starts.
 *
 * Creates `e2e-auth-state.json` containing a valid ng_session JWT so every
 * browser context starts pre-authenticated without each test having to set
 * the cookie individually.
 *
 * AUTH_SECRET must match the running dev server. It is loaded from the
 * root .env by playwright.config.ts before this file is imported.
 */
import * as fs from "fs"
import * as path from "path"
import type { FullConfig } from "@playwright/test"
import { createTestJWT } from "./auth"

export default async function globalSetup(_config: FullConfig): Promise<void> {
  void _config
  const token = await createTestJWT({
    steamId: "76561198000000001",
    name: "E2E TestPlayer",
    avatar: "",
  })

  const storageState = {
    cookies: [
      {
        name: "ng_session",
        value: token,
        domain: "localhost",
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
}
