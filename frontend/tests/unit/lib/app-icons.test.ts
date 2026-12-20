/**
 * App icon set: the page head metadata, the web app manifest, the generated
 * files in /public, and the sign-in-free serving of all of them.
 */
import { readFileSync, existsSync } from "node:fs"
import path from "node:path"
import { describe, expect, it, vi } from "vitest"

// next/font/google needs the Next build pipeline; stub it so layout.tsx can be imported.
vi.mock("next/font/google", () => ({
  Orbitron: () => ({ variable: "orbitron" }),
  Inter: () => ({ variable: "inter" }),
}))
vi.mock("sonner", () => ({ Toaster: () => null }))
vi.mock("@/app/globals.css", () => ({}))

import { metadata } from "@/app/layout"
import { config } from "@/proxy"
import { iconSvg } from "../../../scripts/icon-svg.mjs"

const PUBLIC_DIR = path.resolve(__dirname, "../../../public")
const manifest = JSON.parse(readFileSync(path.join(PUBLIC_DIR, "manifest.webmanifest"), "utf8"))

/** PNG width/height live at fixed offsets of the IHDR chunk. */
function pngSize(file: string) {
  const buf = readFileSync(path.join(PUBLIC_DIR, file))
  expect(buf.subarray(1, 4).toString()).toBe("PNG")
  return { width: buf.readUInt32BE(16), height: buf.readUInt32BE(20) }
}

describe("page head metadata", () => {
  it("links the SVG icon and the ICO fallback", () => {
    const icons = metadata.icons as { icon: { url: string }[]; apple: { url: string; sizes: string }[] }
    expect(icons.icon.map((i) => i.url)).toEqual(expect.arrayContaining(["/icon.svg", "/favicon.ico"]))
  })

  it("links a 180x180 apple touch icon", () => {
    const icons = metadata.icons as { apple: { url: string; sizes: string }[] }
    expect(icons.apple).toEqual([expect.objectContaining({ url: "/apple-touch-icon.png", sizes: "180x180" })])
  })

  it("links the manifest and names the home screen shortcut", () => {
    expect(metadata.manifest).toBe("/manifest.webmanifest")
    expect(metadata.appleWebApp).toMatchObject({ capable: true, title: "NextGame" })
  })
})

describe("web app manifest", () => {
  it("has a name, theme color and standalone display", () => {
    expect(manifest.name).toBe("NextGame")
    expect(manifest.short_name).toBe("NextGame")
    expect(manifest.theme_color).toMatch(/^#[0-9a-f]{6}$/i)
    expect(manifest.display).toBe("standalone")
  })

  it("declares 192 and 512 pixel PNG icons that exist at those sizes", () => {
    for (const size of [192, 512]) {
      const entry = manifest.icons.find((i: { sizes: string }) => i.sizes === `${size}x${size}`)
      expect(entry, `${size}px icon declared`).toBeDefined()
      expect(entry.type).toBe("image/png")
      expect(pngSize(entry.src.replace(/^\//, ""))).toEqual({ width: size, height: size })
    }
  })

  it("references only files that exist", () => {
    for (const icon of manifest.icons) {
      expect(existsSync(path.join(PUBLIC_DIR, icon.src.replace(/^\//, ""))), icon.src).toBe(true)
    }
  })
})

describe("generated icon files", () => {
  it("apple touch icon is 180x180", () => {
    expect(pngSize("apple-touch-icon.png")).toEqual({ width: 180, height: 180 })
  })

  it("favicon.ico holds 16, 32 and 48 pixel images", () => {
    const ico = readFileSync(path.join(PUBLIC_DIR, "favicon.ico"))
    expect(ico.readUInt16LE(2)).toBe(1) // type: icon
    const count = ico.readUInt16LE(4)
    const sizes = Array.from({ length: count }, (_, i) => ico.readUInt8(6 + i * 16))
    expect(sizes).toEqual([16, 32, 48])
  })

  it("committed icon.svg matches what the generator produces", () => {
    expect(readFileSync(path.join(PUBLIC_DIR, "icon.svg"), "utf8")).toBe(iconSvg({ rounded: true }))
  })

  it("draws the controller outline on a dark tile, with glow", () => {
    const svg = iconSvg({ rounded: true })
    expect(svg).toContain('stroke="#a78bfa"') // purple outline
    expect(svg).toContain("feGaussianBlur") // outline glow
    expect(svg).not.toContain("polygon") // the old letter artwork is gone
  })

  it("keeps the outline heavy enough to read at 16 px", () => {
    const widths = [...iconSvg({ rounded: true }).matchAll(/stroke-width="([\d.]+)"/g)].map((m) => Number(m[1]))
    expect(Math.max(...widths)).toBeGreaterThanOrEqual(3.5)
  })

  it("platform icons are full bleed so the OS can apply its own mask", () => {
    expect(iconSvg({ rounded: false })).toContain('rx="0"')
  })
})

describe("serving without a login", () => {
  // The proxy matcher is a negative-lookahead regex: paths it matches go through the auth gate.
  const gated = new RegExp(`^${config.matcher[0]}$`)

  it.each(["/favicon.ico", "/icon.svg", "/apple-touch-icon.png", "/icon-192.png", "/icon-512.png", "/manifest.webmanifest"])(
    "%s skips the auth gate",
    (p) => expect(gated.test(p)).toBe(false),
  )

  it.each(["/", "/library", "/game/123"])("%s still requires a session", (p) => expect(gated.test(p)).toBe(true))
})
