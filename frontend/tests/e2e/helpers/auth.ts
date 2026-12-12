/**
 * E2E authentication helpers.
 *
 * Since the app uses Steam OpenID (can't automate real Steam login),
 * we bypass authentication by:
 * 1. Generating a real JWT with the test AUTH_SECRET
 * 2. Setting it as the ng_session cookie before navigating
 *
 * AUTH_SECRET and BASE_URL are prepared by playwright.config.ts (tests/helpers/e2e-env.ts).
 */
import { BrowserContext, Page } from "@playwright/test"
import { SignJWT } from "jose"
import { getCookieDomain } from "../../helpers/base-url"

function getAuthSecret(): string {
  const secret = process.env.AUTH_SECRET
  if (!secret) {
    throw new Error("AUTH_SECRET is required for E2E. It is prepared by playwright.config.ts.")
  }
  return secret
}

export interface TestSession {
  steamId: string
  name: string
  avatar: string
}

export async function createTestJWT(session: TestSession): Promise<string> {
  const secret = new TextEncoder().encode(getAuthSecret())
  return new SignJWT(session as unknown as Record<string, unknown>)
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime("1h")
    .sign(secret)
}

export async function loginAsTestUser(
  context: BrowserContext,
  session: TestSession = {
    steamId: "76561198000000001",
    name: "E2E TestPlayer",
    avatar: "",
  }
): Promise<void> {
  const token = await createTestJWT(session)
  await context.addCookies([
    {
      name: "ng_session",
      value: token,
      domain: getCookieDomain(),
      path: "/",
      httpOnly: true,
      secure: false,
      sameSite: "Lax",
    },
  ])
}

export async function logout(context: BrowserContext): Promise<void> {
  await context.clearCookies()
}

/**
 * Navigate to a page as an authenticated user.
 * Sets the session cookie first, then navigates.
 */
export async function goToAsUser(page: Page, context: BrowserContext, path: string): Promise<void> {
  await loginAsTestUser(context)
  await page.goto(path)
}
