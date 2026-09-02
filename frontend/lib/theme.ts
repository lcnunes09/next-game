/**
 * Shared class recipes for the handful of states that must look the same
 * everywhere. Colour *tokens* live in `app/globals.css` (`@theme`); this
 * file holds the combinations components keep re-deriving by hand.
 */

/** The one "selected" treatment: NavBar links, the Playing status, active
 *  segments in SegmentedControl. Purple tint, purple text, hairline border. */
export const ACCENT_ACTIVE = "bg-purple-600/15 text-purple-300 border-purple-600/25"

/** The matching "not selected" treatment for segmented controls. */
export const SEGMENT_INACTIVE =
  "border-transparent text-text-secondary hover:bg-bg-elevated hover:text-text-primary"

/** Keyboard focus ring. Buttons, segments, and links share it. */
export const FOCUS_RING =
  "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-purple-500 focus-visible:ring-offset-2 focus-visible:ring-offset-bg-base"
