"use client"

import Image from "next/image"
import { useRouter } from "next/navigation"
import { useEffect, useState } from "react"
import {
  User, Trash2, ExternalLink, AlertTriangle, RotateCcw,
  CheckCircle, Brain, ChevronDown, ChevronUp,
} from "lucide-react"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import {
  deleteAccount, recalculateStatuses,
  getProfile, updateProfile, type UserProfile,
  getQuestionnaire, submitQuestionnaire, type QuestionnaireQuestion,
  getTastePreview, type TastePreview,
} from "@/lib/api"
import { clearSessionCache, type SessionData } from "@/lib/session"

/** Steam account, taste profile + questionnaire, status recalculation, account deletion. */
export function ProfileTab({ session }: { session: SessionData | null }) {
  const router = useRouter()

  const [userProfile, setUserProfile] = useState<UserProfile | null>(null)
  const [deleteConfirm, setDeleteConfirm] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [recalcResult, setRecalcResult] = useState<{ updated: number; total: number } | null>(null)
  const [recalculating, setRecalculating] = useState(false)

  // Taste profile
  const [editingTaste, setEditingTaste] = useState(false)
  const [tasteDescription, setTasteDescription] = useState("")
  const [savingTaste, setSavingTaste] = useState(false)
  const [showQuestionnaireView, setShowQuestionnaireView] = useState(false)
  const [editingQuestionnaire, setEditingQuestionnaire] = useState(false)
  const [questions, setQuestions] = useState<QuestionnaireQuestion[]>([])
  const [questionnaireResponses, setQuestionnaireResponses] = useState<Record<string, string | number | string[]>>({})
  // q5_genres/q6_themes must be answered with real IGDB vocabulary
  // ("Role-playing (RPG)", not "RPG") — calculate_questionnaire_match_score
  // compares them directly against game.genres/game.themes. The static
  // questionnaire definition's own options are human-friendly labels that
  // don't match IGDB's, so — same as onboarding — these two questions use
  // the player's own actual genres/themes instead.
  const [tastePreview, setTastePreview] = useState<TastePreview | null>(null)

  // Time spent vs recent play (taste signal blend)
  const [tasteRecencyEmphasis, setTasteRecencyEmphasis] = useState(0)
  const [savingTasteRecency, setSavingTasteRecency] = useState(false)

  // Exploration preference — 0-100, maps to 0.0-1.0
  const [explorationPreference, setExplorationPreference] = useState(35)
  const [savingExploration, setSavingExploration] = useState(false)

  // Load the profile + questionnaire definition once a session is available.
  useEffect(() => {
    if (!session?.steamId) return
    getProfile().then(profile => {
      setUserProfile(profile)
      setTasteDescription(profile.taste_description || "")
      setExplorationPreference(Math.round((profile.exploration_preference ?? 0.35) * 100))
      setTasteRecencyEmphasis(Math.round((profile.taste_recency_emphasis ?? 0) * 100))

      // Parse questionnaire responses if they exist
      if (profile.questionnaire_responses) {
        try {
          const parsed = JSON.parse(profile.questionnaire_responses)
          setQuestionnaireResponses(parsed)
        } catch {
          // Invalid JSON, ignore
        }
      }
    }).catch(() => {})

    getQuestionnaire().then(data => {
      setQuestions(data.questions)
    }).catch(() => {})

    getTastePreview().then(setTastePreview).catch(() => {})
  }, [session?.steamId])

  async function handleDeleteAccount() {
    if (!session) return
    setDeleting(true)
    try {
      await deleteAccount()
      clearSessionCache()
      router.push("/api/auth/signout")
    } catch {
      setDeleting(false)
      setDeleteConfirm(false)
    }
  }

  async function handleRecalculate() {
    if (!session) return
    setRecalculating(true)
    setRecalcResult(null)
    try {
      const result = await recalculateStatuses()
      setRecalcResult(result)
    } finally {
      setRecalculating(false)
    }
  }

  async function handleSaveTaste() {
    if (!session) return
    setSavingTaste(true)
    try {
      const updated = await updateProfile({ taste_description: tasteDescription })
      setUserProfile(updated)
      setEditingTaste(false)
    } catch (error) {
      console.error("Failed to save taste description:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingTaste(false)
    }
  }

  async function handleSaveExploration(value: number) {
    if (!session) return
    setSavingExploration(true)
    try {
      const updated = await updateProfile({ exploration_preference: value / 100 })
      setUserProfile(updated)
    } catch (error) {
      console.error("Failed to save exploration preference:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingExploration(false)
    }
  }

  async function handleSaveTasteRecency(value: number) {
    if (!session) return
    setSavingTasteRecency(true)
    try {
      const updated = await updateProfile({
        taste_recency_emphasis: value / 100,
      })
      setUserProfile(updated)
    } catch (error) {
      console.error("Failed to save taste recency preference:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingTasteRecency(false)
    }
  }

  function handleQuestionResponse(questionId: string, value: string | number | string[]) {
    setQuestionnaireResponses(prev => ({ ...prev, [questionId]: value }))
  }

  function toggleMultipleChoice(questionId: string, option: string) {
    setQuestionnaireResponses(prev => {
      const current = (prev[questionId] as string[]) || []
      const updated = current.includes(option)
        ? current.filter((o: string) => o !== option)
        : [...current, option]
      return { ...prev, [questionId]: updated }
    })
  }

  async function handleSaveQuestionnaire() {
    if (!session) return
    setSavingTaste(true)
    try {
      const updated = await submitQuestionnaire(questionnaireResponses)
      setUserProfile(updated)
      setEditingQuestionnaire(false)
    } catch (error) {
      console.error("Failed to save questionnaire:", error)
      alert("Failed to save. Please try again.")
    } finally {
      setSavingTaste(false)
    }
  }

  function getAnswerDisplay(question: QuestionnaireQuestion): string {
    const answer = questionnaireResponses[question.id]
    if (answer === undefined || answer === null) return "—"
    
    if (question.type === "multiple_choice" && Array.isArray(answer)) {
      return answer.join(", ")
    }
    
    return String(answer)
  }

  return (
    <div className="space-y-6">
      {/* Steam account */}
      <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
        <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-4">
          Steam Account
        </h2>
        {session ? (
          <div className="flex items-center gap-4">
            {session.avatar ? (
              <Image
                src={session.avatar}
                alt={session.name}
                width={56}
                height={56}
                className="rounded-full ring-2 ring-purple-600/30"
                unoptimized
              />
            ) : (
              <div className="h-14 w-14 rounded-full bg-purple-600/20 flex items-center justify-center">
                <User className="h-7 w-7 text-purple-400" />
              </div>
            )}
            <div>
              <p className="text-lg font-semibold text-text-primary">{session.name}</p>
              <p className="text-sm text-text-muted">ID: {session.steamId}</p>
              <a
                href={`https://steamcommunity.com/profiles/${session.steamId}`}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center gap-1 text-xs text-purple-400 hover:text-purple-300 mt-1"
              >
                <ExternalLink className="h-3 w-3" />
                View Steam profile
              </a>
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-4">
            <Skeleton className="h-14 w-14 rounded-full" />
            <div className="space-y-2">
              <Skeleton className="h-5 w-32" />
              <Skeleton className="h-4 w-24" />
            </div>
          </div>
        )}

        <div className="mt-5 pt-5 border-t border-bg-border">
          <Button
            variant="outline"
            size="sm"
            onClick={() => router.push("/api/auth/signout")}
            className="text-text-secondary"
          >
            Sign out
          </Button>
        </div>
      </section>

      {/* Taste Profile */}
      <section className="rounded-xl border border-bg-border bg-bg-surface p-6 space-y-6">
        <div>
          <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-2">
            Taste Profile & Recommendations
          </h2>
          <p className="text-sm text-text-muted">
            Your gaming preferences help power personalized recommendations.
          </p>
        </div>
        
        {/* Link to Insights page */}
        <div className="rounded-lg border border-bg-border bg-bg-elevated/30 p-4">
          <div className="flex items-center gap-2 mb-2">
            <Brain className="h-4 w-4 text-purple-400" />
            <h3 className="text-sm font-medium text-text-primary">
              How Your Recommendations Work
            </h3>
          </div>
          <p className="text-xs text-text-secondary mb-3">
            Want to understand how the recommendation system works, what actions impact your recommendations, 
            and what the system has learned about your taste?
          </p>
          <button
            onClick={() => router.push("/insights")}
            className="text-xs text-purple-400 hover:text-purple-300 underline"
          >
            Visit the Insights page →
          </button>
        </div>

        {userProfile ? (
          <div className="space-y-6">
            {/* Questionnaire Section */}
            {userProfile.questionnaire_completed_at && (
              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 text-xs text-green-400">
                    <CheckCircle className="h-3 w-3" />
                    Questionnaire completed on {new Date(userProfile.questionnaire_completed_at).toLocaleDateString()}
                  </div>
                  <button
                    onClick={() => setShowQuestionnaireView(!showQuestionnaireView)}
                    className="text-xs text-purple-400 hover:text-purple-300 flex items-center gap-1"
                  >
                    {showQuestionnaireView ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                    {showQuestionnaireView ? "Hide" : "View"} Responses
                  </button>
                </div>

                {showQuestionnaireView && (
                  <div className="bg-bg-base border border-bg-border rounded-lg p-4 space-y-4">
                    {editingQuestionnaire ? (
                      <div className="space-y-6">
                        {questions.map((q, idx) => (
                          <div key={q.id} className="space-y-2">
                            <label className="block text-xs font-medium text-text-primary">
                              {idx + 1}. {q.text}
                            </label>

                            {q.type === "single_choice" && (
                              <div className="space-y-1.5">
                                {q.options?.map(option => (
                                  <button
                                    key={option}
                                    type="button"
                                    onClick={() => handleQuestionResponse(q.id, option)}
                                    className={cn(
                                      "w-full text-left px-3 py-2 rounded text-xs border transition-all",
                                      questionnaireResponses[q.id] === option
                                        ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                        : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
                                    )}
                                  >
                                    {option}
                                  </button>
                                ))}
                              </div>
                            )}

                            {q.type === "multiple_choice" && (() => {
                              const isInferred = (q.id === "q5_genres" || q.id === "q6_themes") && tastePreview?.has_play_history
                              const options = isInferred
                                ? (q.id === "q5_genres" ? tastePreview!.genres : tastePreview!.themes).map(e => e.name)
                                : q.options ?? []
                              return (
                                <div className="grid grid-cols-2 gap-1.5">
                                  {options.map(option => {
                                    const selected = ((questionnaireResponses[q.id] as string[]) || []).includes(option)
                                    return (
                                      <button
                                        key={option}
                                        type="button"
                                        onClick={() => toggleMultipleChoice(q.id, option)}
                                        className={cn(
                                          "px-3 py-2 rounded text-xs border transition-all",
                                          selected
                                            ? "border-purple-500 bg-purple-500/10 text-text-primary"
                                            : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
                                        )}
                                      >
                                        {option}
                                      </button>
                                    )
                                  })}
                                </div>
                              )
                            })()}

                            {q.type === "scale" && (
                              <div className="flex items-center gap-2">
                                <span className="text-xs text-text-muted">Not important</span>
                                <div className="flex gap-1">
                                  {Array.from({ length: q.max_value! - q.min_value! + 1 }, (_, i) => i + q.min_value!).map(val => (
                                    <button
                                      key={val}
                                      type="button"
                                      onClick={() => handleQuestionResponse(q.id, val)}
                                      className={cn(
                                        "w-8 h-8 rounded-full text-xs border transition-all",
                                        questionnaireResponses[q.id] === val
                                          ? "border-purple-500 bg-purple-500 text-white"
                                          : "border-bg-border bg-bg-elevated hover:border-purple-500/50 text-text-secondary"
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

                        <div className="flex justify-end gap-2 pt-2 border-t border-bg-border">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => {
                              if (userProfile.questionnaire_responses) {
                                try {
                                  const parsed = JSON.parse(userProfile.questionnaire_responses)
                                  setQuestionnaireResponses(parsed)
                                } catch {
                                  // ignore
                                }
                              }
                              setEditingQuestionnaire(false)
                            }}
                            disabled={savingTaste}
                          >
                            Cancel
                          </Button>
                          <Button
                            size="sm"
                            onClick={handleSaveQuestionnaire}
                            disabled={savingTaste}
                            className="bg-purple-600 hover:bg-purple-700"
                          >
                            {savingTaste ? "Saving..." : "Save Changes"}
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <div className="space-y-3">
                        {questions.map((q, idx) => (
                          <div key={q.id} className="flex items-start gap-3">
                            <span className="text-xs text-text-muted shrink-0">{idx + 1}.</span>
                            <div className="flex-1 min-w-0">
                              <p className="text-xs font-medium text-text-primary mb-1">{q.text}</p>
                              <p className="text-xs text-text-secondary">{getAnswerDisplay(q)}</p>
                            </div>
                          </div>
                        ))}
                        <div className="flex justify-end pt-2 border-t border-bg-border">
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => setEditingQuestionnaire(true)}
                          >
                            Edit Responses
                          </Button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* Taste Description */}
            <div className="space-y-3">
              <h3 className="text-xs font-medium text-text-muted uppercase tracking-wide">
                Taste Description
              </h3>
              {editingTaste ? (
                <div className="space-y-3">
                  <textarea
                    value={tasteDescription}
                    onChange={(e) => setTasteDescription(e.target.value)}
                    placeholder="Example: I love immersive RPGs with deep stories and meaningful choices. I prefer single-player experiences where I can take my time exploring..."
                    maxLength={500}
                    className="w-full h-32 px-4 py-3 bg-bg-base border border-bg-border rounded-lg text-text-primary placeholder:text-text-muted focus:outline-none focus:ring-2 focus:ring-purple-500 resize-none"
                  />
                  <div className="flex items-center justify-between">
                    <p className="text-xs text-text-muted">
                      {tasteDescription.length}/500 characters
                    </p>
                    <div className="flex gap-2">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => {
                          setTasteDescription(userProfile.taste_description || "")
                          setEditingTaste(false)
                        }}
                        disabled={savingTaste}
                      >
                        Cancel
                      </Button>
                      <Button
                        size="sm"
                        onClick={handleSaveTaste}
                        disabled={savingTaste}
                        className="bg-purple-600 hover:bg-purple-700"
                      >
                        {savingTaste ? "Saving..." : "Save"}
                      </Button>
                    </div>
                  </div>
                </div>
              ) : (
                <div className="space-y-3">
                  {userProfile.taste_description ? (
                    <p className="text-sm text-text-secondary bg-bg-base px-4 py-3 rounded-lg border border-bg-border">
                      {userProfile.taste_description}
                    </p>
                  ) : (
                    <p className="text-sm text-text-muted italic">
                      No taste description yet. Add one to help improve your recommendations.
                    </p>
                  )}
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => setEditingTaste(true)}
                  >
                    {userProfile.taste_description ? "Edit" : "Add"} Description
                  </Button>
                </div>
              )}
            </div>

            {/* Time spent vs recent play (taste signal blend) */}
            <div className="space-y-3">
              <h3 className="text-xs font-medium text-text-muted uppercase tracking-wide">
                Taste: hours vs recent play
              </h3>
              <p className="text-xs text-text-muted">
                How much recommendations weigh <strong>total time and ratings</strong> in your library versus
                games you&apos;ve played <strong>recently</strong>. Does not change diversity of the list (see
                below).
              </p>
              <div className="space-y-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-text-muted">More weight on hours played</span>
                  <span className="text-text-primary font-medium">{tasteRecencyEmphasis}%</span>
                  <span className="text-text-muted">More weight on recent play</span>
                </div>
                <input
                  type="range"
                  min="0"
                  max="100"
                  step="5"
                  value={tasteRecencyEmphasis}
                  onChange={(e) => {
                    setTasteRecencyEmphasis(parseInt(e.target.value))
                  }}
                  aria-label="Balance total playtime versus recently played games for taste inference"
                  onMouseUp={(e) => {
                    const value = parseInt((e.target as HTMLInputElement).value)
                    handleSaveTasteRecency(value)
                  }}
                  onTouchEnd={(e) => {
                    const value = parseInt((e.target as HTMLInputElement).value)
                    handleSaveTasteRecency(value)
                  }}
                  disabled={savingTasteRecency}
                  className="w-full h-2 bg-bg-base rounded-lg appearance-none cursor-pointer
                    [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-4 [&::-webkit-slider-thumb]:h-4 
                    [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-teal-500 
                    [&::-webkit-slider-thumb]:cursor-pointer [&::-webkit-slider-thumb]:transition-all
                    [&::-webkit-slider-thumb]:hover:bg-teal-400 [&::-webkit-slider-thumb]:hover:scale-110
                    [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:rounded-full 
                    [&::-moz-range-thumb]:bg-teal-500 [&::-moz-range-thumb]:border-0 
                    [&::-moz-range-thumb]:cursor-pointer [&::-moz-range-thumb]:transition-all
                    [&::-moz-range-thumb]:hover:bg-teal-400 [&::-moz-range-thumb]:hover:scale-110
                    disabled:opacity-50 disabled:cursor-not-allowed"
                />
                <p className="text-2xs text-text-muted/90 bg-bg-base border border-bg-border rounded-lg p-2">
                  Default emphasizes total playtime (0%). Raise only if you want sessions from the last weeks to
                  count more than lifetime hours when inferring genres and themes.
                </p>
              </div>
            </div>

            {/* Exploration Preference */}
            <div className="space-y-3">
              <h3 className="text-xs font-medium text-text-muted uppercase tracking-wide">
                Recommendation Diversity
              </h3>
              <p className="text-xs text-text-muted">
                Controls variety in your recommendation list. Does not affect individual game similarity badges (those reflect semantic similarity to your taste profile).
              </p>
              <div className="space-y-4">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-text-muted">More Diverse</span>
                  <span className="text-text-primary font-medium">{explorationPreference}%</span>
                  <span className="text-text-muted">More Relevant</span>
                </div>
                <input
                  type="range"
                  min="0"
                  max="100"
                  step="5"
                  value={explorationPreference}
                  onChange={(e) => {
                    const value = parseInt(e.target.value)
                    setExplorationPreference(value)
                  }}
                  aria-label="Exploration preference: balance between diverse and relevant recommendations"
                  onMouseUp={(e) => {
                    const value = parseInt((e.target as HTMLInputElement).value)
                    handleSaveExploration(value)
                  }}
                  onTouchEnd={(e) => {
                    const value = parseInt((e.target as HTMLInputElement).value)
                    handleSaveExploration(value)
                  }}
                  disabled={savingExploration}
                  className="w-full h-2 bg-bg-base rounded-lg appearance-none cursor-pointer
                    [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:w-4 [&::-webkit-slider-thumb]:h-4 
                    [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-purple-500 
                    [&::-webkit-slider-thumb]:cursor-pointer [&::-webkit-slider-thumb]:transition-all
                    [&::-webkit-slider-thumb]:hover:bg-purple-400 [&::-webkit-slider-thumb]:hover:scale-110
                    [&::-moz-range-thumb]:w-4 [&::-moz-range-thumb]:h-4 [&::-moz-range-thumb]:rounded-full 
                    [&::-moz-range-thumb]:bg-purple-500 [&::-moz-range-thumb]:border-0 
                    [&::-moz-range-thumb]:cursor-pointer [&::-moz-range-thumb]:transition-all
                    [&::-moz-range-thumb]:hover:bg-purple-400 [&::-moz-range-thumb]:hover:scale-110
                    disabled:opacity-50 disabled:cursor-not-allowed"
                />
                <div className="flex items-start gap-2 text-xs text-text-muted bg-bg-base border border-bg-border rounded-lg p-3">
                  <Brain className="h-4 w-4 shrink-0 mt-0.5 text-purple-400" />
                  <div className="space-y-1.5">
                    <p>
                      {explorationPreference < 33 ? (
                        <span>Prioritizing <strong className="text-text-primary">diverse</strong> list composition — maximizes genre variety in your top 20.</span>
                      ) : explorationPreference > 66 ? (
                        <span>Prioritizing <strong className="text-text-primary">highest-scoring</strong> games — may include similar titles if they rank well.</span>
                      ) : (
                        <span>Balanced mode — mixing top matches with variety.</span>
                      )}
                    </p>
                    <p className="text-2xs text-text-muted/80 border-t border-bg-border pt-1.5">
                      <strong>Note:</strong> Similarity badges (Familiar, New territory, Hidden gem) are based on each game&apos;s semantic match to your taste profile and are independent of this slider.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <Skeleton className="h-24 w-full" />
        )}
      </section>

      {/* Game statuses */}
      <section className="rounded-xl border border-bg-border bg-bg-surface p-6">
        <h2 className="text-sm font-medium text-text-muted uppercase tracking-wide mb-2">
          Game Statuses
        </h2>
        <p className="text-sm text-text-muted mb-4">
          Statuses are calculated automatically from your Steam data: 0 hours →{" "}
          <span className="text-text-secondary">Backlog</span>, hours played →{" "}
          <span className="text-purple-400">Playing</span>, 100% achievements →{" "}
          <span className="text-green-400">Played</span>. Run{" "}
          <strong className="text-text-primary">Update Statuses</strong> to re-apply this logic to
          your existing library without re-fetching from Steam.
        </p>
        {recalcResult && (
          <div className="mb-4 flex items-center gap-2 rounded-lg bg-green-500/10 border border-green-500/20 px-3 py-2 text-sm text-green-400">
            <CheckCircle className="h-4 w-4 shrink-0" />
            Updated {recalcResult.updated} of {recalcResult.total} games
          </div>
        )}
        <Button
          variant="outline"
          size="sm"
          onClick={handleRecalculate}
          disabled={recalculating || !session}
          className="gap-1.5"
        >
          <RotateCcw className={cn("h-3.5 w-3.5", recalculating && "animate-spin")} />
          {recalculating ? "Recalculating…" : "Update Statuses"}
        </Button>
      </section>

      {/* Danger zone */}
      <section className="rounded-xl border border-danger-600/20 bg-bg-surface p-6">
        <h2 className="text-sm font-medium text-danger-400 uppercase tracking-wide mb-2">
          Danger Zone
        </h2>
        <p className="text-sm text-text-muted mb-4">
          Deletes your account and all library data. This cannot be undone.
        </p>

        {!deleteConfirm ? (
          <Button
            variant="outline"
            size="sm"
            onClick={() => setDeleteConfirm(true)}
            className="border-danger-600/30 text-danger-400 hover:bg-danger-600/10 hover:text-danger-300"
          >
            <Trash2 className="h-3.5 w-3.5 mr-1.5" />
            Delete account
          </Button>
        ) : (
          <div className="flex items-center gap-3 rounded-lg bg-danger-600/10 border border-danger-600/20 px-4 py-3">
            <AlertTriangle className="h-4 w-4 text-danger-400 shrink-0" />
            <p className="text-sm text-danger-300 flex-1">
              Are you sure? All your library data will be permanently deleted.
            </p>
            <div className="flex gap-2 shrink-0">
              <Button
                size="sm"
                variant="outline"
                onClick={() => setDeleteConfirm(false)}
                className="border-bg-border text-text-muted"
              >
                Cancel
              </Button>
              <Button
                size="sm"
                disabled={deleting}
                onClick={handleDeleteAccount}
                className="bg-danger-600 hover:bg-danger-500 text-white border-none"
              >
                {deleting ? "Deleting…" : "Delete"}
              </Button>
            </div>
          </div>
        )}
      </section>
    </div>
  )
}
