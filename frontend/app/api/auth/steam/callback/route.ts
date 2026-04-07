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

async function fetchSteamProfile(steamId: string, apiKey: string) {
  const url = `https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key=${apiKey}&steamids=${steamId}&format=json`
  const res = await fetch(url)
  const data = await res.json()
  const players = data?.response?.players
  return players?.[0] ?? null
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
  const apiKey = process.env.STEAM_API_KEY ?? ""

  let name = `User ${steamId.slice(-6)}`
  let avatar = ""

  if (apiKey) {
    const profile = await fetchSteamProfile(steamId, apiKey)
    if (profile) {
      name = profile.personaname ?? name
      avatar = profile.avatarfull ?? ""
    }
  }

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
