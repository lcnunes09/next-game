/**
 * npm workspaces hoist dependencies to the repo root; some tooling (e.g. the
 * TypeScript language service in Cursor) only resolves modules under
 * frontend/node_modules. Link hoisted packages the frontend imports so IDE
 * resolution matches Node/Next at runtime.
 */
import fs from "node:fs"
import path from "node:path"
import { fileURLToPath } from "node:url"

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const root = path.join(__dirname, "..")
const frontendNodeModules = path.join(root, "frontend", "node_modules")
const rootNodeModules = path.join(root, "node_modules")

const links = ["sonner"]

for (const name of links) {
  const src = path.join(rootNodeModules, name)
  const dest = path.join(frontendNodeModules, name)
  if (!fs.existsSync(src)) {
    continue
  }
  fs.mkdirSync(frontendNodeModules, { recursive: true })
  try {
    const stat = fs.lstatSync(dest)
    if (stat.isSymbolicLink()) {
      fs.unlinkSync(dest)
    } else if (stat.isDirectory()) {
      continue
    }
  } catch {
    // dest does not exist
  }
  if (fs.existsSync(dest)) {
    continue
  }
  const rel = path.relative(frontendNodeModules, src)
  fs.symlinkSync(rel, dest, "dir")
}
