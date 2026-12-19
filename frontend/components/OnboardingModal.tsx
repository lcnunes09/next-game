"use client"

import { useEffect, useRef, useState, useMemo } from "react"
import { motion, AnimatePresence } from "framer-motion"
import { ChevronRight, ChevronLeft, Palette, Sparkles, Star, X } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogTitle, DialogDescription } from "@/components/ui/dialog"
import { cn } from "@/lib/utils"
import {
  getQuestionnaire,
  getTastePreview,
  type QuestionnaireQuestion as Question,
  type TastePreview,
} from "@/lib/api"
import type { UserGame } from "@/types"

interface OnboardingModalProps {
  isOpen: boolean
  onClose: () => void
  onComplete: (data: OnboardingData) => void
  userGames: UserGame[]
}

export interface OnboardingData {
  questionnaireResponses: Record<string, string | number | string[]>
  favoritesToAdd: number[]
  favoritesToRemove: number[]
  tasteDescription: string
}

const MIN_FAVORITE_GAMES = 5

const MAX_QUESTIONS_PER_PAGE = 2
// A multiple-choice list longer than this (the inferred genre and theme
// lists) fills a screen on its own.
const LONG_LIST_OPTIONS = 6

// Options shown for a question; genres and themes come from the player's own
// play history once it has loaded.
function optionsFor(q: Question, preview: TastePreview | null): string[] {
  if (preview?.has_play_history) {
    if (q.id === "q5_genres") return preview.genres.map(e => e.name)
    if (q.id === "q6_themes") return preview.themes.map(e => e.name)
  }
  return q.options ?? []
}

// "Question 3" or "Questions 3–4" for the page being shown.
function pageRange(pages: Question[][], step: number): string {
  const first = pages.slice(0, step - 1).flat().length + 1
  const last = first + pages[step - 1].length - 1
  return first === last ? `Question ${first}` : `Questions ${first}–${last}`
}

/** Group questions into pages: at most two each, a long list always alone. */
export function paginateQuestions(
  questions: Question[],
  optionsOf: (q: Question) => string[]
): Question[][] {
  const pages: Question[][] = []
  let current: Question[] = []
  const flush = () => {
    if (current.length > 0) pages.push(current)
    current = []
  }
  for (const q of questions) {
    if (q.type === "multiple_choice" && optionsOf(q).length > LONG_LIST_OPTIONS) {
      flush()
      pages.push([q])
      continue
    }
    current.push(q)
    if (current.length === MAX_QUESTIONS_PER_PAGE) flush()
  }
  flush()
  return pages
}

