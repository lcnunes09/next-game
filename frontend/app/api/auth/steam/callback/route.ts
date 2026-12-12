import { NextRequest, NextResponse } from "next/server"
import { createSessionToken, sessionCookieOptions } from "@/lib/auth"
import { getApiSecretKey } from "@/lib/secret"

const STEAM_ID_REGEX = /^https?:\/\/steamcommunity\.com\/openid\/id\/(\d+)$/

/** Upper bound for each call to Steam, so a hung Steam endpoint cannot hang sign-in. */
const STEAM_TIMEOUT_MS = 10_000

async function verifySteamOpenID(searchParams: URLSearchParams): Promise<boolean> {
  const verifyParams = new URLSearchParams(searchParams)
  verifyParams.set("openid.mode", "check_authentication")

  const response = await fetch("https://steamcommunity.com/openid/login", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: verifyParams.toString(),
    signal: AbortSignal.timeout(STEAM_TIMEOUT_MS),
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
    res = await fetch(url, { signal: AbortSignal.timeout(STEAM_TIMEOUT_MS) })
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
  const loginError = (error: string) =>
    NextResponse.redirect(new URL(`/login?error=${error}`, request.url))

  let isValid: boolean
  try {
    isValid = await verifySteamOpenID(params)
  } catch (err) {
    console.error("[Steam Callback] OpenID verification request failed:", err)
    return loginError("steam_unavailable")
  }
  if (!isValid) {
    console.error("[Steam Callback] OpenID verification rejected by Steam")
    return loginError("verification_failed")
  }

  const claimedId = params.get("openid.claimed_id") ?? ""
  const match = claimedId.match(STEAM_ID_REGEX)
  if (!match) {
    console.error("[Steam Callback] Invalid claimed ID format")
    return loginError("invalid_id")
  }
  const steamId = match[1]

  // Single-user app: any other Steam account is turned away before a session
  // or a backend account row exists. An unset allowlist refuses everyone.
  const allowed = process.env.ALLOWED_STEAM_ID?.trim()
  if (!isConfigured(allowed)) {
    console.error("[Steam Callback] ALLOWED_STEAM_ID is not set — refusing sign-in")
    return loginError("allowlist_missing")
  }
  if (steamId !== allowed) {
    console.error("[Steam Callback] Sign-in from an account that is not allowed")
    return loginError("not_allowed")
  }

  const profile = await resolveSteamProfile(steamId)
  if (!profile.ok) {
    console.error(`[Steam Callback] ${profile.error} — cannot complete sign-in`)
    return loginError(profile.error)
  }
  const { name, avatar } = profile

  const token = await createSessionToken({ steamId, name, avatar })

  const { name: cookieName, ...cookieOpts } = sessionCookieOptions()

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

  // Fire and forget: the user lands on /library whether or not the sync starts,
  // but a failure to start it must be visible in the logs.
  const backendUrl = process.env.BACKEND_URL
  if (!backendUrl) {
    throw new Error("BACKEND_URL is required. Set it in .env.")
  }
  fetch(`${backendUrl}/api/library/sync`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${getApiSecretKey()}`,
      "X-NextGame-Platform": "steam",
      "X-NextGame-Platform-User-Id": steamId,
    },
  })
    .then((res) => {
      if (!res.ok) console.error("[Steam Callback] Post-login sync was rejected", res.status)
    })
    .catch((err) => console.error("[Steam Callback] Post-login sync request failed", err))

  return response
}
