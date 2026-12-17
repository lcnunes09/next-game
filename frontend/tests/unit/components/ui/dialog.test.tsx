/**
 * Unit tests for components/ui/dialog.tsx — real Radix behavior, not the
 * global mock (vitest.setup.ts) every other component's tests render
 * against.
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"

vi.unmock("@/components/ui/dialog")
const { Dialog, DialogContent, DialogTitle, DialogDescription } = await import("@/components/ui/dialog")

describe("Dialog", () => {
  it("renders a labelled close button by default", () => {
    render(
      <Dialog open>
        <DialogContent>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogContent>
      </Dialog>
    )
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument()
  })

  it("makes the close button a 44px target on touch", () => {
    render(
      <Dialog open>
        <DialogContent>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogContent>
      </Dialog>
    )
    const close = screen.getByRole("button", { name: "Close" })
    expect(close.className).toContain("pointer-coarse:min-h-11")
    expect(close.className).toContain("pointer-coarse:min-w-11")
  })

  it("hides the built-in close button when hideClose is set, for a consumer with its own labelled action", () => {
    render(
      <Dialog open>
        <DialogContent hideClose>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
          <button aria-label="Skip onboarding">×</button>
        </DialogContent>
      </Dialog>
    )
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull()
    expect(screen.getByRole("button", { name: "Skip onboarding" })).toBeInTheDocument()
  })

  it("renders nothing when closed", () => {
    render(
      <Dialog open={false}>
        <DialogContent>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogContent>
      </Dialog>
    )
    expect(screen.queryByRole("dialog")).toBeNull()
  })
})
