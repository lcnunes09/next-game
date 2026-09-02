import { redirect } from "next/navigation"
import { getSession } from "@/lib/auth"
import { SessionProvider } from "@/components/SessionProvider"
import { AppShell } from "@/components/AppShell"

/**
 * Shell for every authenticated route. `proxy.ts` already redirects
 * unauthenticated requests to `/login` at the edge — this second check is
 * what lets the shell call `useSession()` unconditionally instead of every
 * page carrying its own "is it null yet" branch.
 */
export default async function AppLayout({ children }: { children: React.ReactNode }) {
  const session = await getSession()
  if (!session) redirect("/login")

  return (
    <SessionProvider session={session}>
      <AppShell>{children}</AppShell>
    </SessionProvider>
  )
}
