# Performance Issue #2: Library Not Loading (Celery Task Blocking)

**Date:** March 13, 2026  
**Issue:** Library page not loading, but performance metrics showed "fine"

---

## Problem

User reported library page not loading, but performance metrics appeared normal. Investigation revealed:

1. **API calls timing out** (503 errors after 285+ seconds)
2. **Successful calls taking 52-60+ seconds** to complete
3. **Performance panel didn't capture the failures** - only showed browser-side metrics
4. **Backend marked unhealthy** despite low CPU usage (1.43%)

---

## Root Cause

**Celery HLTB enrichment task blocking the backend:**

```
Task: enrich_hltb_task
Duration: 1294 seconds (21.5 minutes)
Records: 500 catalog games
```

### Why This Happened

1. **Discover feature added 4,934 catalog games** to the database
2. **HLTB enrichment task** was triggered to scrape HowLongToBeat.com for all catalog games
3. **Task runs synchronously** in batches of 500, taking ~21 minutes per batch
4. **Blocks database and external API access** while running
5. **Backend becomes unresponsive** during enrichment (503 timeouts)

### Why Performance Metrics Didn't Show It

The original `PerformancePanel` only collected **browser-side metrics**:
- ✅ Navigation timing (DNS, TCP, DOM)
- ✅ Web Vitals (FCP, LCP, CLS, TTFB)
- ✅ API call durations (from Performance API)
- ❌ **HTTP status codes** (503, 500, etc.)
- ❌ **Failed/timeout API calls**
- ❌ **Empty responses** (200 OK but no data)
- ❌ **Application-level errors**

---

## Evidence

### Frontend Logs (terminals/4.txt)

```
GET /api/proxy/library/76561198010384944?limit=500 503 in 285581ms  ← 4.75 min timeout!
GET /api/proxy/library/76561198010384944/sync-status 503 in 285586ms
GET /api/proxy/stats/76561198010384944 503 in 285591ms

GET /api/proxy/stats/76561198010384944 200 in 52420ms  ← 52 seconds!
GET /api/proxy/library/76561198010384944?limit=500 200 in 52424ms
GET /api/proxy/recommendations/76561198010384944?limit=20 200 in 60687ms  ← 60 seconds!
```

### Celery Logs

```
[20:33:00] Task enrich_hltb_task received
[20:53:21] Task enrich_hltb_task succeeded in 1294.33s: {'enriched': 500}
           ↑ 21.5 minutes to process 500 games!
```

### Database State

```sql
SELECT COUNT(*) FROM games WHERE steam_appid IS NULL;
-- Result: 4934 catalog games
```

---

## Fixes Applied

### 1. Enhanced Performance Panel ✅

**Added failure detection:**
- Track HTTP status codes (when available)
- Detect failed/timeout calls (duration > 30s with no data)
- Highlight failed calls in red with "(failed)" label
- Show "timeout" instead of "—" for size column
- Color-code status codes (red for 5xx, amber for 4xx, green for 2xx)

**Added recommendations:**
- Detect failed API calls and warn user
- Detect very slow calls (>30s) and suggest checking Celery
- Provide actionable guidance based on failure patterns

**File Changed:**
- `frontend/components/PerformancePanel.tsx`

### 2. Performance Panel Now Detects

| Scenario | Detection | Recommendation |
|----------|-----------|----------------|
| API timeout (>30s, no data) | `failed: true` | Check backend logs, ensure services running |
| Slow calls (800ms-30s) | `warn` rating | Add DB indexes or Redis caching |
| Very slow calls (>30s) | `bad` rating | Backend blocked by long tasks (check Celery) |
| HTTP 5xx errors | Red status code | Backend error, check logs |
| HTTP 4xx errors | Amber status code | Client error, check request |

---

## Recommended Long-term Fixes

### 1. Make HLTB Enrichment Non-Blocking ⚠️ HIGH PRIORITY

**Current:** Synchronous batch processing blocks backend
**Proposed:** Async task queue with rate limiting

```python
# backend/tasks/sync_tasks.py
@celery_app.task(bind=True, max_retries=3)
def enrich_hltb_single_game(self, game_id: int):
    """Enrich a single game with HLTB data. Rate-limited."""
    db = SessionLocal()
    try:
        game = db.query(Game).filter(Game.id == game_id).first()
        if game and not game.hltb_enriched_at:
            await enrich_game_hltb(game, db)
    finally:
        db.close()

@celery_app.task
def enrich_hltb_batch_async(game_ids: list[int]):
    """Queue individual enrichment tasks with rate limiting."""
    for game_id in game_ids:
        enrich_hltb_single_game.apply_async(
            args=[game_id],
            countdown=random.randint(1, 10)  # Spread load
        )
```

