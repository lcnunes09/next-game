"use client"

import { Button } from "@/components/ui/button"

/**
 * Route-level fallback for the Settings page. Without it, any unexpected
 * render error in a tab falls through to the generic "This page couldn't
 * load" screen; this keeps the message specific and offers a retry.
 */
export default function SettingsError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  return (
    <div role="alert" className="mx-auto max-w-md py-16 text-center">
      <h2 className="text-lg font-semibold text-text-primary">Settings couldn&apos;t load</h2>
      <p className="mt-2 text-sm text-text-muted">
        Something went wrong while showing this tab
        {error.message ? `: ${error.message}` : ""}. Try again, or reload the page.
      </p>
      <Button variant="outline" size="sm" className="mt-4" onClick={reset}>
        Try again
      </Button>
    </div>
  )
}
