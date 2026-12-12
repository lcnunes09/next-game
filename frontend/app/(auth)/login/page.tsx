import { Gamepad2, Sparkles, Library, Trophy, AlertTriangle } from "lucide-react"
import { Card } from "@/components/ui/card"
import { Button } from "@/components/ui/button"

/**
 * Why a sign-in attempt bounced back here. Each entry says what went wrong and
 * what to do about it — a setup problem should never look like "login failed".
 */
const SIGN_IN_ERRORS: Record<string, { title: string; detail: string }> = {
  steam_key_missing: {
    title: "Steam API key not set",
    detail:
      "Add STEAM_API_KEY to your .env file, then run `docker compose up -d --force-recreate`. " +
      "A plain restart will not pick up .env changes. Generate a key at steamcommunity.com/dev/apikey.",
  },
  steam_key_invalid: {
    title: "Steam rejected the API key",
    detail:
      "STEAM_API_KEY is set but Steam refused it. Check the value in your .env file for typos, then run " +
      "`docker compose up -d --force-recreate` so the containers pick up the change.",
  },
  steam_unavailable: {
    title: "Couldn't reach Steam",
    detail: "Steam's API didn't respond. This is usually temporary — wait a moment and try again.",
  },
  steam_profile_unavailable: {
    title: "Couldn't read your Steam profile",
    detail: "Steam returned no profile for your account. Make sure your profile is public, then try again.",
  },
  not_allowed: {
    title: "This Steam account is not allowed",
    detail:
      "NextGame is a single-user app. Sign in with the Steam account whose ID is set as ALLOWED_STEAM_ID.",
  },
  allowlist_missing: {
    title: "Allowed Steam account not set",
    detail:
      "Add ALLOWED_STEAM_ID (your 17-digit Steam ID, e.g. from steamid.io) to your .env file, then run " +
      "`docker compose up -d --force-recreate`.",
  },
  verification_failed: {
    title: "Steam sign-in couldn't be verified",
    detail: "Steam did not confirm the sign-in. Please try again.",
  },
  invalid_id: {
    title: "Steam returned an unexpected account ID",
    detail: "The sign-in response was malformed. Please try again.",
  },
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>
}) {
  const { error } = await searchParams
  const signInError = error ? SIGN_IN_ERRORS[error] : undefined

  return (
    <main className="relative min-h-screen overflow-hidden bg-bg-base flex items-center justify-center">
      {/* Background effects */}
      <div className="absolute inset-0 bg-grid-pattern opacity-30" />
      <div className="absolute top-1/4 left-1/2 -translate-x-1/2 h-96 w-96 rounded-full bg-purple-600/10 blur-3xl" />
      <div className="absolute bottom-1/4 right-1/4 h-64 w-64 rounded-full bg-green-500/8 blur-3xl" />

      <div className="relative z-10 w-full max-w-md px-6">
        {/* Logo */}
        <div className="mb-10 text-center">
          <div className="mb-4 inline-flex h-16 w-16 items-center justify-center rounded-xl bg-purple-600/20 border border-purple-600/30 shadow-purple-glow">
            <Gamepad2 className="h-8 w-8 text-purple-400" />
          </div>
          <h1 className="font-orbitron text-3xl font-bold tracking-widest">
            NEXT<span className="text-purple-400">GAME</span>
          </h1>
          <p className="mt-2 text-text-secondary text-sm">
            Your personal gaming companion
          </p>
        </div>

        {/* Features */}
        <div className="mb-8 grid grid-cols-3 gap-3 text-center">
          {[
            { icon: Library, label: "Track Library", color: "text-purple-400" },
            { icon: Sparkles, label: "AI Picks", color: "text-green-400" },
            { icon: Trophy, label: "Achievements", color: "text-warning-400" },
          ].map(({ icon: Icon, label, color }) => (
            <Card key={label} className="p-3">
              <Icon className={`mx-auto h-5 w-5 mb-1.5 ${color}`} />
              <p className="text-xs text-text-muted">{label}</p>
            </Card>
          ))}
        </div>

        {/* Sign-in error */}
        {signInError && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-warning-600/30 bg-warning-600/10 p-4"
          >
            <div className="flex items-start gap-3">
              <AlertTriangle className="h-4 w-4 shrink-0 text-warning-400 mt-0.5" />
              <div>
                <p className="text-sm font-medium text-warning-200">{signInError.title}</p>
                <p className="mt-1 text-xs text-warning-200/70">{signInError.detail}</p>
              </div>
            </div>
          </div>
        )}

        {/* Login card */}
        <Card className="p-6 shadow-card">
          <h2 className="mb-1 font-orbitron text-base font-semibold text-text-primary">
            Connect with Steam
          </h2>
          <p className="mb-6 text-sm text-text-muted">
            Sign in with your Steam account to sync your library and get personalised recommendations.
          </p>

          <Button
            asChild
            size="lg"
            className="w-full gap-3 rounded-lg bg-steam-base text-white shadow-lg hover:bg-steam-hover hover:shadow-lg border border-steam-border hover:border-steam-accent"
          >
            <a href="/api/auth/steam/login">
              <svg viewBox="0 0 24 24" className="h-5 w-5" fill="currentColor">
                <path d="M11.979 0C5.678 0 .511 4.86.022 11.037l6.432 2.658c.545-.371 1.203-.59 1.912-.59.063 0 .125.004.188.006l2.861-4.142V8.91c0-2.495 2.028-4.524 4.524-4.524 2.494 0 4.524 2.031 4.524 4.527s-2.03 4.525-4.524 4.525h-.105l-4.076 2.911c0 .052.004.105.004.159 0 1.875-1.515 3.396-3.39 3.396-1.635 0-3.016-1.173-3.331-2.727L.436 15.27C1.862 20.307 6.486 24 11.979 24c6.627 0 11.999-5.373 11.999-12S18.606 0 11.979 0zM7.54 18.21l-1.473-.61c.262.543.714.999 1.314 1.25 1.297.539 2.793-.076 3.332-1.375.263-.63.264-1.319.005-1.949s-.75-1.121-1.377-1.383c-.624-.26-1.29-.249-1.878-.03l1.523.63c.956.4 1.409 1.5 1.009 2.455-.397.957-1.497 1.41-2.455 1.012H7.54zm11.415-9.303c0-1.662-1.353-3.015-3.015-3.015-1.665 0-3.015 1.353-3.015 3.015 0 1.665 1.35 3.015 3.015 3.015 1.663 0 3.015-1.35 3.015-3.015zm-5.273-.005c0-1.252 1.013-2.266 2.265-2.266 1.249 0 2.266 1.014 2.266 2.266 0 1.251-1.017 2.265-2.266 2.265-1.253 0-2.265-1.014-2.265-2.265z" />
              </svg>
              Sign in through Steam
            </a>
          </Button>
        </Card>

        <p className="mt-4 text-center text-xs text-text-muted">
          Your Steam profile must be set to public.
        </p>
      </div>
    </main>
  )
}
