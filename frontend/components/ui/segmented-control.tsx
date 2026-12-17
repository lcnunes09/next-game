"use client"

import * as React from "react"
import Link from "next/link"
import { cn } from "@/lib/utils"
import { ACCENT_ACTIVE, FOCUS_RING, SEGMENT_INACTIVE } from "@/lib/theme"

export type SegmentedSemantics = "tabs" | "filter" | "links"

export interface SegmentedItem {
  value: string
  label: React.ReactNode
  icon?: React.ReactNode
  /** `links` semantics only. */
  href?: string
  /** Override the shared purple active recipe (status colours, brand colours). */
  activeClass?: string
  count?: number
  disabled?: boolean
  /** Accessible name when `label` isn't plain text. */
  ariaLabel?: string
}

export interface SegmentedControlProps {
  items: SegmentedItem[]
  value: string
  onChange?: (value: string) => void
  /**
   * - `tabs`: one panel per item (`role="tablist"`, roving tabindex, arrow keys).
   * - `filter`: toggles that narrow a list (`<button aria-pressed>`).
   * - `links`: navigation between routes (`<nav>` of links, `aria-current`).
   */
  semantics?: SegmentedSemantics
  size?: "md" | "sm"
  /** `contained` draws the pill track; `bare` is just the row of segments. */
  variant?: "contained" | "bare"
  /** Accessible name for the group. Required — a control with no name is a row of buttons. */
  label: string
  /** Base for tab/panel ids. Panels use `segmentedPanelId(id, value)`. */
  id?: string
  className?: string
  itemClassName?: string
}

export function segmentedTabId(base: string, value: string) {
  return `${base}-tab-${value}`
}
export function segmentedPanelId(base: string, value: string) {
  return `${base}-panel-${value}`
}

const SIZE_CLASS = {
  md: "px-4 py-2 text-sm",
  sm: "px-3 py-1.5 text-xs",
} as const

/**
 * The one segmented navigation. Six active-state treatments (For You lanes,
 * Settings underline, Insights Radix tabs, Library filter pills, Wishlist
 * chips, chat sidebar) collapse into this: same shape, same active recipe,
 * horizontally scrollable under `md`, wrapping above it. Not Radix Tabs —
 * the e2e suite locates filter tabs as buttons by name, and NavBar needs a
 * link mode.
 */
export function SegmentedControl({
  items,
  value,
  onChange,
  semantics = "tabs",
  size = "md",
  variant = "contained",
  label,
  id,
  className,
  itemClassName,
}: SegmentedControlProps) {
  const reactId = React.useId()
  const idBase = id ?? `seg${reactId.replace(/:/g, "")}`
  const refs = React.useRef<Map<string, HTMLElement>>(new Map())

  const enabled = items.filter((i) => !i.disabled)

  const focusAndSelect = (item: SegmentedItem) => {
    refs.current.get(item.value)?.focus()
    onChange?.(item.value)
  }

  const onTabKeyDown = (e: React.KeyboardEvent, item: SegmentedItem) => {
    const idx = enabled.findIndex((i) => i.value === item.value)
    if (idx < 0 || enabled.length === 0) return
    let next: SegmentedItem | undefined
    switch (e.key) {
      case "ArrowRight":
      case "ArrowDown":
        next = enabled[(idx + 1) % enabled.length]
        break
      case "ArrowLeft":
      case "ArrowUp":
        next = enabled[(idx - 1 + enabled.length) % enabled.length]
        break
      case "Home":
        next = enabled[0]
        break
      case "End":
        next = enabled[enabled.length - 1]
        break
      default:
        return
    }
    e.preventDefault()
    if (next) focusAndSelect(next)
  }

  const trackClass = cn(
    "flex gap-1 overflow-x-auto no-scrollbar md:flex-wrap md:overflow-visible",
    variant === "contained" && "rounded-xl border border-bg-border bg-bg-surface p-1",
    className
  )

  const itemClass = (item: SegmentedItem, active: boolean) =>
    cn(
      "inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg border font-medium transition-colors max-md:min-h-11",
      FOCUS_RING,
      SIZE_CLASS[size],
      active ? (item.activeClass ?? ACCENT_ACTIVE) : SEGMENT_INACTIVE,
      item.disabled && "pointer-events-none opacity-40",
      itemClassName
    )

  const inner = (item: SegmentedItem, active: boolean) => (
    <>
      {item.icon && <span className="shrink-0" aria-hidden="true">{item.icon}</span>}
      <span>{item.label}</span>
      {item.count !== undefined && (
        <span className={cn("text-2xs tabular-nums", active ? "opacity-80" : "text-text-muted")}>
          {item.count}
        </span>
      )}
    </>
  )

  const setRef = (value: string) => (el: HTMLElement | null) => {
    if (el) refs.current.set(value, el)
    else refs.current.delete(value)
  }

  if (semantics === "links") {
    return (
      <nav aria-label={label} className={trackClass}>
        {items.map((item) => {
          const active = item.value === value
          return (
            <Link
              key={item.value}
              ref={setRef(item.value)}
              href={item.href ?? "#"}
              aria-current={active ? "page" : undefined}
              aria-label={item.ariaLabel}
              aria-disabled={item.disabled || undefined}
              tabIndex={item.disabled ? -1 : undefined}
              className={itemClass(item, active)}
              onClick={() => onChange?.(item.value)}
            >
              {inner(item, active)}
            </Link>
          )
        })}
      </nav>
    )
  }

  if (semantics === "filter") {
    return (
      <div role="group" aria-label={label} className={trackClass}>
        {items.map((item) => {
          const active = item.value === value
          return (
            <button
              key={item.value}
              ref={setRef(item.value)}
              type="button"
              aria-pressed={active}
              aria-label={item.ariaLabel}
              disabled={item.disabled}
              className={itemClass(item, active)}
              onClick={() => onChange?.(item.value)}
            >
              {inner(item, active)}
            </button>
          )
        })}
      </div>
    )
  }

  return (
    <div role="tablist" aria-label={label} className={trackClass}>
      {items.map((item) => {
        const active = item.value === value
        return (
          <button
            key={item.value}
            ref={setRef(item.value)}
            type="button"
            role="tab"
            id={segmentedTabId(idBase, item.value)}
            aria-selected={active}
            aria-controls={segmentedPanelId(idBase, item.value)}
            aria-label={item.ariaLabel}
            tabIndex={active ? 0 : -1}
            disabled={item.disabled}
            className={itemClass(item, active)}
            onClick={() => onChange?.(item.value)}
            onKeyDown={(e) => onTabKeyDown(e, item)}
          >
            {inner(item, active)}
          </button>
        )
      })}
    </div>
  )
}
