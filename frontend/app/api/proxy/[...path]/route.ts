/**
 * Server-side proxy to FastAPI backend.
 * Runs exclusively on the Next.js server — API_SECRET_KEY never reaches the browser.
 * All client components call /api/proxy/... instead of FastAPI directly.
 */
import { NextRequest, NextResponse } from "next/server"
import { getSession } from "@/lib/auth"
import { getApiSecretKey } from "@/lib/secret"

// BACKEND_URL is server-only (no NEXT_PUBLIC_ prefix — never sent to browser)
const BACKEND = process.env.BACKEND_URL ?? "http://localhost:8000"

if (!BACKEND) {
  throw new Error("BACKEND_URL is required. Set it in .env.")
}

async function proxy(request: NextRequest, { params }: { params: Promise<{ path: string[] }> }) {
  // Require a valid session for all proxied requests
  const session = await getSession()
  if (!session) {
    return NextResponse.json({ detail: "Unauthorized" }, { status: 401 })
  }

  const { path } = await params
  const pathname = path.join("/")
  const search = request.nextUrl.search
  const upstreamUrl = `${BACKEND}/api/${pathname}${search}`

  const headers = new Headers()
  headers.set("Authorization", `Bearer ${getApiSecretKey()}`)
  headers.set("Content-Type", "application/json")
  // Identity comes from the signed session, never from the path the browser
  // asked for — otherwise any client could request someone else's library and
  // this proxy would attach the API secret to it.
  headers.set("X-NextGame-Platform", "steam")
  headers.set("X-NextGame-Platform-User-Id", session.steamId)

  const body =
    request.method !== "GET" && request.method !== "HEAD"
      ? await request.text()
      : undefined

  try {
    const upstream = await fetch(upstreamUrl, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
      // The browser's own abort (the chat's Stop button, a closed tab). Without
      // it the backend never learns the player left and the model keeps
      // working on an answer nobody will read.
      signal: request.signal,
    })

    const data = await upstream.text()
    return new NextResponse(data, {
      status: upstream.status,
      headers: { "Content-Type": "application/json" },
    })
  } catch (err) {
    if (request.signal.aborted) {
      // 499: the client closed the request. Nobody reads this response.
      return new NextResponse(null, { status: 499 })
    }
    console.error("[proxy] upstream fetch failed:", upstreamUrl, err)
    return NextResponse.json(
      { detail: "Backend unreachable" },
      { status: 503 }
    )
  }
}

export const GET = proxy
export const POST = proxy
export const PATCH = proxy
export const PUT = proxy
export const DELETE = proxy
