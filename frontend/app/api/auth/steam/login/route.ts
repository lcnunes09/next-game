import { NextResponse } from "next/server"

export async function GET() {
  const baseUrl = process.env.NEXTAUTH_URL
  if (!baseUrl) {
    return NextResponse.json(
      { detail: "NEXTAUTH_URL is required. Set it in .env." },
      { status: 500 }
    )
  }
  const returnTo = `${baseUrl}/api/auth/steam/callback`

  const params = new URLSearchParams({
    "openid.mode": "checkid_setup",
    "openid.ns": "http://specs.openid.net/auth/2.0",
    "openid.identity": "http://specs.openid.net/auth/2.0/identifier_select",
    "openid.claimed_id": "http://specs.openid.net/auth/2.0/identifier_select",
    "openid.return_to": returnTo,
    "openid.realm": baseUrl,
  })

  return NextResponse.redirect(
    `https://steamcommunity.com/openid/login?${params.toString()}`
  )
}
