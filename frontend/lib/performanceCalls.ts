/**
 * Classification of recorded API calls for the Performance page.
 *
 * Kept free of React and the browser so it can be unit tested.
 */

/**
 * Endpoints where an HTTP 404 is a normal answer, not a fault. The review
 * form asks for the user's review of a game and the backend answers 404 when
 * none has been written yet; the form then simply starts in "create" mode.
 */
const EXPECTED_404_PATTERNS: RegExp[] = [/^reviews\/game\/\d+$/]

/** Drop the query string so patterns match the path only. */
function pathOf(label: string): string {
  return label.split("?")[0]
}

/** True when the call is a 404 from an endpoint where 404 means "nothing yet". */
export function isExpectedMiss(label: string, status: number | undefined): boolean {
  if (status !== 404) return false
  const path = pathOf(label)
  return EXPECTED_404_PATTERNS.some((p) => p.test(path))
}

/** A short, plain reason for a failed call, used in the Performance message. */
export function describeFailure(label: string, status: number | undefined): string {
  if (status === undefined || status === 0) return `${label} (no response, possibly timed out)`
  if (status === 404) return `${label} (404, the item or route was not found)`
  if (status >= 500) return `${label} (server error ${status})`
  if (status === 401 || status === 403) return `${label} (rejected with ${status}; check the API key or sign-in)`
  return `${label} (HTTP ${status})`
}

/** The advice that fits the kinds of failure seen, instead of one fixed tail. */
export function failureAdvice(statuses: (number | undefined)[]): string {
  const noResponse = statuses.some((s) => s === undefined || s === 0 || s >= 500)
  const rejected = statuses.some((s) => s === 401 || s === 403)
  const missing = statuses.some((s) => s === 404)
  const parts: string[] = []
  if (noResponse) parts.push("Check backend logs and ensure services are running.")
  if (rejected) parts.push("Check that the API key or sign-in is still valid.")
  if (missing) parts.push("A 404 means the backend does not know that item or route.")
  return parts.join(" ")
}
