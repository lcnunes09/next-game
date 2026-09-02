import type { Metadata, Viewport } from "next"
import { Orbitron, Inter } from "next/font/google"
import { Toaster } from "sonner"
import "./globals.css"

const orbitron = Orbitron({
  subsets: ["latin"],
  variable: "--font-orbitron-var",
  display: "swap",
  weight: ["400", "500", "600", "700", "800", "900"],
})

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter-var",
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
        {/*
          toast()/toast.error() calls throughout the app (Save/Hide failures,
          enrichment results, etc.) queue into sonner's internal store, but
          nothing ever rendered on screen without a Toaster mounted somewhere
          in the tree — confirmed live: every one of them was a silent no-op.
        */}
        <Toaster theme="dark" richColors />
      </body>
    </html>
  )
}
