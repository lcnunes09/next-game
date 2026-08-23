import { NextRequest, NextResponse } from "next/server"
import { createSessionToken, sessionCookieOptions } from "@/lib/auth"
import { getApiSecretKey } from "@/lib/secret"

const STEAM_ID_REGEX = /^https?:\/\/steamcommunity\.com\/openid\/id\/(\d+)$/

async function verifySteamOpenID(searchParams: URLSearchParams): Promise<boolean> {
  const verifyParams = new URLSearchParams(searchParams)
  verifyParams.set("openid.mode", "check_authentication")

  const response = await fetch("https://steamcommunity.com/openid/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: verifyParams.toString(),
  })

  const text = await response.text()
  return text.includes("is_valid:true")
}

/** Values still carrying the .env.example placeholder text count as unset. */
function isConfigured(value: string | undefined): value is string {
  const v = value?.trim()
  return !!v && !v.startsWith("your_")
}

type ProfileFailure =
  | "steam_key_missing"
  | "steam_key_invalid"
  | "steam_unavailable"
  | "steam_profile_unavailable"

type ProfileResult =
  | { ok: true; name: string; avatar: string }
  | { ok: false; error: ProfileFailure }

/**
 * Resolve the signed-in user's display name and avatar from the Steam Web API.
 *
 * Every failure is reported as a specific reason so the login page can tell the
 * user what to fix. We deliberately do NOT invent a fallback identity: a made-up
 * name would hide a misconfigured STEAM_API_KEY until library sync failed too.
 */
async function resolveSteamProfile(steamId: string): Promise<ProfileResult> {
  const apiKey = process.env.STEAM_API_KEY
  if (!isConfigured(apiKey)) return { ok: false, error: "steam_key_missing" }

  const url = `https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key=${apiKey}&steamids=${steamId}&format=json`

  let res: Response
  try {
    res = await fetch(url)
  } catch (err) {
    console.error("[Steam Callback] Steam API unreachable:", err)
    return { ok: false, error: "steam_unavailable" }
  }

  // An invalid key returns 403 with an HTML body — never valid JSON.
  if (res.status === 401 || res.status === 403) {
    return { ok: false, error: "steam_key_invalid" }
  }
  if (!res.ok) {
    console.error(`[Steam Callback] Steam API returned HTTP ${res.status}`)
    return { ok: false, error: "steam_unavailable" }
  }

  try {
    const data = await res.json()
    const profile = data?.response?.players?.[0]
    if (!profile?.personaname) return { ok: false, error: "steam_profile_unavailable" }
    return { ok: true, name: profile.personaname, avatar: profile.avatarfull ?? "" }
  } catch (err) {
    console.error("[Steam Callback] Steam API returned an unreadable body:", err)
    return { ok: false, error: "steam_unavailable" }
  }
}

export async function GET(request: NextRequest) {
  const url = new URL(request.url)
  const params = url.searchParams

  console.log("[Steam Callback] Verifying OpenID...")
  const isValid = await verifySteamOpenID(params)
  console.log("[Steam Callback] Verification result:", isValid)
  if (!isValid) {
    console.error("[Steam Callback] Verification failed, redirecting to login")
    return NextResponse.redirect(new URL("/login?error=verification_failed", request.url))
  }

  const claimedId = params.get("openid.claimed_id") ?? ""
  console.log("[Steam Callback] Claimed ID:", claimedId)
  const match = claimedId.match(STEAM_ID_REGEX)
  if (!match) {
    console.error("[Steam Callback] Invalid claimed ID format")
    return NextResponse.redirect(new URL("/login?error=invalid_id", request.url))
  }

  const steamId = match[1]
  console.log("[Steam Callback] Steam ID:", steamId)

  const profile = await resolveSteamProfile(steamId)
  if (!profile.ok) {
    console.error(`[Steam Callback] ${profile.error} — cannot complete sign-in`)
    return NextResponse.redirect(new URL(`/login?error=${profile.error}`, request.url))
  }
  const { name, avatar } = profile

  console.log("[Steam Callback] Creating session token for:", name)
  const token = await createSessionToken({ steamId, name, avatar })

  const { name: cookieName, ...cookieOpts } = sessionCookieOptions()
  console.log("[Steam Callback] Setting cookie")
  
  // Return HTML that will redirect after cookie is set
  const html = `
    <!DOCTYPE html>
    <html>
      <head>
        <meta http-equiv="refresh" content="0;url=/library">
      </head>
      <body>
        <p>Logging in...</p>
        <script>window.location.href = '/library';</script>
      </body>
    </html>
  `
  
  const response = new NextResponse(html, {
    status: 200,
    headers: {
      "Content-Type": "text/html",
    },
  })
  response.cookies.set(cookieName, token, cookieOpts)

  // Trigger library sync in background (fire and forget) — server-side only
  const backendUrl = process.env.BACKEND_URL
  if (!backendUrl) {
    throw new Error("BACKEND_URL is required. Set it in .env.")
  }
  fetch(`${backendUrl}/api/library/${steamId}/sync`, {
    method: "POST",
    headers: { Authorization: `Bearer ${getApiSecretKey()}` },
  }).catch(() => {})

  return response
}
