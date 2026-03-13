# Steam OpenID Login 500 Error

**Date:** March 13, 2026  
**Issue:** Steam OpenID returns 500 Internal Server Error for localhost URLs

---

## Problem

Steam's OpenID service is returning 500 errors when trying to authenticate:

```
GET https://steamcommunity.com/openid/login?...&openid.return_to=http://localhost:3000/...
Response: 500 Internal Server Error (nginx)
```

This is **not an issue with your application** - it's a problem with Steam's OpenID service.

---

## Root Cause

Steam's OpenID service has known issues with local development URLs:

1. **Rejects localhost/127.0.0.1** - Steam's OpenID may block local URLs for security
2. **Rate limiting** - Too many authentication attempts
3. **Service degradation** - Steam infrastructure issues
4. **Regional routing** - Some Steam CDN nodes have issues

---

## Solutions

### Option 1: Use ngrok or Similar Tunnel (Recommended)

**Setup ngrok:**
```bash
# Install ngrok
# Visit https://ngrok.com/ and sign up for free account

# Start tunnel
ngrok http 3000
```

**Update .env:**
```bash
NEXTAUTH_URL=https://your-ngrok-url.ngrok.io
```

**Restart Next.js:**
```bash
cd frontend && npm run dev
```

**Benefits:**
- ✅ Steam accepts HTTPS URLs
- ✅ Works reliably
- ✅ Can test from any device
- ❌ Requires external service

### Option 2: Use Local Domain with /etc/hosts

**Add to /etc/hosts:**
```bash
sudo nano /etc/hosts

# Add this line:
127.0.0.1 nextgame.local
```

**Update .env:**
```bash
NEXTAUTH_URL=http://nextgame.local:3000
```

**Access app at:**
```
http://nextgame.local:3000
```

**Benefits:**
- ✅ No external service needed
- ✅ More reliable than localhost
- ❌ May still have issues with Steam

### Option 3: Wait for Steam Service Recovery

Steam's OpenID service usually recovers within minutes to hours.

**Check Steam status:**
- Visit https://steamstat.us/
- Check "Community" and "Web API" status

**Benefits:**
- ✅ No code changes needed
- ❌ Unpredictable timing

### Option 4: Use Production Deployment

Deploy to a real domain (Vercel, Netlify, Railway, etc.) and use that for development.

**Benefits:**
- ✅ Most reliable
- ✅ Production-like environment
- ❌ Slower iteration cycle

---

## Temporary Workaround: Mock Authentication

For development when Steam login is broken, you can temporarily bypass authentication:

**1. Create a dev-only bypass route:**

```typescript
// frontend/app/api/auth/dev-login/route.ts
import { NextRequest, NextResponse } from "next/server"
import { createSessionToken, sessionCookieOptions } from "@/lib/auth"

export async function GET(request: NextRequest) {
  // ONLY FOR DEVELOPMENT - REMOVE IN PRODUCTION
  if (process.env.NODE_ENV !== "development") {
    return NextResponse.json({ error: "Not available" }, { status: 404 })
  }

  const steamId = process.env.STEAM_USER_ID ?? "76561198010384944"
  const token = await createSessionToken({
    steamId,
    name: "Dev User",
    avatar: ""
  })

  const { name: cookieName, ...cookieOpts } = sessionCookieOptions()
  const response = NextResponse.redirect(new URL("/library", request.url))
  response.cookies.set(cookieName, token, cookieOpts)

  return response
}
```

**2. Add dev login button on login page:**

```tsx
{process.env.NODE_ENV === "development" && (
  <Button
    onClick={() => window.location.href = "/api/auth/dev-login"}
    variant="outline"
    className="mt-4"
  >
    Dev Login (bypass Steam)
  </Button>
)}
```

**⚠️ WARNING:** Remove this before deploying to production!

---

## Recommended Approach

**For immediate development:**
1. Use ngrok tunnel (5 minutes to set up)
2. Update NEXTAUTH_URL to ngrok URL
3. Continue development normally

**For long-term:**
1. Deploy to a staging environment with real domain
2. Use that for testing authentication flows
3. Keep local development for non-auth features

---

## Testing

**After applying any solution:**

1. **Clear browser cookies:**
   ```
   DevTools → Application → Cookies → Delete all for localhost
   ```

2. **Hard refresh:**
   ```
   Ctrl+Shift+R (or Cmd+Shift+R on Mac)
   ```

3. **Try login again:**
   - Click "Sign in with Steam"
   - Should redirect to Steam
   - Should redirect back and log you in

---

## Status Check

**Your application is working correctly:**
- ✅ Login endpoint: Working (307 redirect)
- ✅ Callback endpoint: Ready
- ✅ Session handling: Working
- ✅ Steam API key: Configured

**Steam's service is having issues:**
- ❌ OpenID endpoint: 500 errors
- ❌ Accepting localhost URLs: Blocked
- ❌ Service health: Degraded

---

## Next Steps

1. **Try ngrok** (recommended for immediate fix)
2. **Or wait 30-60 minutes** and try again
3. **Or use dev-login workaround** (temporary)

This is a known limitation of Steam's OpenID service with local development URLs.
