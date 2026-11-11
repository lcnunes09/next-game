import { beforeEach } from "vitest"
import { setupServer, type SetupServerApi } from "msw/node"
import type { RequestHandler } from "msw"

// One MSW server per worker, shared by every test file. With isolate: false
// test files share a worker's module cache and globals; a second
// setupServer().listen() would try to patch XMLHttpRequest again and throw.
const globalForMsw = globalThis as unknown as {
  __mswServer?: SetupServerApi
  __mswListening?: boolean
}

export const server: SetupServerApi =
  globalForMsw.__mswServer ?? (globalForMsw.__mswServer = setupServer())

export function listenOnce(): void {
  if (globalForMsw.__mswListening) return
  server.listen({ onUnhandledRequest: "bypass" })
  globalForMsw.__mswListening = true
}

// Handlers active for every test in the calling file. vitest.setup.ts resets
// handlers after each test, so they are re-registered before each one; a
// test's own server.use() still takes precedence.
export function withFileHandlers(...handlers: RequestHandler[]): void {
  beforeEach(() => {
    server.use(...handlers)
  })
}
