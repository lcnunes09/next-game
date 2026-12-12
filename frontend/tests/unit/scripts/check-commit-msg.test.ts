/**
 * scripts/check-commit-msg.sh is the commit-msg hook's validator: the first
 * line of every commit message must follow Conventional Commits 1.0.0.
 */
import { describe, it, expect } from "vitest"
import { spawnSync } from "child_process"
import { mkdtempSync, writeFileSync, rmSync } from "fs"
import { tmpdir } from "os"
import path from "path"

const SCRIPT = path.resolve(__dirname, "../../../../scripts/check-commit-msg.sh")

function check(message: string): { ok: boolean; output: string } {
  const dir = mkdtempSync(path.join(tmpdir(), "commit-msg-"))
  const file = path.join(dir, "COMMIT_EDITMSG")
  try {
    writeFileSync(file, message)
    const res = spawnSync("sh", [SCRIPT, file], { encoding: "utf8" })
    return { ok: res.status === 0, output: `${res.stdout}${res.stderr}` }
  } finally {
    rmSync(dir, { recursive: true, force: true })
  }
}

describe("check-commit-msg.sh", () => {
  it.each([
    "feat: add a color theme",
    "fix(auth): restrict sign-in to the owner",
    "feat(api)!: drop the v1 routes",
    "chore(deps): bump vite",
    "ci: cut Actions minutes",
    "docs(specs): add a spec\n\nBody text.\n\nCo-Authored-By: Someone <a@b.c>",
    "# comment from the editor\nfix: ignore leading comment lines",
  ])("accepts %j", (message) => {
    expect(check(message).ok).toBe(true)
  })

  it.each([
    "wip",
    "Update stuff",
    "feat add a thing",
    "feat:no space after the colon",
    "Feat: capitalised type",
    "[ci] Bracketed area prefix",
    "feat(): empty scope",
    "feat: ",
    "",
  ])("rejects %j", (message) => {
    expect(check(message).ok).toBe(false)
  })

  it("rejects a subject longer than 100 characters", () => {
    expect(check(`feat: ${"x".repeat(100)}`).ok).toBe(false)
  })

  it.each([
    "Merge pull request #12 from owner/branch",
    "Merge branch 'main' into feature",
    'Revert "feat: add a thing"',
    "fixup! feat: add a thing",
    "squash! feat: add a thing",
  ])("lets git-generated %j through", (message) => {
    expect(check(message).ok).toBe(true)
  })

  it("tells the author what format is expected", () => {
    const { output } = check("wip")
    expect(output).toMatch(/Conventional Commits/)
    expect(output).toMatch(/feat\(scope\)/)
  })
})
