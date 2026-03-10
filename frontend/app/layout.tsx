import type { Metadata, Viewport } from "next"
import { Orbitron, Inter } from "next/font/google"
import "./globals.css"

const orbitron = Orbitron({
  subsets: ["latin"],
  variable: "--font-orbitron",
  display: "swap",
  weight: ["400", "500", "600", "700", "800", "900"],
})

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
})

export const metadata: Metadata = {
  title: "NextGame — Your Gaming Companion",
  description:
    "Discover your next favourite game. Library tracking, completion times, achievement analytics & AI-powered recommendations.",
  keywords: ["gaming", "steam", "recommendations", "library", "backlog"],
}

export const viewport: Viewport = {
  themeColor: "#09090f",
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${orbitron.variable} ${inter.variable} dark`}>
      <body className="bg-bg-base text-text-primary font-inter antialiased">
        {children}
      </body>
    </html>
  )
}
