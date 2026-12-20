import { cookies } from "next/headers"
import { jwtVerify, SignJWT } from "jose"
import { getAuthSecret } from "@/lib/secret"

export interface Session {
  steamId: string
  name: string
  avatar: string
}

export async function getSession(): Promise<Session | null> {
  const cookieStore = await cookies()
  const token = cookieStore.get("ng_session")?.value
  if (!token) return null

  try {
    const { payload } = await jwtVerify(token, getAuthSecret())
    return payload as unknown as Session
  } catch {
    return null
  }
}

export async function createSessionToken(session: Session): Promise<string> {
  return new SignJWT(session as unknown as Record<string, unknown>)
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime("7d")
    .sign(getAuthSecret())
}

/**
 * Whether the session cookie should carry the Secure flag.
 *
 * Follows the scheme of the public URL (NEXTAUTH_URL) so that the cookie is
 * Secure exactly when the browser reaches the app over https. NODE_ENV is only
 * a fallback: the Docker image always runs as "production", and a browser
 * discards a Secure cookie that arrives over plain http from any address other
 * than localhost, which would break sign-in from another device on the LAN.
 */
function cookieShouldBeSecure(): boolean {
  const publicUrl = process.env.NEXTAUTH_URL?.trim()
  if (publicUrl) return publicUrl.toLowerCase().startsWith("https:")
  return process.env.NODE_ENV === "production"
}

export function sessionCookieOptions() {
  return {
    name: "ng_session",
    httpOnly: true,
    secure: cookieShouldBeSecure(),
    sameSite: "lax" as const,
    path: "/",
    maxAge: 7 * 24 * 60 * 60,
  }
}
