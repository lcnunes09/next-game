/** Hand-authored icon artwork, shared by the generator and its tests. */

// Brand colors (app/globals.css): purple-500..900 for the tile, green-400 accent.
const COLORS = {
  tileTop: "#8b5cf6",
  tileBottom: "#4c1d95",
  letter: "#ffffff",
  accent: "#4ade80",
}

/**
 * The icon is a chunky geometric "N" whose diagonal is a green "next" stroke.
 * Heavy bars keep it readable at 16 px. Drawn on a 64x64 grid; the glyph stays
 * inside the central 60% so a circular/squircle OS mask never clips it.
 *
 * @param {{ rounded: boolean }} options  rounded=true for the favicon, false for
 *   platform icons that the OS masks itself.
 */
export function iconSvg({ rounded }) {
  const radius = rounded ? 14 : 0
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <defs>
    <linearGradient id="tile" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="${COLORS.tileTop}"/>
      <stop offset="1" stop-color="${COLORS.tileBottom}"/>
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="${radius}" fill="url(#tile)"/>
  <rect x="18" y="18" width="9" height="28" fill="${COLORS.letter}"/>
  <rect x="37" y="18" width="9" height="28" fill="${COLORS.letter}"/>
  <polygon points="18,18 27,18 46,46 37,46" fill="${COLORS.accent}"/>
</svg>
`
}
