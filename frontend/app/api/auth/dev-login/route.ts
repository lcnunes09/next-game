import { NextRequest, NextResponse } from "next/server"
import { createSessionToken, sessionCookieOptions } from "@/lib/auth"

export async function GET(request: NextRequest) {
  // ONLY FOR DEVELOPMENT - REMOVE IN PRODUCTION
  if (process.env.NODE_ENV !== "development") {
    return NextResponse.json({ error: "Not available" }, { status: 404 })
  }

  const steamId = process.env.STEAM_USER_ID ?? "76561198010384944"
  
  // Fetch actual user data from backend if available
  let name = `User ${steamId.slice(-6)}`
  let avatar = ""
  
  try {
    const backendUrl = process.env.BACKEND_URL ?? "http://localhost:8000"
    const apiKey = process.env.API_SECRET_KEY ?? ""
    
    // Try to get user from database
    const userRes = await fetch(`${backendUrl}/api/users/${steamId}`, {
      headers: { Authorization: `Bearer ${apiKey}` },
    })
    
    if (userRes.ok) {
      const userData = await userRes.json()
      name = userData.display_name ?? name
      avatar = userData.avatar_url ?? ""
    } else {
      // User doesn't exist yet - fetch from Steam API
      const steamApiKey = process.env.STEAM_API_KEY ?? ""
      if (steamApiKey) {
        const steamRes = await fetch(
          `https://api.steampowered.com/ISteamUser/GetPlayerSummaries/v0002/?key=${steamApiKey}&steamids=${steamId}&format=json`
        )
        const steamData = await steamRes.json()
        const profile = steamData?.response?.players?.[0]
        if (profile) {
          name = profile.personaname ?? name
          avatar = profile.avatarfull ?? ""
        }
      }
    }
  } catch (err) {
    // Fallback to basic session if backend is unavailable
    console.error("Dev login: Could not fetch user data", err)
  }

  const token = await createSessionToken({
    steamId,
    name,
    avatar
  })

  const { name: cookieName, ...cookieOpts } = sessionCookieOptions()
  const response = NextResponse.redirect(new URL("/library", request.url))
  response.cookies.set(cookieName, token, cookieOpts)

  return response
}
