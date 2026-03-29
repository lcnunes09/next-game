/**
 * Test-only: base URL for E2E and integration tests.
 * Single source of truth: BASE_URL in .env. No fallbacks.
 */
export function getBaseUrl(): string {
  const raw = process.env.BASE_URL?.trim()
  if (!raw || (!raw.startsWith("http://") && !raw.startsWith("https://"))) {
    throw new Error(
      "BASE_URL is required for tests. Set BASE_URL in .env."
    )
  }
  return raw.replace(/\/+$/, "")
}

/** Hostname for cookie domain (derived from BASE_URL). */
export function getCookieDomain(): string {
  return new URL(getBaseUrl()).hostname
}

/** Backend API URL. Required — set BACKEND_URL in .env. */
export function getBackendUrl(): string {
  const url = process.env.BACKEND_URL?.trim()
  if (!url || (!url.startsWith("http://") && !url.startsWith("https://"))) {
    throw new Error("BACKEND_URL is required for health tests. Set it in .env.")
  }
  return url.replace(/\/+$/, "")
}
