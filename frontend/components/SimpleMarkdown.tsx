/**
 * Lightweight inline markdown renderer — handles bold, italic, numbered lists,
 * and bullet lists without any external dependencies.
 */
import { Fragment } from "react"
import { cn } from "@/lib/utils"

interface Props {
  text: string
  className?: string
}

function parseInline(text: string): React.ReactNode[] {
  // Split on **bold** and *italic*
  const parts = text.split(/(\*\*[^*]+\*\*|\*[^*]+\*)/g)
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**")) {
      return <strong key={i} className="font-semibold text-text-primary">{part.slice(2, -2)}</strong>
    }
    if (part.startsWith("*") && part.endsWith("*")) {
      return <em key={i} className="italic">{part.slice(1, -1)}</em>
    }
    return <Fragment key={i}>{part}</Fragment>
  })
}

export function SimpleMarkdown({ text, className }: Props) {
  const lines = text.split("\n")
  const nodes: React.ReactNode[] = []
  let i = 0

  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    // Skip blank lines between items
    if (!trimmed) {
      i++
      continue
    }

    // Numbered list item: "1. " or "1) "
    const numberedMatch = trimmed.match(/^(\d+)[.)]\s+(.*)$/)
    if (numberedMatch) {
      const num = numberedMatch[1]
      const content = numberedMatch[2]
      nodes.push(
        <div key={i} className="flex gap-2.5 leading-relaxed">
          <span className="shrink-0 font-orbitron text-xs font-bold text-purple-400 mt-0.5">{num}.</span>
          <span>{parseInline(content)}</span>
        </div>
      )
      i++
      continue
    }

    // Bullet item: "- " or "• "
    const bulletMatch = trimmed.match(/^[-•]\s+(.*)$/)
    if (bulletMatch) {
      nodes.push(
        <div key={i} className="flex gap-2 leading-relaxed">
          <span className="shrink-0 text-purple-400 mt-0.5">·</span>
          <span>{parseInline(bulletMatch[1])}</span>
        </div>
      )
      i++
      continue
    }

    // Plain paragraph
    nodes.push(
      <p key={i} className="leading-relaxed">
        {parseInline(trimmed)}
      </p>
    )
    i++
  }

  return (
    <div className={cn("space-y-2 text-sm text-text-secondary", className)}>
      {nodes}
    </div>
  )
}
