import { NextResponse } from "next/server"
import { sessionCookieOptions } from "@/lib/auth"

export async function POST() {
  const { name } = sessionCookieOptions()
  const response = NextResponse.redirect(new URL("/login", process.env.NEXTAUTH_URL ?? "http://localhost:3000"))
  response.cookies.delete(name)
  return response
}

export async function GET() {
  return POST()
}
