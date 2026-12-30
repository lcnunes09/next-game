# Master Game Database Ingestion

**Status**: done  
**Created**: 2026-03-14  
**Owner**: bo-katan

---

## Problem / Motivation

The current discover recommendations use IGDB's top-rated games, which includes:
- DLC and expansions (not full games)
- Adult content (erotic games)
- Poorly-documented games (missing genres/themes)
- Platform bias (mostly Steam games)

**Goal**: Build a curated master game database of 10,000-15,000 high-quality games from all platforms (Steam, PlayStation, Xbox, Nintendo, PC-only) that can be used for discover recommendations.

---

## Requirements

### Must-Have
- [x] Ingest ~5,500 quality games from IGDB with quality filters (actual IGDB availability)
- [x] Resume capability: can stop and restart without duplicates
- [x] Clear progress tracking: current batch, total batches, games ingested
- [x] Persist progress across application restarts (Redis-backed)
- [x] Quality filters: main games only, no adult content, good ratings, modern releases
- [x] Platform-agnostic: include console exclusives (e.g., Ghost of Yotei)
- [x] Deduplication by igdb_id (primary) and steam_appid (secondary)

### Nice-to-Have
- Pause/cancel button (not just resume)
- Estimated time remaining
- Show sample of recently added games
- Error tracking (games that failed to ingest)

### Out of Scope (for this phase)
- HLTB enrichment (implement later, on-demand)
- Steam reviews fetching (implement later, on-demand)
- New releases sync (implement later, periodic)
- Manual game addition/removal

---

## Architectural Considerations

### Decision 1: Data Source

| Option | Pros | Cons | Chosen? |
|--------|------|------|---------|
| IGDB API | Multi-platform, 355k games, free, 4 req/s | Includes low-quality games, needs filtering | ✅ YES |
| Steam 250 | Community-curated, quality-guaranteed | Steam-only, no console exclusives | ❌ NO |
| RAWG API | Good moderation, 500k games | 20k req/month limit, requires attribution | ❌ NO |
| GOG Database | Manually curated, no shovelware | Only 5k games, PC-only | ❌ NO |

**Reason**: IGDB is the only source with comprehensive multi-platform coverage. We'll apply strict quality filters to get curated results.

### Decision 2: Progress Tracking

| Option | Pros | Cons | Chosen? |
|--------|------|------|---------|
| Redis key-value | Simple, fast, survives restarts | Lost if Redis restarts | ✅ YES |
| Database table | Permanent, queryable | Slower, more complex | ❌ NO |
| In-memory dict | Simple | Lost on restart | ❌ NO |

**Reason**: Redis with persistence (RDB snapshots) is the sweet spot - fast, survives app restarts, and we already use Redis.

### Decision 3: Deduplication Strategy

| Option | Pros | Cons | Chosen? |
|--------|------|------|---------|
| Check DB before insert | Prevents duplicates | Slow (query per game) | ❌ NO |
| Batch check + upsert | Fast, handles duplicates | More complex | ✅ YES |
| Unique constraint | Database-enforced | Errors on duplicate | ❌ NO |

**Reason**: Batch check existing igdb_ids, then upsert only new/updated games. Fast and reliable.

### Decision 4: Task Management

| Option | Pros | Cons | Chosen? |
|--------|------|------|---------|
| Single long-running task | Simple | Can't pause, hard to monitor | ❌ NO |
| Batch tasks (one per 500) | Resumable, clear progress | More complex | ✅ YES |
| Streaming task | Real-time updates | Complex, overkill | ❌ NO |

**Reason**: Process in batches, store progress after each batch. Natural resume points.

---

## Implementation Plan

### Phase 1: Backend Infrastructure (this PR)

**Tasks:**
1. Create `ingest_master_database_task` Celery task
   - Fetches games from IGDB in batches of 500
   - Applies quality filters (rating >= 70, category = 0, etc.)
   - Stores progress in Redis: `master_db_progress` → `{current_batch}:{total_batches}:{games_count}`
   - Deduplicates by igdb_id
   - Can resume from last completed batch

