# Spec: NotebookLM Knowledge Base Export

> **Status**: `done`
> **Area**: `full-stack`
> **Last updated**: 2026-12-29

---

## 1. Problem / motivation

NextGame stores a rich personal gaming record across Steam, PlayStation, Xbox, and Nintendo Switch—libraries, playtimes, achievements/trophies, ratings, verbatim notes and reviews, taste questionnaire answers, inferred patterns, recommendation history and feedback, and AI chat conversations—plus documentation of the recommendation pipeline itself. There is currently no way to export this combined knowledge base as clean, secret-free Markdown suitable for uploading directly to NotebookLM, either from the command line or on demand inside the app.

---

## 2. Requirements

### Must-have
- [x] Generate clean, well-structured Markdown covering five sections:
  1. Project Overview & Site Content (purpose, architecture, connected platforms without IDs/tokens, website routes/features, recommendation scoring/weights/RAG/heuristics, evolving specs summary)
  2. My Gaming Library & Play History (all platforms: summary stats first, compact status-grouped tables, achievements/trophies, verbatim notes and written reviews, wishlist)
  3. Taste Profile & Preferences (questionnaire, verbatim taste description, sliders, custom glossary, inferred taste profile, feedback drivers, library patterns, factual loved vs disliked/abandoned comparison)
  4. Recommendation History & Feedback (saved recommendations with scores/reasons, explicit feedback, delivery/interaction/outcome summary)
  5. Chat History (chronological threads with verbatim turns and attached thumbs/corrections)
- [x] Strict privacy and secret scrubbing: never include API keys, OAuth tokens, refresh tokens, session cookies, passwords, database connection strings, `.env` values, emails, or platform account IDs.
- [x] No bloat: exclude lockfiles, `node_modules`, compiled bundles, base64 images, and raw CSS/boilerplate.
- [x] Preserve personal notes, written reviews, tags, and chat messages verbatim.
- [x] Automatically split output into `next-game-notebook-export-part1.md`, `part2.md`, etc. along clean Markdown boundaries when total size exceeds ~500 KB (`512,000` bytes).
- [x] Provide a re-runnable standalone CLI script (`scripts/export_for_notebook.py`) and root `package.json` command (`npm run export:notebook`) writing to `exports/`.
- [x] Add an on-demand real-time export card in Settings (`ProfileTab`) with a progress bar (`<Progress>`), stage label, percentage, resume-on-reload polling, summary counts, and direct `.md` download (single file or individual parts + download all).
- [x] Gitignore `exports/` so personal library/chat exports are never committed.

### Nice-to-have
- [ ] Optional selection of individual sections to include in the export.
- [ ] Direct ZIP archive download for multi-part exports.

### Out of scope
- Database schema changes or migrations.
- Automatic uploads to Google Drive or NotebookLM APIs.
- Exporting raw community Steam review dumps (`game_reviews`) or binary embeddings.

---

## 3. Architectural considerations

| Decision | Option A | Option B | Chosen | Reason |
|---|---|---|---|---|
| Export builder location | Duplicate logic in CLI script and backend API | Shared builder in `backend/services/notebook_export.py` | B | Single source of truth for sections, sanitization, and splitting; both CLI and FastAPI call it directly |
| Job progress & payload storage | In-memory dict only | Redis with 15-min TTL + thread-safe in-memory fallback | B | Production runs 4 uvicorn workers behind FastAPI; Redis shares live progress and download payload across workers without needing a DB migration |
| Browser download transport | Stream raw `text/markdown` through Next.js proxy | Return JSON payload (`NotebookExportPayloadRead`) and build `.md` Blob downloads in browser | B | Existing `frontend/app/api/proxy/[...path]/route.ts` assumes JSON responses; keeping JSON avoids modifying the proxy layer and supports multi-part `.md` downloads cleanly |
| File storage on server | Persist generated exports in `exports/` from API requests | Keep API-triggered exports ephemeral in Redis (15 min TTL); CLI writes `exports/` | B | Avoids accumulating personal data snapshots in Docker volumes while still giving the CLI a predictable local output folder |
| Secret & PII protection | Regex scrub only | Never query secret columns + exact Settings/account-ID scrub + regex scrub | B | Defense in depth ensures credentials and account IDs never enter the Markdown even if echoed inside a chat message or note |

**Constraints and security considerations:**
- Queries must remain compatible with both PostgreSQL (production) and SQLite (pytest suite) — avoid Postgres-only SQL functions.
- Never select `PlatformAccount.oauth_token` or `User.profile_url`/`avatar_url` when building export content; fetch `PlatformAccount.platform_user_id` only in a dedicated redaction set so it is scrubbed if it ever appears in text.
- Redis keys are scoped per `user.id` and expire after 900 seconds.

---

## 4. Implementation plan

### Phase 1 — Core export service & standalone CLI script

**Goal**: Provide a reusable, sanitized, chunking Markdown exporter and a re-runnable CLI command that writes `exports/next-game-notebook-export.md` (or parts).

**Changes**:
- `.gitignore` — ignore `exports/`.
- `backend/services/notebook_export.py` — export dataclasses, progress callback, five section builders, `sanitize_export_text`, `split_markdown_parts`, `build_notebook_export`.
- `scripts/export_for_notebook.py` — standalone CLI with terminal progress bar and `--output-dir`, `--max-bytes`, `--user-id`.
- `package.json` — add `export:notebook` script.

**Test plan**:
- Unit: `backend/tests/unit/services/test_notebook_export.py` covering all 5 sections, multi-platform stats, verbatim notes/reviews/chats, secret/PII scrubbing, part splitting, and monotonic progress callbacks.

### Phase 2 — Backend real-time export API

**Goal**: Expose authenticated async start/status/download endpoints backed by Redis with in-memory fallback.

**Changes**:
- `backend/schemas.py` — add `NotebookExportFileMeta`, `NotebookExportSummary`, `NotebookExportStatusRead`, `NotebookExportFileContent`, `NotebookExportPayloadRead`.
- `backend/api/export.py` — `POST /api/export/notebook/start`, `GET /api/export/notebook/status`, `GET /api/export/notebook/download`.
- `backend/main.py` — register `export.router` under `/api/export` with `verify_api_key`.

**Test plan**:
- Integration: `backend/tests/integration/api/test_export.py` covering auth, start/poll/download lifecycle, duplicate-run guard, and 404 before export exists.

### Phase 3 — Settings UI with live progress bar

**Goal**: Let the user trigger a real-time export from Settings, watch progress, and download the generated Markdown file(s).

**Changes**:
- `frontend/lib/api.ts` — typed API client functions and interfaces for notebook export.
- `frontend/components/settings/NotebookExportCard.tsx` — card using `Card`, `SectionHeader`, `Button`, and `Progress`.
- `frontend/app/(app)/settings/tabs/ProfileTab.tsx` — render `NotebookExportCard`.

**Test plan**:
- Unit: `frontend/tests/unit/components/NotebookExportCard.test.tsx` covering idle, running progress polling, single & multi-part downloads, resume-on-mount, and error/retry states.

---

## 5. Open questions

- None currently; all requirements are satisfied without schema changes or external dependencies.

---

## 6. Change log

| Date | Change | Author |
|---|---|---|
| 2026-12-29 | Initial spec covering core exporter, CLI script, async API, and Settings UI | Agent |
| 2026-12-29 | Completed implementation, tests, quality gates, and initial 334-game export | Agent |
