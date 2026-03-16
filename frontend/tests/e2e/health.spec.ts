/**
 * Health check test — verifies the application is running correctly.
 * This test should fail if any critical service is down or misconfigured.
 */
import { test, expect } from "@playwright/test"

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000"

test.describe("Application Health Check", () => {
  test("backend API should be healthy", async ({ request }) => {
    const response = await request.get(`${BACKEND_URL}/health`)
    expect(response.ok()).toBeTruthy()
    expect(response.status()).toBe(200)
    
    const data = await response.json()
    expect(data).toHaveProperty("status", "ok")
  })

  test("frontend should serve login page", async ({ page }) => {
    await page.goto("/")
    
    // Should redirect to login or show login page
    await expect(page).toHaveURL(/\/(login)?/)
    
    // Should have NextGame branding (case-insensitive, may have space)
    await expect(page.getByText(/next.*game/i)).toBeVisible({ timeout: 10000 })
  })

  test("frontend should serve static assets", async ({ page }) => {
    await page.goto("/")
    
    // Check that CSS is loaded (page should not be unstyled)
    const bodyClass = await page.locator("body").getAttribute("class")
    expect(bodyClass).toBeTruthy()
    
    // Check that fonts are loaded
    const fontFamily = await page.locator("body").evaluate((el) => 
      window.getComputedStyle(el).fontFamily
    )
    expect(fontFamily).toBeTruthy()
  })

  test("backend API should reject requests without auth", async ({ request }) => {
    const response = await request.get(`${BACKEND_URL}/api/users`)
    
    // Should return 404 (route not found without auth) or 401/403
    expect([401, 403, 404]).toContain(response.status())
  })

  test("backend API should accept requests with valid auth", async ({ request }) => {
    const apiKey = process.env.API_SECRET_KEY
    if (!apiKey) {
      test.skip()
      return
    }
    
    const response = await request.get(`${BACKEND_URL}/api/library/76561198010384944`, {
      headers: {
        "Authorization": `Bearer ${apiKey}`
      }
    })
    
    // Should return 200 or 404 (user not found), but not 401/403
    expect([200, 404]).toContain(response.status())
  })

  test("database should be accessible", async ({ request }) => {
    const apiKey = process.env.API_SECRET_KEY
    if (!apiKey) {
      test.skip()
      return
    }
    
    // Try to fetch library (tests DB connection)
    const response = await request.get(`${BACKEND_URL}/api/library/76561198010384944`, {
      headers: {
        "Authorization": `Bearer ${apiKey}`
      }
    })
    
    // Should return 200 or 404, not 500
    expect(response.status()).toBeLessThan(500)
  })

  test("frontend proxy should forward to backend", async ({ page, context }) => {
    // Mock a session cookie to bypass auth
    await context.addCookies([{
      name: "ng_session",
      value: "mock-session-for-health-check",
      domain: "localhost",
      path: "/",
      httpOnly: true,
      secure: false,
      sameSite: "Lax",
    }])

    // Try to access an API endpoint through the proxy
    const response = await page.goto("/api/proxy/users")
    
    // Should either return data or 401 (but not 500 or connection error)
    expect(response?.status()).toBeLessThan(500)
  })

  test("critical pages should render without errors", async ({ page }) => {
    await page.goto("/")
    
    // Should not have any console errors during initial load
    const errors: string[] = []
    page.on("console", msg => {
      if (msg.type() === "error") {
        errors.push(msg.text())
      }
    })
    
    await page.waitForLoadState("networkidle")
    
    // Filter out known non-critical errors (like React DevTools message)
    const criticalErrors = errors.filter(err => 
      !err.includes("React DevTools") && 
      !err.includes("Download the React DevTools")
    )
    
    expect(criticalErrors).toHaveLength(0)
  })

  test("insights page should not return 500 error", async ({ page }) => {
    const response = await page.goto("/insights")
    
    // Should redirect to login (not 500 error)
    expect(response?.status()).toBeLessThan(500)
  })

  test("all Docker services should be running", async ({ request, baseURL }) => {
    // Test backend
    const backend = await request.get(`${BACKEND_URL}/health`)
    expect(backend.ok()).toBeTruthy()
    
    // Test frontend (via redirect check)
    const frontend = await request.get(baseURL!)
    expect(frontend.status()).toBeLessThan(500)
    
    // Test database (via backend API health check)
    const health = await request.get(`${BACKEND_URL}/health`)
    expect(health.ok()).toBeTruthy()
    const data = await health.json()
    expect(data.status).toBe("ok")
  })
})
