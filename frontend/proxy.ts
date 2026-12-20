import { NextRequest, NextResponse } from "next/server"
import { jwtVerify } from "jose"
import { getAuthSecret } from "@/lib/secret"

const PUBLIC_PATHS = ["/login", "/api/auth", "/robots.txt"]

/** Next.js 16+ request proxy (formerly `middleware`) — auth gate at the network edge. */
export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl

  const isPublic = PUBLIC_PATHS.some((p) => pathname.startsWith(p))
  if (isPublic) return NextResponse.next()

  const token = request.cookies.get("ng_session")?.value
  if (!token) {
    return NextResponse.redirect(new URL("/login", request.url))
  }

  try {
    await jwtVerify(token, getAuthSecret())
    return NextResponse.next()
  } catch {
    const response = NextResponse.redirect(new URL("/login", request.url))
    response.cookies.delete("ng_session")
    return response
  }
}

export const config = {
  // Static assets (icons, manifest) are requested by the browser before sign-in
  // and must never be redirected to /login.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|manifest.webmanifest|.*\\.svg|.*\\.png|.*\\.ico).*)"],
}
