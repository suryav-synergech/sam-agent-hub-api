from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.routers import content

settings = get_settings()

app = FastAPI(title="SAM Agent Hub API", version=settings.app_version)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}


@app.get("/version", tags=["meta"])
def version():
    return {"version": settings.app_version, "env": settings.app_env}


# Content routes use /{kind}/..., so they are registered after the fixed routes.
app.include_router(content.router, tags=["content"])
