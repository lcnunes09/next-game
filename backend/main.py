import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, HTTPException, status, Security
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from config import get_settings
from services import http_identity
from api import platforms as platforms_api, igdb, hltb, library, recommendations, users, llm_router, stats, chat_sessions, dataset, master_db, catalog, reviews, profile, wrap_up, export, achievements

settings = get_settings()

# Uvicorn only installs handlers for its own loggers ("uvicorn",
# "uvicorn.access"); the root logger gets none, so an INFO record from
# api.*/tasks.*/llm.* has nowhere to go without this — `docker compose
# logs backend` would never show a single api./llm. line despite the
# setLevel calls below. basicConfig is a no-op if a root handler already
# exists.
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
logging.getLogger("api").setLevel(logging.INFO)
logging.getLogger("tasks").setLevel(logging.INFO)
# The LLM client's grounding-guard drop stats and the nudge's chosen
# reasons are INFO lines — the whole point of being able to see them.
logging.getLogger("llm").setLevel(logging.INFO)

security = HTTPBearer(auto_error=False)


def verify_api_key(credentials: HTTPAuthorizationCredentials = Security(security)):
    if not credentials or credentials.credentials != settings.api_secret_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
        )
    return credentials.credentials


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Without an embedder service (EMBEDDER_URL unset), loads the
    # sentence-transformer model once per worker at boot instead of stalling
    # the first Discover/taste-profile request. The load reads files baked into
    # the image and never calls the Hugging Face Hub (specs/model-lifecycle.md),
    # so it takes seconds. With the service, no API process holds the model, so
    # there is nothing to warm and an idle model stays unloaded. A failure is
    # logged and never fatal: /health stays about "this process accepts
    # requests", not about any model being in memory.
    try:
        from services.embeddings import get_embedder, is_remote
        if not is_remote():
            get_embedder()
    except Exception:
        logging.getLogger("services.embeddings").warning(
            "Embedding model warmup failed at startup — will lazy-load on first use", exc_info=True
        )
    _startup_token_check()
    _startup_call_limits_check()
    yield


#: Counts from the last token check (never a token or a key), shown by /health.
_token_state: dict | None = None


def run_token_check(db) -> None:
    """
    Count stored platform tokens by state and log the result. Never raises and
    never stops the app (specs/token-encryption.md): a lost key means "reconnect
    needed" for those accounts, not a failed start.
    """
    global _token_state
    log = logging.getLogger("services.token_crypto")
    try:
        from services import token_crypto

        counts = token_crypto.count_token_states(db)
    except Exception:
        log.warning("Token check could not run", exc_info=False)
        _token_state = None
        return
    _token_state = counts
    if counts["plain"]:
        log.warning("%d platform token(s) are not encrypted yet. Run: next-game encrypt-tokens", counts["plain"])
    if counts["unreadable"]:
        log.warning(
            "%d platform token(s) cannot be read with the current key (%s); those accounts need to be linked again",
            counts["unreadable"], counts["key"],
        )
    log.info("Token check: %s", counts)


def _startup_call_limits_check() -> None:
    from services import call_policy

    call_policy.check_settings()


def _startup_token_check() -> None:
    try:
        from database import SessionLocal

        db = SessionLocal()
        try:
            run_token_check(db)
        finally:
            db.close()
    except Exception:
        logging.getLogger("services.token_crypto").warning("Token check could not run", exc_info=False)


app = FastAPI(
    title="NextGame API",
    version=http_identity.APP_VERSION,
    description="Personal gaming companion — Steam library enrichment & recommendations",
    lifespan=lifespan,
)

# Compress responses ≥ 1 KB. Level 6 instead of the library default 9: on the
# 700 KB library list it takes about half the CPU for a payload 3% larger.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(users.router, prefix="/api/users", tags=["users"], dependencies=[Depends(verify_api_key)])
app.include_router(library.router, prefix="/api/library", tags=["library"], dependencies=[Depends(verify_api_key)])
app.include_router(recommendations.router, prefix="/api/recommendations", tags=["recommendations"], dependencies=[Depends(verify_api_key)])
app.include_router(llm_router.router, prefix="/api/llm", tags=["llm"], dependencies=[Depends(verify_api_key)])
app.include_router(stats.router, prefix="/api/stats", tags=["stats"], dependencies=[Depends(verify_api_key)])
app.include_router(achievements.router, prefix="/api/achievements", tags=["achievements"], dependencies=[Depends(verify_api_key)])
app.include_router(wrap_up.router, prefix="/api/wrap-up", tags=["wrap-up"], dependencies=[Depends(verify_api_key)])
app.include_router(export.router, prefix="/api/export", tags=["export"], dependencies=[Depends(verify_api_key)])
app.include_router(chat_sessions.router, prefix="/api/chats", tags=["chats"], dependencies=[Depends(verify_api_key)])
app.include_router(dataset.router, prefix="/api/dataset", tags=["dataset"], dependencies=[Depends(verify_api_key)])
app.include_router(master_db.router, prefix="/api/master-db", tags=["master-db"], dependencies=[Depends(verify_api_key)])
app.include_router(catalog.router, prefix="/api/catalog", tags=["catalog"], dependencies=[Depends(verify_api_key)])
app.include_router(reviews.router, prefix="/api/reviews", tags=["reviews"], dependencies=[Depends(verify_api_key)])
app.include_router(profile.router, prefix="/api/profile", tags=["profile"], dependencies=[Depends(verify_api_key)])
app.include_router(platforms_api.router, prefix="/api/platforms", tags=["platforms"], dependencies=[Depends(verify_api_key)])
# The OAuth callback is reached by the user's browser, redirected from Microsoft,
# so it cannot carry the API key. It verifies a signed state parameter instead.
app.include_router(platforms_api.public_router, prefix="/api/platforms", tags=["platforms"])

# Internal enrichment endpoints (called by Celery tasks — same secret)
app.include_router(igdb.router, prefix="/internal/igdb", tags=["internal"], dependencies=[Depends(verify_api_key)])
app.include_router(hltb.router, prefix="/internal/hltb", tags=["internal"], dependencies=[Depends(verify_api_key)])


@app.get("/health")
def health():
    body: dict = {"status": "ok"}
    if _token_state is not None:
        body["tokens"] = _token_state
    return body
