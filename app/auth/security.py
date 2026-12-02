"""Bearer-token auth.

Placeholder until Entra ID SSO is added: two static tokens map to two roles.
  - deployer: the CI/CD pipeline; may write content (PUT/DELETE).
  - user:     UI users; may read content and run agents.
Replace `_resolve_role` with JWT validation later; the dependencies stay the same.
"""
import secrets

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings

_bearer = HTTPBearer(auto_error=False)


def _resolve_role(token: str, settings: Settings) -> str | None:
    if settings.deployer_token and secrets.compare_digest(token, settings.deployer_token):
        return "deployer"
    if settings.user_token and secrets.compare_digest(token, settings.user_token):
        return "user"
    return None


def current_role(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    settings: Settings = Depends(get_settings),
) -> str:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token")
    role = _resolve_role(creds.credentials, settings)
    if role is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid token")
    return role


def require_reader(role: str = Depends(current_role)) -> str:
    return role  # both roles may read


def require_writer(role: str = Depends(current_role)) -> str:
    """Both roles may edit skill content from the UI (until SSO adds finer roles)."""
    return role


def require_deployer(role: str = Depends(current_role)) -> str:
    if role != "deployer":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Deployer role required")
    return role
