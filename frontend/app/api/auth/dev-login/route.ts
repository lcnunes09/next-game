import { NextRequest, NextResponse } from "next/server"
import { createSessionToken, sessionCookieOptions } from "@/lib/auth"

export async function GET(request: NextRequest) {
  // ONLY FOR DEVELOPMENT - REMOVE IN PRODUCTION
  if (process.env.NODE_ENV !== "development") {
    return NextResponse.json({ error: "Not available" }, { status: 404 })
  }

  const steamId = process.env.STEAM_USER_ID ?? "76561198010384944"
  const token = await createSessionToken({
    steamId,
    name: "Dev User",
    avatar: ""
  })

  const { name: cookieName, ...cookieOpts } = sessionCookieOptions()
  const response = NextResponse.redirect(new URL("/library", request.url))
  response.cookies.set(cookieName, token, cookieOpts)

  return response
}
