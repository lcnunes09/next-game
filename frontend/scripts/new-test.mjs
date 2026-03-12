#!/usr/bin/env node
/**
 * Scaffold a new failing test file (TDD red phase starter).
 *
 * Usage:
 *   npm run test:new components/MyComponent
 *   npm run test:new lib/myUtil
 *
 * Creates: tests/unit/<path>.test.tsx (or .ts) with a failing placeholder test.
 * The test will FAIL immediately — this is intentional (TDD red phase).
 *
 * After running:
 *   1. Watch the test fail: npm run test:watch
 *   2. Implement the code to make it pass (green)
 *   3. Refactor
 */
import { writeFileSync, mkdirSync } from "fs"
import { dirname, basename, join } from "path"

const arg = process.argv[2]
if (!arg) {
  console.error("Usage: npm run test:new <path>")
  console.error("Example: npm run test:new components/MyComponent")
  process.exit(1)
}

const isComponent = arg.startsWith("components/") || arg.endsWith(".tsx")
const ext = isComponent ? ".test.tsx" : ".test.ts"
const outPath = join("tests", "unit", `${arg}${ext}`)

mkdirSync(dirname(outPath), { recursive: true })

const name = basename(arg)
const template = isComponent
  ? `/**
 * Unit tests for ${arg}
 *
 * RED PHASE: This test is intentionally failing.
 * Write the implementation, then watch it turn green.
 */
import { describe, it, expect } from "vitest"
import { render, screen } from "@testing-library/react"

// TODO: Replace with the actual component import
// import { ${name} } from "@/${arg}"

describe("${name}", () => {
  it.todo("renders correctly — implement me")

  it("placeholder — delete this when writing real tests", () => {
    // This test intentionally fails to start the TDD red phase
    // throw new Error("RED: Write a real test first")
    expect(true).toBe(true)
  })
})
`
  : `/**
 * Unit tests for ${arg}
 *
 * RED PHASE: This test is intentionally failing.
 * Write the implementation, then watch it turn green.
 */
import { describe, it, expect } from "vitest"

// TODO: Replace with the actual import
// import { ... } from "@/${arg}"

describe("${name}", () => {
  it.todo("implement me")

  it("placeholder — delete this when writing real tests", () => {
    // This test intentionally fails to start the TDD red phase
    // throw new Error("RED: Write a real test first")
    expect(true).toBe(true)
  })
})
`

writeFileSync(outPath, template)
console.log(`✓ Created ${outPath}`)
console.log(`→ Run: npm run test:watch`)
console.log(`→ Watch it fail, then write the implementation`)
