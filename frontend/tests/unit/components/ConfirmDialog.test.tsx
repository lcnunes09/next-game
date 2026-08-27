/**
 * Unit tests for components/ConfirmDialog.tsx
 *
 * A styled stand-in for window.confirm — exercised directly here, and
 * indirectly through GameDetailModal's "Remove a copy" flow.
 */
import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { ConfirmDialog } from "@/components/ConfirmDialog"

vi.mock("@/components/ui/dialog", () => ({
  Dialog: ({ open, children }: { open: boolean; children: React.ReactNode }) =>
    open ? <div role="dialog">{children}</div> : null,
  DialogContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
  DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
}))

describe("ConfirmDialog", () => {
  it("renders nothing when closed", () => {
    render(
      <ConfirmDialog
        open={false}
        onOpenChange={vi.fn()}
        title="Remove this copy?"
        description="This can't be undone."
        onConfirm={vi.fn()}
      />
    )

    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
  })

  it("shows the title and description when open", () => {
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={vi.fn()}
        title="Remove this copy?"
        description="This can't be undone."
        onConfirm={vi.fn()}
      />
    )

    expect(screen.getByText("Remove this copy?")).toBeInTheDocument()
    expect(screen.getByText("This can't be undone.")).toBeInTheDocument()
  })

  it("calls onConfirm and closes when the confirm button is clicked", async () => {
    const onConfirm = vi.fn()
    const onOpenChange = vi.fn()
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={onOpenChange}
        title="Remove this copy?"
        description="This can't be undone."
        confirmLabel="Remove"
        onConfirm={onConfirm}
      />
    )

    await userEvent.click(screen.getByRole("button", { name: "Remove" }))

    expect(onConfirm).toHaveBeenCalled()
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("closes without calling onConfirm when cancelled", async () => {
    const onConfirm = vi.fn()
    const onOpenChange = vi.fn()
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={onOpenChange}
        title="Remove this copy?"
        description="This can't be undone."
        onConfirm={onConfirm}
      />
    )

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }))

    expect(onConfirm).not.toHaveBeenCalled()
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it("uses custom button labels when provided", () => {
    render(
      <ConfirmDialog
        open={true}
        onOpenChange={vi.fn()}
        title="Sign out?"
        description="You'll need to sign in again."
        confirmLabel="Sign out"
        cancelLabel="Stay signed in"
        onConfirm={vi.fn()}
      />
    )

    expect(screen.getByRole("button", { name: "Sign out" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Stay signed in" })).toBeInTheDocument()
  })
})