2. Create API endpoints:
   - `GET /api/master-db/status` → current progress
   - `POST /api/master-db/start` → start/resume ingestion
   - `POST /api/master-db/cancel` → stop ingestion (optional)

3. Update `services/igdb_catalog.py`:
   - Extract quality filter logic into reusable function
   - Add batch fetching with resume capability
   - Add deduplication logic

**Test Plan:**
- Start ingestion, verify progress updates
- Stop application, restart, verify resume works
- Check no duplicate games are created
- Verify quality filters (no DLC, no adult content)

### Phase 2: Frontend UI (this PR)

**Tasks:**
1. Create `MasterDatabaseSection` component in Settings
   - Shows total games, enrichment stats
   - Progress bar with batch count
   - Start/Resume button (disabled if running)
   - Polls status every 3 seconds while running

2. Update Settings page:
   - Replace "AI Dataset" tab with "Master Database"
   - Show clear stats: total games, HLTB %, reviews %
   - Add ingestion progress UI

**Test Plan:**
- Start ingestion from UI, verify progress updates
- Refresh page, verify progress persists
- Complete ingestion, verify button disables

---

## Data Model

### Redis Keys

```
master_db_progress → "batch:total:count" or "complete" or "idle"
  Example: "15:30:7500" = batch 15 of 30, 7500 games ingested

master_db_last_batch → "14" (last completed batch number)
```

### IGDB Query

```
fields id,name,summary,cover.url,genres.name,themes.name,game_modes.name,
       platforms.name,player_perspectives.name,involved_companies.company.name,
       involved_companies.developer,involved_companies.publisher,
       rating,rating_count,aggregated_rating,first_release_date,
       external_games.uid,external_games.category,category,age_ratings.rating;

where 
  category = 0 &                              // Main games only
  themes != (42) &                            // No Erotic content  
  rating >= 70 &                              // Quality threshold
  rating_count >= 20 &                        // Meaningful sample
  genres != null &                            // Must have metadata
  first_release_date >= 1262304000;           // Released after 2010-01-01

sort rating desc;
limit 500; offset {batch * 500};
```

---

## Open Questions

1. ✅ **Should we delete existing catalog games?** → YES, already done (4,950 deleted)
2. ✅ **What quality threshold?** → rating >= 70, rating_count >= 20
3. ✅ **How far back in time?** → 2010+ (modern games)
4. ⏳ **Should we include platforms field?** → YES (for filtering console exclusives)
5. ⏳ **Batch size?** → 500 (IGDB limit)
6. ⏳ **Total batches?** → 30 (15,000 games)

---

## Change Log

**2026-03-14**: Initial spec created. Defined architecture for master game database with quality filters, progress tracking, and resume capability.

**2026-03-14**: Updated target from 15,000 to ~5,500 games based on actual IGDB availability. Filters: rating≥60, rating_count≥10, cover!=null, themes!=(42). IGDB category field not populated, removed from query. Actual available games: ~5,500 (tested up to offset 10,000).

**2026-03-14**: Spec marked as `done` — both phases implemented and shipped. Backend task with Redis progress tracking, frontend UI with progress bar and resume capability, all integrated into Settings page.

**2026-12-29**: Fixed Redis logical DB mismatch (aligned `ingest_master_database_task` with the API on Redis DB 0 via `safe_redis_from_url(settings.redis_url)`), added explicit `"idle"` and `"held_back"` status handling, added `master_db_cancelled` flag so manual Cancel pauses auto-resume without losing `master_db_last_batch`, extended TTLs (`7d` for `master_db_last_batch`, `30d` for `"complete"`), and added rate-limit-safe background auto-resume via Celery Beat (`auto-resume-master-database` every 30 min at `:10` and `:40`, gated on IGDB credentials, non-cancelled state, and `call_policy` usage below `SLOWED_SHARE` 80% daily cap).
