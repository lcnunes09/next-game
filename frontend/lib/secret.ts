export function getAuthSecret(): Uint8Array {
  return new TextEncoder().encode(
    process.env.AUTH_SECRET || "fallback-dev-secret-change-in-prod"
  )
}
