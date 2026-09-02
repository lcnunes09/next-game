"use client"

import { useState } from "react"
import { ChevronDown, ChevronUp } from "lucide-react"

export default function HowItWorksTab() {
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false)

  return (
    <div className="space-y-6">
      <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-xl font-semibold text-text-primary">
            How Your Recommendations Work
          </h2>
          <button
            onClick={() => setShowTechnicalDetails(!showTechnicalDetails)}
            className="text-sm text-purple-400 hover:text-purple-300 flex items-center gap-1 transition-colors"
          >
            {showTechnicalDetails ? <ChevronUp className="h-4 w-4" /> : <ChevronDown className="h-4 w-4" />}
            {showTechnicalDetails ? "Hide" : "Show"} Technical Details
          </button>
        </div>

        <div className="space-y-4 text-sm text-text-secondary">
          <div>
            <p className="font-medium text-text-primary mb-2">📊 Taste fit vs Strength — What&apos;s the Difference?</p>
            <div className="space-y-3 bg-bg-base/50 p-4 rounded-lg border border-bg-border">
              <div>
                <p className="font-medium text-purple-400">✨ Taste fit</p>
                <p className="mt-0.5 italic text-text-muted">&quot;How close is this to games I actually play?&quot;</p>
                <p className="mt-1">
                  Measures <strong>similarity</strong> to games you&apos;ve already put time into, based on
                  genres, themes, and play style. High taste fit = plays like what you reach for — not a
                  promise you&apos;ll love it.
                </p>
              </div>
              <div>
                <p className="font-medium text-warning-400">⭐ Strength Score</p>
                <p className="mt-0.5 italic text-text-muted">&quot;How confident are we this is good?&quot;</p>
                <p className="mt-1">
                  Measures <strong>confidence</strong> in the recommendation based on multiple quality signals:
                  ratings + review sentiment + length fit + preference match.
                  High strength = we&apos;re confident you&apos;ll like this, even if it&apos;s not an exact match
                  to your existing library.
                </p>
              </div>
              <div className="pt-2 border-t border-bg-border">
                <p className="text-text-muted italic">
                  <strong>Example:</strong> A game might have 65% taste fit (somewhat similar) but 85% strength
                  (highly rated, positive reviews, good length) — meaning it&apos;s worth trying
                  even though it&apos;s not exactly like your favorites.
                </p>
              </div>
            </div>
          </div>

          <div>
            <p className="font-medium text-text-primary mb-2">🎯 Personalized Ranking</p>
            <p>
              The system learns from your play history (games you&apos;ve played, finished, or abandoned)
              to predict which games you&apos;ll enjoy. As you play more games and provide ratings,
              the recommendations become more accurate.
            </p>
          </div>

          <div>
            <p className="font-medium text-text-primary mb-2">🧭 Diversity Badges</p>
            <p>
              Each game shows a badge indicating how it relates to your taste profile:
            </p>
            <ul className="mt-2 ml-4 space-y-1 list-disc">
              <li><strong>🎯 Familiar</strong> — High semantic similarity to games you love</li>
              <li><strong>🧭 New territory</strong> — Balances familiarity with exploration</li>
              <li><strong>💎 Hidden gem</strong> — A serendipitous discovery outside your usual genres</li>
            </ul>
            <p className="mt-2 text-text-muted">
              These badges use AI to understand the <em>meaning</em> of game features, not just genre overlap.
            </p>
          </div>

          <div>
            <p className="font-medium text-text-primary mb-2">📊 What Powers It</p>
            <ul className="mt-2 ml-4 space-y-1 list-disc">
              <li>Your play history (playtime, achievements, status)</li>
              <li>Game ratings you&apos;ve given</li>
              <li>Questionnaire responses about your preferences</li>
              <li>Explicit feedback (likes/dislikes on recommendations)</li>
              <li>Semantic understanding of game genres, themes, and mechanics</li>
              <li>Community reviews from Steam (for context and explanations)</li>
            </ul>
          </div>

          <div>
            <p className="font-medium text-text-primary mb-2">🔄 Getting Better Over Time</p>
            <p>
              The more you use NextGame, the smarter it gets. Play games, rate them,
              like/dislike recommendations, and mark games as abandoned/paused to help the system learn what you truly enjoy.
            </p>
          </div>

          <div>
            <p className="font-medium text-text-primary mb-2">🎮 What Actions Impact Your Recommendations</p>
            <div className="mt-2 bg-bg-base/50 p-4 rounded-lg border border-bg-border">
              <table className="w-full text-xs">
                <thead>
                  <tr className="border-b border-bg-border">
                    <th className="text-left py-2 text-text-primary font-medium">Action</th>
                    <th className="text-center py-2 text-text-primary font-medium">Weight</th>
                    <th className="text-left py-2 text-text-primary font-medium">Impact</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-bg-border">
                  <tr>
                    <td className="py-2 text-text-secondary">Like a recommendation</td>
                    <td className="text-center py-2 text-green-400 font-mono">+5</td>
                    <td className="py-2 text-text-muted">Recommend more games like this</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Dislike a recommendation</td>
                    <td className="text-center py-2 text-danger-400 font-mono">-5</td>
                    <td className="py-2 text-text-muted">Recommend fewer games like this</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Add to wishlist</td>
                    <td className="text-center py-2 text-green-400 font-mono">+8</td>
                    <td className="py-2 text-text-muted">Strong positive signal</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Rate game ≥8★</td>
                    <td className="text-center py-2 text-green-400 font-mono">+10</td>
                    <td className="py-2 text-text-muted">Loved it — find more like this</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Rate game ≤4★</td>
                    <td className="text-center py-2 text-danger-400 font-mono">-8</td>
                    <td className="py-2 text-text-muted">Didn&apos;t enjoy — avoid similar</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Play game for 60+ min</td>
                    <td className="text-center py-2 text-green-400 font-mono">+3</td>
                    <td className="py-2 text-text-muted">Engaged with it</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Finish a game</td>
                    <td className="text-center py-2 text-green-400 font-mono">+10</td>
                    <td className="py-2 text-text-muted">Completed — strong positive</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Mark as abandoned</td>
                    <td className="text-center py-2 text-danger-400 font-mono">-5</td>
                    <td className="py-2 text-text-muted">Didn&apos;t finish — negative signal</td>
                  </tr>
                  <tr>
                    <td className="py-2 text-text-secondary">Mark as paused</td>
                    <td className="text-center py-2 text-danger-400 font-mono">-3</td>
                    <td className="py-2 text-text-muted">Not currently interested</td>
                  </tr>
                </tbody>
              </table>
              <p className="text-xs text-text-muted mt-3 italic">
                These weights are combined during model training (weekly) to learn your preferences.
              </p>
            </div>
          </div>
        </div>

        {showTechnicalDetails && (
          <div className="mt-6 pt-6 border-t border-bg-border space-y-4 text-xs">
            <div className="bg-bg-base rounded-lg p-4 space-y-4 font-mono">
              <div>
                <p className="font-semibold text-text-primary mb-2">🔬 Learned Ranker (Logistic Regression)</p>
                <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                  <li><strong>Algorithm:</strong> Logistic Regression with L2 regularization</li>
                  <li><strong>Training Data:</strong> Games with playtime &gt; 0 minutes</li>
                  <li><strong>Positive Labels:</strong> Games with ≥60 min playtime OR status=played/playing OR is_favorite=true</li>
                  <li><strong>Negative Labels:</strong> Games with &lt;60 min playtime OR status=abandoned/paused</li>
                  <li><strong>Features (7):</strong> genre_match, theme_match, questionnaire_match, igdb_rating, popularity, sentiment, hltb_main</li>
                  <li><strong>Normalization:</strong> StandardScaler (zero mean, unit variance)</li>
                  <li><strong>Model File:</strong> <code>models/logistic_ranker_v1.pkl</code></li>
                </ul>
              </div>

              <div>
                <p className="font-semibold text-text-primary mb-2">🎨 Diversity Scoring (Multi-Factor)</p>
                <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                  <li><strong>Semantic Similarity (40%):</strong> Cosine similarity between game metadata embedding and user taste profile embedding using sentence-transformers (all-MiniLM-L6-v2, 384-dim)</li>
                  <li><strong>Genre Exposure (30%):</strong> Jaccard similarity of game genres vs. user&apos;s top-played genres, weighted by playtime</li>
                  <li><strong>Playtime Distribution (20%):</strong> How game&apos;s expected playtime compares to user&apos;s typical session length</li>
                  <li><strong>Theme Rarity (10%):</strong> Inverse frequency of game themes in user&apos;s library</li>
                  <li><strong>Thresholds:</strong> Familiar ≥0.65, New territory 0.35-0.65, Hidden gem &lt;0.35</li>
                </ul>
              </div>

              <div>
                <p className="font-semibold text-text-primary mb-2">🔀 MMR Diversity Reranking</p>
                <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                  <li><strong>Algorithm:</strong> Maximal Marginal Relevance</li>
                  <li><strong>Lambda (λ):</strong> Controlled by exploration slider (0-100%)</li>
                  <li><strong>Formula:</strong> MMR = λ × relevance - (1-λ) × max_similarity_to_selected</li>
                  <li><strong>Effect:</strong> Higher λ = more relevant (familiar) games, Lower λ = more diverse (novel) games</li>
                </ul>
              </div>

              <div>
                <p className="font-semibold text-text-primary mb-2">📐 Content-Based Fallback (TF-IDF)</p>
                <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                  <li><strong>Algorithm:</strong> TF-IDF vectorization + cosine similarity</li>
                  <li><strong>Features:</strong> Concatenated genres, themes, game_modes, developer</li>
                  <li><strong>Used When:</strong> Learned ranker not yet trained (&lt;4 training examples)</li>
                  <li><strong>Model File:</strong> <code>models/content_model_v1.pkl</code></li>
                </ul>
              </div>

              <div>
                <p className="font-semibold text-text-primary mb-2">🤖 AI Explanations (RAG Pipeline)</p>
                <ul className="space-y-1 text-text-secondary ml-4 list-disc">
                  <li><strong>LLM:</strong> Ollama (openhermes or mistral:7b fallback)</li>
                  <li><strong>Embeddings:</strong> sentence-transformers all-MiniLM-L6-v2 (384-dim)</li>
                  <li><strong>Retrieval:</strong> Cosine similarity search over Steam review embeddings</li>
                  <li><strong>Context:</strong> Top 2 positive + 1 critical review injected into prompt</li>
                  <li><strong>Prompt:</strong> Grounded in user&apos;s top genres/themes + retrieved reviews</li>
                </ul>
              </div>
            </div>
          </div>
        )}
      </div>

      <div className="bg-bg-elevated border border-bg-border rounded-lg p-6">
        <h2 className="text-xl font-semibold text-text-primary mb-4">
          What Actions Impact Your Recommendations
        </h2>
        <p className="text-sm text-text-secondary mb-4">
          Every action you take helps the system learn your preferences. Here&apos;s how different signals are weighted during model training:
        </p>
        <div className="bg-bg-base/50 p-4 rounded-lg border border-bg-border overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-bg-border">
                <th className="text-left py-3 text-text-primary font-medium">Action</th>
                <th className="text-center py-3 text-text-primary font-medium">Weight</th>
                <th className="text-left py-3 text-text-primary font-medium">Impact</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-bg-border">
              <tr>
                <td className="py-3 text-text-secondary">Like a recommendation</td>
                <td className="text-center py-3 text-green-400 font-mono font-semibold">+5</td>
                <td className="py-3 text-text-muted">Recommend more games like this</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Dislike a recommendation</td>
                <td className="text-center py-3 text-danger-400 font-mono font-semibold">-5</td>
                <td className="py-3 text-text-muted">Recommend fewer games like this</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Add to wishlist</td>
                <td className="text-center py-3 text-green-400 font-mono font-semibold">+8</td>
                <td className="py-3 text-text-muted">Strong positive signal — you want this</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Rate game ≥8★</td>
                <td className="text-center py-3 text-green-400 font-mono font-semibold">+10</td>
                <td className="py-3 text-text-muted">Loved it — find more like this</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Rate game ≤4★</td>
                <td className="text-center py-3 text-danger-400 font-mono font-semibold">-8</td>
                <td className="py-3 text-text-muted">Didn&apos;t enjoy — avoid similar</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Play game for 60+ min</td>
                <td className="text-center py-3 text-green-400 font-mono font-semibold">+3</td>
                <td className="py-3 text-text-muted">Engaged with it</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Finish a game</td>
                <td className="text-center py-3 text-green-400 font-mono font-semibold">+10</td>
                <td className="py-3 text-text-muted">Completed — strong positive</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Mark as abandoned</td>
                <td className="text-center py-3 text-danger-400 font-mono font-semibold">-5</td>
                <td className="py-3 text-text-muted">Didn&apos;t finish — negative signal</td>
              </tr>
              <tr>
                <td className="py-3 text-text-secondary">Mark as paused</td>
                <td className="text-center py-3 text-danger-400 font-mono font-semibold">-3</td>
                <td className="py-3 text-text-muted">Not currently interested</td>
              </tr>
            </tbody>
          </table>
          <p className="text-xs text-text-muted mt-4 italic">
            These weights are combined during model training (weekly) to learn your preferences.
            The more feedback you give, the better the system understands your taste.
          </p>
        </div>
      </div>
    </div>
  )
}
