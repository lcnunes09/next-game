const MIN_AUTH_SECRET_LENGTH = 32
const MIN_API_SECRET_KEY_LENGTH = 32

function missingAuthSecretMessage(): string {
  return (
    "AUTH_SECRET must be set to at least 32 characters. " +
    "Copy .env.example to .env and run: openssl rand -hex 32"
  )
}

function missingApiSecretMessage(): string {
  return (
    "API_SECRET_KEY must be set to at least 32 characters (shared with FastAPI). " +
    "Copy .env.example to .env and run: openssl rand -hex 32"
  )
}

/** JWT signing secret for the Next.js auth proxy and session routes — never use a fallback. */
export function getAuthSecret(): Uint8Array {
  const secret = process.env.AUTH_SECRET?.trim()
  if (!secret || secret.length < MIN_AUTH_SECRET_LENGTH) {
    throw new Error(missingAuthSecretMessage())
  }
  return new TextEncoder().encode(secret)
}

/** Bearer token for server-side calls to FastAPI (proxy, Steam callback sync, etc.). */
export function getApiSecretKey(): string {
  const key = process.env.API_SECRET_KEY?.trim()
  if (!key || key.length < MIN_API_SECRET_KEY_LENGTH) {
    throw new Error(missingApiSecretMessage())
  }
  return key
}
