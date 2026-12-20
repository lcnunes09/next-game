/** Hand-authored icon artwork, shared by the generator and its tests. */

// Brand colors: purple-400 for the outline, a deep violet-black for the tile.
const COLORS = {
  tile: "#1d1233",
  tileBorder: "#4c2f8a",
  outline: "#a78bfa",
  glow: "#8b5cf6",
}

/**
 * The icon is a game controller drawn as a glowing purple outline on a dark
 * tile. Drawn on a 64x64 grid with a heavy 3.5 unit stroke so it stays
 * readable at 16 px; the glyph stays inside the central 80% so a circular or
 * squircle OS mask never clips it.
 *
 * @param {{ rounded: boolean }} options  rounded=true for the favicon (rounded
 *   tile with a thin border), false for platform icons that the OS masks
 *   itself (flat, edge-to-edge dark square).
 */
export function iconSvg({ rounded }) {
  const radius = rounded ? 14 : 0
  const border = rounded
    ? `\n  <rect x="0.75" y="0.75" width="62.5" height="62.5" rx="13.25" fill="none" stroke="${COLORS.tileBorder}" stroke-width="1.5"/>`
    : ""
  const body =
    "M18 20.5H46Q54 20.5 54 29.5V38Q54 46 48.5 46Q44.5 46 42.5 42L41 39H23L21.5 42Q19.5 46 15.5 46Q10 46 10 38V29.5Q10 20.5 18 20.5Z"
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <defs>
    <filter id="glow" x="-20%" y="-20%" width="140%" height="140%">
      <feGaussianBlur stdDeviation="2.2"/>
    </filter>
  </defs>
  <rect width="64" height="64" rx="${radius}" fill="${COLORS.tile}"/>${border}
  <g fill="none" stroke="${COLORS.glow}" stroke-width="5" stroke-linejoin="round" opacity="0.7" filter="url(#glow)">
    <path d="${body}"/>
  </g>
  <g fill="none" stroke="${COLORS.outline}" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round">
    <path d="${body}"/>
    <path d="M22 28.5V36M18.25 32.25H25.75"/>
  </g>
  <circle cx="43" cy="29.5" r="2.4" fill="${COLORS.outline}"/>
  <circle cx="38" cy="34.5" r="2.4" fill="${COLORS.outline}"/>
</svg>
`
}
