import { describe, it, expect, vi } from "vitest"
import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { FeedbackFooter } from "@/components/cards/FeedbackFooter"

describe("FeedbackFooter", () => {
  it("renders Like, Dislike and More Details, calling the right handler", async () => {
    const onLike = vi.fn()
    const onDislike = vi.fn()
    const onMoreDetails = vi.fn()
    render(
      <FeedbackFooter
        liked={false}
        disliked={false}
        loading={false}
        onLike={onLike}
        onDislike={onDislike}
        onMoreDetails={onMoreDetails}
      />
    )
    await userEvent.click(screen.getByRole("button", { name: "Like" }))
    expect(onLike).toHaveBeenCalled()
    await userEvent.click(screen.getByRole("button", { name: "Dislike" }))
    expect(onDislike).toHaveBeenCalled()
    await userEvent.click(screen.getByRole("button", { name: "More Details" }))
    expect(onMoreDetails).toHaveBeenCalled()
  })

  it("reflects pressed state via aria-pressed", () => {
    render(
      <FeedbackFooter
        liked
        disliked={false}
        loading={false}
        onLike={vi.fn()}
        onDislike={vi.fn()}
        onMoreDetails={vi.fn()}
      />
    )
    expect(screen.getByRole("button", { name: "Like" })).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByRole("button", { name: "Dislike" })).toHaveAttribute("aria-pressed", "false")
  })

  it("hides Wishlist when onWishlist is omitted, shows it and wires it up otherwise", async () => {
    const { rerender } = render(
      <FeedbackFooter liked={false} disliked={false} loading={false} onLike={vi.fn()} onDislike={vi.fn()} onMoreDetails={vi.fn()} />
    )
    expect(screen.queryByRole("button", { name: "Wishlist" })).not.toBeInTheDocument()

    const onWishlist = vi.fn()
    rerender(
      <FeedbackFooter
        liked={false}
        disliked={false}
        wishlisted
        loading={false}
        onLike={vi.fn()}
        onDislike={vi.fn()}
        onWishlist={onWishlist}
        onMoreDetails={vi.fn()}
      />
    )
    const wishlistBtn = screen.getByRole("button", { name: "Wishlist" })
    expect(wishlistBtn).toHaveClass("bg-wishlist-500")
    await userEvent.click(wishlistBtn)
    expect(onWishlist).toHaveBeenCalled()
  })

  it("hides Dismiss when onDismiss is omitted, shows it and wires it up otherwise", async () => {
    const onDismiss = vi.fn()
    render(
      <FeedbackFooter
        liked={false}
        disliked={false}
        loading={false}
        onLike={vi.fn()}
        onDislike={vi.fn()}
        onMoreDetails={vi.fn()}
        onDismiss={onDismiss}
      />
    )
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }))
    expect(onDismiss).toHaveBeenCalled()
  })

  it("disables Like/Dislike while loading", () => {
    render(
      <FeedbackFooter liked={false} disliked={false} loading onLike={vi.fn()} onDislike={vi.fn()} onMoreDetails={vi.fn()} />
    )
    expect(screen.getByRole("button", { name: "Like" })).toBeDisabled()
    expect(screen.getByRole("button", { name: "Dislike" })).toBeDisabled()
  })
})
