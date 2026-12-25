"use client"

import { useEffect, useState } from "react"
import { searchIgdb } from "@/lib/api"
import type { IgdbSearchResult } from "@/types"

export interface IgdbSearchState {
  results: IgdbSearchResult[]
  searching: boolean
  /** True when the lookup itself failed — distinct from an empty `results`,
   *  which means IGDB answered and nothing matched. */
  error: boolean
}

const MIN_QUERY_LENGTH = 2

/**
 * Search-as-you-type against IGDB for the "add a game" dialog.
 *
 * The caller passes the already-debounced query. A request that fails sets
 * `error` instead of quietly returning an empty list, so the dialog can say
 * "search failed" rather than claim a game that exists is not on IGDB.
 */
export function useIgdbSearch(query: string): IgdbSearchState {
  const trimmed = query.trim()
  const active = trimmed.length >= MIN_QUERY_LENGTH
  // The last finished search, tagged with its query. Whether a search is
  // still running is derived by comparing that tag with the current query,
  // so nothing needs to be set synchronously inside the effect.
  const [done, setDone] = useState<{ query: string; results: IgdbSearchResult[]; error: boolean } | null>(null)

  useEffect(() => {
    if (!active) return
    let cancelled = false
    searchIgdb(trimmed)
      .then((results) => {
        if (!cancelled) setDone({ query: trimmed, results, error: false })
      })
      .catch(() => {
        if (!cancelled) setDone({ query: trimmed, results: [], error: true })
      })
    return () => {
      cancelled = true
    }
  }, [active, trimmed])

  if (!active) return { results: [], searching: false, error: false }
  if (done?.query !== trimmed) return { results: [], searching: true, error: false }
  return { results: done.results, searching: false, error: done.error }
}
