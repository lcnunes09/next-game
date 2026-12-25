/**
 * What the "add a game" dialog shows when the IGDB search has no results to
 * list. A failed lookup and an empty answer are kept apart on purpose:
 * telling someone "nothing found" when IGDB was merely unreachable sends
 * them off believing a game that exists is missing.
 */
export function IgdbSearchNotice({ error }: { error: boolean }) {
  if (error) {
    return (
      <p role="alert" className="py-3 text-center text-xs text-danger-400">
        Couldn&apos;t reach IGDB — the search failed, so this is not a &quot;no match&quot;. Try again in a moment.
      </p>
    )
  }
  return <p className="py-3 text-center text-xs text-text-muted">Nothing found on IGDB either</p>
}
