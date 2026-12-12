/**
 * Environment for the local E2E/a11y gate.
 *
 * The gate runs its own app with throwaway secrets, so it needs no .env and no
 * real credential: the test cookie and the server only have to agree on one
 * random value.
 */
import { randomBytes } from "crypto"

/** Dedicated port, so the gate never talks to a Docker or dev server on :3000. */
export const E2E_PORT = 3100

/** Port 9 (discard) refuses connections, so nothing real is ever reached. */
const UNREACHABLE_BACKEND = "http://127.0.0.1:9"

const GENERATED_MARKER = "NG_E2E_ENV_GENERATED"

/**
 * Playwright re-evaluates its config in every worker; the marker keeps workers
 * on the secrets the main process generated. CI supplies its own server and
 * secrets, so it is left untouched.
 */
export function prepareE2eEnv(env: NodeJS.ProcessEnv, { ci }: { ci: boolean }): void {
  if (ci || env[GENERATED_MARKER] === "1") return

  const baseUrl = `http://localhost:${E2E_PORT}`
  env.AUTH_SECRET = randomBytes(32).toString("hex")
  env.API_SECRET_KEY = randomBytes(32).toString("hex")
  env.BASE_URL = baseUrl
  env.NEXTAUTH_URL = baseUrl
  env.BACKEND_URL = UNREACHABLE_BACKEND
  env[GENERATED_MARKER] = "1"
}
