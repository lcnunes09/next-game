import { NextResponse } from "next/server"
import { sessionCookieOptions } from "@/lib/auth"

export async function POST() {
  const baseUrl = process.env.NEXTAUTH_URL
  if (!baseUrl) {
    throw new Error("NEXTAUTH_URL is required. Set it in .env.")
  }
  const { name } = sessionCookieOptions()
  const response = NextResponse.redirect(new URL("/login", baseUrl))
  response.cookies.delete(name)
  return response
}

export async function GET() {
  return POST()
}
