from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.routers import agents, content, programs, submissions

settings = get_settings()

app = FastAPI(
    title="SAM Agent Hub API",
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
api.include_router(content.router, tags=["content"])
app.include_router(api)
