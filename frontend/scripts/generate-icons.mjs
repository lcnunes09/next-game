#!/usr/bin/env node
/**
 * Regenerates every app icon from one hand-authored SVG controller drawing.
 *
 *   npm run icons --workspace frontend      (or: node scripts/generate-icons.mjs)
 *
 * Outputs (all under frontend/public):
 *   icon.svg              rounded-tile vector icon (browser tab, modern browsers)
 *   favicon.ico           16/32/48 px fallback for older browsers
 *   apple-touch-icon.png  180x180 full-bleed (iOS rounds the corners itself)
 *   icon-192.png          192x192 full-bleed, safe-zone padded (Android / PWA, maskable)
 *   icon-512.png          512x512 same as above
 *
 * It renders with the Chromium that @playwright/test already provides, so no
 * extra dependency is needed. The controller is drawn in scripts/icon-svg.mjs.
 */
import { chromium } from "@playwright/test"
import { mkdirSync, writeFileSync } from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"
import { iconSvg } from "./icon-svg.mjs"

const PUBLIC_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../public")

/** Packs PNG buffers into a single .ico (PNG-in-ICO, supported by every current browser). */
function buildIco(images) {
  const header = Buffer.alloc(6)
  header.writeUInt16LE(0, 0)
  header.writeUInt16LE(1, 2)
  header.writeUInt16LE(images.length, 4)
  let offset = 6 + 16 * images.length
  const entries = images.map(({ size, png }) => {
    const entry = Buffer.alloc(16)
    entry.writeUInt8(size, 0)
    entry.writeUInt8(size, 1)
    entry.writeUInt16LE(1, 4)
    entry.writeUInt16LE(32, 6)
    entry.writeUInt32LE(png.length, 8)
    entry.writeUInt32LE(offset, 12)
    offset += png.length
    return entry
  })
  return Buffer.concat([header, ...entries, ...images.map((i) => i.png)])
}

async function main() {
  mkdirSync(PUBLIC_DIR, { recursive: true })
  // CHROMIUM_PATH lets you point at a specific Chrome/Chromium binary if Playwright's own download is missing.
  const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
  const page = await browser.newPage()

  async function renderPng(svg, size) {
    await page.setViewportSize({ width: size, height: size })
    await page.setContent(
      `<style>html,body{margin:0;background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`,
    )
    return page.screenshot({ omitBackground: true, clip: { x: 0, y: 0, width: size, height: size } })
  }

  const rounded = iconSvg({ rounded: true })
  const fullBleed = iconSvg({ rounded: false })

  writeFileSync(path.join(PUBLIC_DIR, "icon.svg"), rounded)
  writeFileSync(path.join(PUBLIC_DIR, "apple-touch-icon.png"), await renderPng(fullBleed, 180))
  writeFileSync(path.join(PUBLIC_DIR, "icon-192.png"), await renderPng(fullBleed, 192))
  writeFileSync(path.join(PUBLIC_DIR, "icon-512.png"), await renderPng(fullBleed, 512))

  const icoImages = []
  for (const size of [16, 32, 48]) icoImages.push({ size, png: await renderPng(rounded, size) })
  writeFileSync(path.join(PUBLIC_DIR, "favicon.ico"), buildIco(icoImages))

  await browser.close()
  console.log("Icons written to", PUBLIC_DIR)
}

await main()
