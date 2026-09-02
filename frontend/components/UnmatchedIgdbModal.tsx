"use client"

import Image from "next/image"
import { useEffect, useState } from "react"
import { CheckCircle2, EyeOff, ExternalLink, Loader2, Search } from "lucide-react"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { getUnmatchedIgdbGames, manualIgdbMatch, ignoreIgdbMatch, type UnmatchedIgdbGame } from "@/lib/api"
import { toast } from "sonner"

interface Props {
  open: boolean
  onOpenChange: (open: boolean) => void
  // Called whenever a game gets matched, so the parent can refresh its own
  // "N with no IGDB match" count — this modal only knows about the games it
  // loaded, not the summary shown behind it.
  onMatched?: () => void
}

export function UnmatchedIgdbModal({ open, onOpenChange, onMatched }: Props) {
  const [games, setGames] = useState<UnmatchedIgdbGame[] | null>(null)
  const [query, setQuery] = useState("")
  const [urls, setUrls] = useState<Record<number, string>>({})
  const [submitting, setSubmitting] = useState<number | null>(null)
  const [ignoring, setIgnoring] = useState<number | null>(null)
  const [errors, setErrors] = useState<Record<number, string>>({})

  useEffect(() => {
    if (!open) return
    setGames(null)
    getUnmatchedIgdbGames()
      .then((res) => setGames(res.games))
      .catch(() => setGames([]))
  }, [open])

  async function handleMatch(game: UnmatchedIgdbGame) {
    const url = (urls[game.id] || "").trim()
    if (!url) return
    setSubmitting(game.id)
    setErrors((prev) => ({ ...prev, [game.id]: "" }))
    try {
      await manualIgdbMatch(game.id, url)
      setGames((prev) => (prev ? prev.filter((g) => g.id !== game.id) : prev))
      toast.success(`Matched "${game.name}"`)
      onMatched?.()
    } catch {
      setErrors((prev) => ({ ...prev, [game.id]: "Couldn't match that link — check it's a real igdb.com/games/... page." }))
    } finally {
      setSubmitting(null)
    }
  }

  async function handleIgnore(game: UnmatchedIgdbGame) {
    setIgnoring(game.id)
    try {
      await ignoreIgdbMatch(game.id)
      setGames((prev) => (prev ? prev.filter((g) => g.id !== game.id) : prev))
      toast(`Won't ask about "${game.name}" again`)
      onMatched?.()
    } catch {
      toast.error(`Couldn't dismiss "${game.name}" — try again`)
    } finally {
      setIgnoring(null)
    }
  }

  const filtered = games?.filter((g) => g.name.toLowerCase().includes(query.toLowerCase())) ?? null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader className="px-0 pb-2">
          <DialogTitle className="text-xl">Match games manually</DialogTitle>
          <DialogDescription>
            Find the game on{" "}
            <a
              href="https://www.igdb.com"
              target="_blank"
              rel="noopener noreferrer"
              className="text-purple-400 hover:underline inline-flex items-center gap-0.5"
            >
              igdb.com <ExternalLink className="h-3 w-3" />
            </a>{" "}
            and paste its link — automatic matching couldn&apos;t place these with confidence.
          </DialogDescription>
        </DialogHeader>

        {games && games.length > 0 && (
          <div className="relative">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-text-muted" />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by name…"
              className="pl-8"
            />
          </div>
        )}

        <div className="space-y-2 max-h-[55vh] overflow-y-auto">
          {games === null && (
            <div className="flex items-center justify-center py-10 text-text-muted text-sm gap-2">
              <Loader2 className="h-4 w-4 animate-spin" /> Loading…
            </div>
          )}

          {games !== null && games.length === 0 && (
            <div className="flex items-center justify-center py-10 text-text-secondary text-sm gap-2">
              <CheckCircle2 className="h-4 w-4 text-green-400" /> Nothing left to match.
            </div>
          )}

          {filtered && filtered.length === 0 && games && games.length > 0 && (
            <p className="py-6 text-center text-sm text-text-muted">No games match &quot;{query}&quot;.</p>
          )}

          {filtered?.map((game) => (
            <div
              key={game.id}
              className="flex items-center gap-3 rounded-lg border border-bg-border bg-bg-elevated p-2.5"
            >
              {game.header_image ? (
                <Image
                  src={game.header_image}
                  alt=""
                  width={64}
                  height={30}
                  className="h-[30px] w-16 rounded object-cover shrink-0"
                  unoptimized
                />
              ) : (
                <div className="h-[30px] w-16 rounded bg-bg-card shrink-0" />
              )}
              <div className="min-w-0 flex-1">
                <p className="text-sm text-text-primary truncate" title={game.name}>
                  {game.name}
                  {game.release_year && <span className="text-text-muted"> ({game.release_year})</span>}
                </p>
                <div className="mt-1 flex items-center gap-1.5">
                  <Input
                    value={urls[game.id] || ""}
                    onChange={(e) => setUrls((prev) => ({ ...prev, [game.id]: e.target.value }))}
                    onKeyDown={(e) => e.key === "Enter" && handleMatch(game)}
                    placeholder="https://www.igdb.com/games/..."
                    className="h-7 text-xs"
                    disabled={submitting === game.id}
                  />
                  <Button
                    size="sm"
                    className="h-7 shrink-0"
                    onClick={() => handleMatch(game)}
                    disabled={submitting === game.id || ignoring === game.id || !(urls[game.id] || "").trim()}
                  >
                    {submitting === game.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : "Match"}
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    aria-label={`Not a real game — stop asking about "${game.name}"`}
                    title="Not a real game — stop asking about this one"
                    className="h-7 shrink-0 px-2 text-text-muted hover:text-danger-300"
                    onClick={() => handleIgnore(game)}
                    disabled={submitting === game.id || ignoring === game.id}
                  >
                    {ignoring === game.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <EyeOff className="h-3.5 w-3.5" />}
                  </Button>
                </div>
                {errors[game.id] && <p className="mt-1 text-xs text-danger-400">{errors[game.id]}</p>}
              </div>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  )
}