### 2. Add Celery Task Monitoring

**Add endpoint to check running tasks:**
```python
@router.get("/api/system/tasks")
def get_running_tasks():
    """Return currently running Celery tasks."""
    from celery import current_app
    inspect = current_app.control.inspect()
    active = inspect.active()
    return {
        "active_tasks": active,
        "workers": list(active.keys()) if active else []
    }
```

**Show in UI when tasks are blocking:**
```typescript
// Show banner when long tasks are running
if (runningTasks.includes("enrich_hltb_task")) {
  return (
    <Alert variant="warning">
      Background enrichment in progress. Library may load slowly.
      This will complete in ~{estimatedTime} minutes.
    </Alert>
  )
}
```

### 3. Add Circuit Breaker for External APIs

**Prevent cascading failures:**
```python
from circuitbreaker import circuit

@circuit(failure_threshold=5, recovery_timeout=60)
async def fetch_hltb_data(game_name: str):
    """Fetch HLTB data with circuit breaker."""
    # If 5 failures occur, stop trying for 60 seconds
    return await scrape_hltb(game_name)
```

### 4. Add Request Timeout Middleware

**Prevent indefinite hangs:**
```python
# backend/main.py
from starlette.middleware.base import BaseHTTPMiddleware
import asyncio

class TimeoutMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        try:
            return await asyncio.wait_for(call_next(request), timeout=30.0)
        except asyncio.TimeoutError:
            return JSONResponse(
                status_code=504,
                content={"detail": "Request timeout"}
            )

app.add_middleware(TimeoutMiddleware)
```

### 5. Separate Celery Worker for Heavy Tasks

**Current:** Single worker handles all tasks
**Proposed:** Dedicated worker for enrichment tasks

```yaml
# docker-compose.yml
celery-enrichment:
  build:
    context: ./backend
  command: celery -A tasks.celery_app worker -Q enrichment --loglevel=info --concurrency=1
  # ... other config

celery-general:
  build:
    context: ./backend
  command: celery -A tasks.celery_app worker -Q general --loglevel=info --concurrency=2
  # ... other config
```

```python
# Route tasks to appropriate queues
@celery_app.task(queue='enrichment')
def enrich_hltb_task():
    # Heavy task on dedicated worker
    pass

@celery_app.task(queue='general')
def sync_library_task():
    # Fast task on general worker
    pass
```

---

## Immediate Workaround

**Stop the enrichment task if library is blocked:**

```bash
# Check running tasks
docker compose exec celery celery -A tasks.celery_app inspect active

# Revoke long-running task
docker compose exec celery celery -A tasks.celery_app control revoke <task_id>

# Or restart Celery worker
docker compose restart celery
```

**Disable automatic HLTB enrichment:**
```python
# backend/api/recommendations.py
# Comment out this line in refresh_discover():
# enrich_hltb_task.delay()
```

---

## Testing the Fix

1. **Navigate to Library page**
2. **Open DevTools → Network tab**
3. **Check for failed/slow requests**
4. **Go to Settings → Performance**
5. **Click "Refresh"**
6. **Verify failed calls are highlighted in red**
7. **Check recommendations section for actionable guidance**

---

## Lessons Learned

1. **Performance metrics must capture application-level failures**, not just browser timing
2. **Long-running background tasks can block the entire backend** if not properly isolated
3. **External API scraping (HLTB) should be rate-limited and non-blocking**
4. **Circuit breakers are essential** for external dependencies
5. **Separate Celery workers** for heavy vs. light tasks prevents blocking
6. **Request timeouts** prevent indefinite hangs
7. **Monitoring running tasks** helps diagnose blocking issues

---

## Status

- ✅ Performance panel enhanced to detect failures
- ⚠️ HLTB enrichment still blocking (needs async refactor)
- ⚠️ No circuit breaker for external APIs
- ⚠️ No request timeout middleware
- ⚠️ Single Celery worker handles all tasks

**Next steps:** Implement async HLTB enrichment and separate Celery workers.
