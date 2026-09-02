"use client"

import { createContext, useContext } from "react"
import type { Session } from "@/lib/auth"

const SessionContext = createContext<Session | null>(null)

/**
 * Hands the session resolved server-side in `app/(app)/layout.tsx` to every
 * client component beneath it. Replaces `lib/session.ts`'s client fetch —
 * the shell already redirects to `/login` when there's no session, so
 * `useSession()` never has to represent a "still loading" state.
 */
export function SessionProvider({
  session,
  children,
}: {
  session: Session
  children: React.ReactNode
}) {
  return <SessionContext.Provider value={session}>{children}</SessionContext.Provider>
}

export function useSession(): Session {
  const session = useContext(SessionContext)
  if (!session) {
    throw new Error("useSession() called outside <SessionProvider>. Every authenticated route renders inside app/(app)/layout.tsx.")
  }
  return session
}
