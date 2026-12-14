import logging
from contextlib import asynccontextmanager

from app.routers import skills
from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.routers import agents, content, programs
from app.services.git_sync import GitSyncError, make_git_sync
from app.routers import agents, content, programs, submissions

settings = get_settings()
log = logging.getLogger("uvicorn.error")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Warm-up only: clone the content repo now so the first save is fast. A failure is logged,
    not fatal: reads keep working and each save retries the clone and reports its own error."""
    git = make_git_sync(settings)
    if git is not None:
        try:
            git.ensure_repo()
        except GitSyncError as e:
            log.error("Git commits are enabled but the repo is not ready: %s", e)
    yield


app = FastAPI(
    title="SAM Agent Hub API",
    lifespan=lifespan,
    version=settings.app_version,
    docs_url=f"{settings.api_prefix}/docs",
    openapi_url=f"{settings.api_prefix}/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["meta"])
def health():
    """Unprefixed so load balancers / probes can hit it directly."""
    return {"status": "ok"}


# Everything the UI and pipeline call lives under API_PREFIX (default /api),
# matching the Angular app's apiBaseUrl '/api'.
api = APIRouter(prefix=settings.api_prefix)


@api.get("/version", tags=["meta"])
def version():
    return {"version": settings.app_version, "env": settings.app_env}


# Order matters: agents and programs first (UI-shaped routes), then the generic /{kind}/... routes.
api.include_router(agents.router, tags=["agents"])
api.include_router(programs.router, tags=["programs"])
api.include_router(submissions.router, tags=["submissions"])
api.include_router(skills.router, tags=["skills"])
api.include_router(content.router, tags=["content"])
app.include_router(api)