export function OnboardingModal({ isOpen, onClose, onComplete, userGames }: OnboardingModalProps) {
  const [step, setStep] = useState(1)
  const [questions, setQuestions] = useState<Question[]>([])
  const [responses, setResponses] = useState<Record<string, string | number | string[]>>({})
  const [selectedGames, setSelectedGames] = useState<number[]>([])
  const [tasteDescription, setTasteDescription] = useState("")
  const [loading, setLoading] = useState(true)
  const [tastePreview, setTastePreview] = useState<TastePreview | null>(null)
  const [validationError, setValidationError] = useState<string | null>(null)
  const seededTasteRef = useRef(false)
  const initialFavoriteIdsRef = useRef<number[]>([])
  const contentRef = useRef<HTMLDivElement>(null)

  const pages = useMemo(
    () => paginateQuestions(questions, q => optionsFor(q, tastePreview)),
    [questions, tastePreview]
  )
  const favoritesStep = pages.length + 1
  const totalSteps = pages.length + 2

  const candidateGames = useMemo(
    () =>
      userGames
        .filter(ug => ug.playtime_minutes > 0)
        .sort((a, b) => b.playtime_minutes - a.playtime_minutes)
        .slice(0, 50),
    [userGames]
  )

  // Each step is shorter than the dialog, but the previous one may have
  // been scrolled; start every step at the top.
  useEffect(() => {
    contentRef.current?.scrollTo?.({ top: 0 })
  }, [step])

  useEffect(() => {
    if (isOpen) {
      seededTasteRef.current = false
      // Pre-select games already favorited in the library — the user
      // shouldn't have to re-pick what they've already told us elsewhere.
      const alreadyFavorited = candidateGames.filter(ug => ug.is_favorite).map(ug => ug.game.id)
      setSelectedGames(alreadyFavorited)
      initialFavoriteIdsRef.current = alreadyFavorited
      fetchQuestionnaire()
      fetchTastePreview()
    }
    // candidateGames intentionally omitted — seeding should only run once
    // per open, not re-run if the userGames prop happens to change mid-flow.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen])

  // Pre-seed q5/q6 with inferred picks once both have loaded, so "confirm"
  // doesn't require the user to re-answer what we already infer. Runs once
  // per open — later user edits must not be clobbered by a re-run.
  useEffect(() => {
    if (seededTasteRef.current) return
    if (questions.length === 0 || !tastePreview?.has_play_history) return
    seededTasteRef.current = true
    setResponses(prev => ({
      ...prev,
      q5_genres: tastePreview.genres.filter(g => g.suggested).map(g => g.name),
      q6_themes: tastePreview.themes.filter(t => t.suggested).map(t => t.name),
    }))
  }, [questions, tastePreview])

  async function fetchQuestionnaire() {
    try {
      const data = await getQuestionnaire()
      setQuestions(data.questions || [])
    } catch (error) {
      console.error("Failed to fetch questionnaire:", error)
    } finally {
      setLoading(false)
    }
  }

  async function fetchTastePreview() {
    try {
      setTastePreview(await getTastePreview())
    } catch (error) {
      console.error("Failed to fetch taste preview:", error)
    }
  }

  function handleQuestionResponse(questionId: string, value: string | number | string[]) {
    setValidationError(null)
    setResponses(prev => ({ ...prev, [questionId]: value }))
  }

  function toggleMultipleChoice(questionId: string, option: string) {
    setValidationError(null)
    setResponses(prev => {
      const current = prev[questionId]
      const currentArray = Array.isArray(current) ? current : []
      const updated = currentArray.includes(option)
        ? currentArray.filter((o: string) => o !== option)
        : [...currentArray, option]
      return { ...prev, [questionId]: updated }
    })
  }

  function toggleGameSelection(gameId: number) {
    setValidationError(null)
    setSelectedGames(prev =>
      prev.includes(gameId) ? prev.filter(id => id !== gameId) : [...prev, gameId]
    )
  }

  function handleNext() {
    if (step < favoritesStep) {
      const allAnswered = pages[step - 1].every(q => {
        const response = responses[q.id]
        if (q.type === "multiple_choice") {
          return Array.isArray(response) && response.length > 0
        }
        return response !== undefined && response !== null && response !== ""
      })
      
      if (!allAnswered) {
        setValidationError("Please answer all questions before continuing")
        return
      }
    }
    
    if (step === favoritesStep && selectedGames.length < MIN_FAVORITE_GAMES) {
      setValidationError(`Please select at least ${MIN_FAVORITE_GAMES} games`)
      return
    }

    setValidationError(null)
    setStep(step + 1)
  }

  function handleBack() {
    setValidationError(null)
    setStep(step - 1)
  }

  function handleComplete() {
    const initial = initialFavoriteIdsRef.current
    onComplete({
      questionnaireResponses: responses,
      favoritesToAdd: selectedGames.filter(id => !initial.includes(id)),
      favoritesToRemove: initial.filter(id => !selectedGames.includes(id)),
      tasteDescription,
    })
  }

  function handleSkip() {
    onClose()
  }

  return (
    <Dialog open={isOpen} onOpenChange={(open) => { if (!open) handleSkip() }}>
      <DialogContent
        hideClose
        ref={contentRef}
        className="max-w-3xl max-h-[90vh] overflow-y-auto bg-bg-elevated p-0"
      >
        {/* Header */}
        <div className="sticky top-0 z-10 flex items-center justify-between p-6 bg-bg-elevated border-b border-bg-border">
          <div className="flex items-center gap-3">
            <Palette className="h-6 w-6 text-purple-400" />
            <div>
              <DialogTitle className="text-xl">Welcome to NextGame</DialogTitle>
              <DialogDescription className="text-sm text-text-secondary">
                Help us understand your gaming taste
              </DialogDescription>
            </div>
          </div>
          <button
            onClick={handleSkip}
            className="-m-3 inline-flex items-center justify-center p-3 text-text-muted hover:text-text-primary transition-colors pointer-coarse:min-h-11 pointer-coarse:min-w-11"
            aria-label="Skip onboarding"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Progress indicator */}
        {!loading && (
          <div
            role="progressbar"
            aria-label="Onboarding progress"
            aria-valuemin={1}
            aria-valuemax={totalSteps}
            aria-valuenow={step}
            className="flex items-center justify-center gap-2 p-4 bg-bg-base/50"
          >
            {Array.from({ length: totalSteps }, (_, i) => i + 1).map(s => (
              <div
                key={s}
                className={cn(
                  "h-2 max-w-16 flex-1 rounded-full transition-colors",
                  s === step ? "bg-purple-500" : s < step ? "bg-purple-700" : "bg-bg-border"
                )}
              />
            ))}
          </div>
        )}

        {/* Content */}
        <div className="p-6">
          {loading ? (
            <div className="text-center py-12">
              <p className="text-text-secondary">Loading questionnaire...</p>
            </div>
          ) : (
            <AnimatePresence mode="wait">
              {step < favoritesStep && (
                <motion.div
                  key={`questions-${step}`}
                  initial={{ opacity: 0, x: 20 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: -20 }}
                  className="space-y-6"
                >
                  <div>
                    <h3 className="text-lg font-semibold text-text-primary mb-2">Taste Questionnaire</h3>
                    <p className="text-sm text-text-secondary">
                      {pageRange(pages, step)} of {questions.length} — a few quick questions about your gaming preferences
                    </p>
                  </div>

                  {pages[step - 1].map((q, idx) => (
                    <div key={q.id} className="space-y-3">
                      <label className="block text-sm font-medium text-text-primary">
                        {pages.slice(0, step - 1).flat().length + idx + 1}. {q.text}
                      </label>

                      {q.type === "single_choice" && (
                        <div className="space-y-2">
                          {q.options?.map(option => (
                            <button
                              key={option}
                              type="button"
                              onClick={() => handleQuestionResponse(q.id, option)}
                              className={cn(
                                "w-full text-left px-4 py-3 rounded-lg border transition-all",
                                responses[q.id] === option
                                  ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                  : "border-bg-border bg-bg-base hover:border-purple-500/50 text-text-secondary"
                              )}
                            >
                              {option}
                            </button>
                          ))}
                        </div>
                      )}

                      {q.type === "multiple_choice" && (() => {
                        const isInferred = (q.id === "q5_genres" || q.id === "q6_themes") && tastePreview?.has_play_history
                        const options = optionsFor(q, tastePreview)
                        return (
                          <div className="space-y-2">
                            {isInferred && (
                              <p className="text-xs text-text-muted">
                                Based on what you&apos;ve played, we think you like these — playtime alone
                                doesn&apos;t always mean you loved it, so uncheck anything that&apos;s off
                                and add what&apos;s missing.
                              </p>
                            )}
                            <div className="grid grid-cols-2 gap-2">
                              {options.map(option => {
                                const currentResponse = responses[q.id]
                                const selected = Array.isArray(currentResponse) && currentResponse.includes(option)
                                return (
                                  <button
                                    key={option}
                                    type="button"
                                    onClick={() => toggleMultipleChoice(q.id, option)}
                                    className={cn(
                                      "px-4 py-3 rounded-lg border transition-all text-sm",
                                      selected
                                        ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                        : "border-bg-border bg-bg-base hover:border-purple-500/50 text-text-secondary"
                                    )}
                                  >
                                    {option}
                                  </button>
                                )
                              })}
                            </div>
                          </div>
                        )
                      })()}

                      {q.type === "scale" && (
                        <div className="flex items-center gap-4">
                          <span className="text-xs text-text-muted">Not important</span>
                          <div className="flex gap-2">
                            {Array.from({ length: q.max_value! - q.min_value! + 1 }, (_, i) => i + q.min_value!).map(val => (
                              <button
                                key={val}
                                type="button"
                                onClick={() => handleQuestionResponse(q.id, val)}
                                className={cn(
                                  "w-12 h-12 rounded-full border transition-all",
                                  responses[q.id] === val
                                    ? "border-purple-500 bg-purple-500 text-white"
                                    : "border-bg-border bg-bg-base hover:border-purple-500/50 text-text-secondary"
                                )}
                              >
                                {val}
                              </button>
                            ))}
                          </div>
                          <span className="text-xs text-text-muted">Very important</span>
                        </div>
                      )}
                    </div>
                  ))}
                </motion.div>
              )}

              {step === favoritesStep && (
                <motion.div
                  key="favorites"
                  initial={{ opacity: 0, x: 20 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: -20 }}
                  className="space-y-6"
                >
                  <div>
                    <h3 className="text-lg font-semibold text-text-primary mb-2">Pick Your Favorites</h3>
                    <p className="text-sm text-text-secondary">
                      Select at least {MIN_FAVORITE_GAMES} games you love from your library — the more, the
                      better we understand your taste ({selectedGames.length} selected
                      {selectedGames.length < MIN_FAVORITE_GAMES
                        ? `, ${MIN_FAVORITE_GAMES - selectedGames.length} more needed`
                        : ""}
                      )
                    </p>
                    {initialFavoriteIdsRef.current.length > 0 && (
                      <p className="text-xs text-text-muted mt-1">
                        We&apos;ve pre-selected games you&apos;ve already favorited — add more or remove any
                        that don&apos;t fit.
                      </p>
                    )}
                  </div>

                  <div className="grid grid-cols-2 gap-3 max-h-96 overflow-y-auto">
                    {candidateGames.map(ug => {
                        const selected = selectedGames.includes(ug.game.id)
                        return (
                          <button
                            key={ug.game.id}
                            type="button"
                            onClick={() => toggleGameSelection(ug.game.id)}
                            className={cn(
                              "relative flex items-center gap-3 p-3 rounded-lg border transition-all text-left",
                              selected
                                ? "border-purple-500 bg-purple-500/10"
                                : "border-bg-border bg-bg-base hover:border-purple-500/50"
                            )}
                          >
                            {ug.game.header_image && (
                              // eslint-disable-next-line @next/next/no-img-element
                              <img
                                src={ug.game.header_image}
                                alt={ug.game.name}
                                className="w-16 h-9 object-cover rounded"
                              />
                            )}
                            <div className="flex-1 min-w-0">
                              <p className="text-sm font-medium text-text-primary truncate">
                                {ug.game.name}
                              </p>
                              <p className="text-xs text-text-muted">
                                {Math.round(ug.playtime_minutes / 60)}h played
                              </p>
                            </div>
                            {selected && (
                              <Star className="h-5 w-5 text-purple-400 fill-purple-400" />
                            )}
                          </button>
                        )
                      })}
                  </div>
                </motion.div>
              )}

              {step === totalSteps && (
                <motion.div
                  key="description"
                  initial={{ opacity: 0, x: 20 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: -20 }}
                  className="space-y-6"
                >
                  <div>
                    <h3 className="text-lg font-semibold text-text-primary mb-2">Describe Your Taste (Optional)</h3>
                    <p className="text-sm text-text-secondary">
                      Tell us more about your gaming preferences in your own words
                    </p>
                  </div>

                  <div>
                    <textarea
                      value={tasteDescription}
                      onChange={(e) => setTasteDescription(e.target.value)}
                      placeholder="Example: I love immersive RPGs with deep stories and meaningful choices. I prefer single-player experiences where I can take my time exploring..."
                      maxLength={500}
                      className="w-full h-32 px-4 py-3 bg-bg-base border border-bg-border rounded-lg text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
                    />
                    <p className="text-xs text-text-muted mt-2">
                      {tasteDescription.length}/500 characters
                    </p>
                  </div>

                  <div className="bg-purple-500/10 border border-purple-500/30 rounded-lg p-4">
                    <p className="text-sm text-text-secondary">
                      <strong className="text-purple-400">Why this helps:</strong>{" "}Your description helps our AI
                      understand nuances that structured questions might miss, leading to better recommendations.
                    </p>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          )}
        </div>

        {/* Footer */}
        <div className="sticky bottom-0 space-y-3 p-6 bg-bg-elevated border-t border-bg-border">
          {validationError && (
            <p role="alert" className="text-sm text-danger-400">
              {validationError}
            </p>
          )}
          <div className="flex items-center justify-between">
            <div className="flex gap-2">
              {step > 1 && (
                <Button
                  variant="outline"
                  onClick={handleBack}
                  className="gap-2"
                >
                  <ChevronLeft className="h-4 w-4" />
                  Back
                </Button>
              )}
              <Button
                variant="ghost"
                onClick={handleSkip}
                className="text-text-muted hover:text-text-primary"
              >
                Skip for now
              </Button>
            </div>

            {step < totalSteps ? (
              <Button onClick={handleNext} disabled={loading} className="gap-2">
                Next
                <ChevronRight className="h-4 w-4" />
              </Button>
            ) : (
              <Button onClick={handleComplete} className="gap-2">
                <Sparkles className="h-4 w-4" />
                Complete Setup
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
