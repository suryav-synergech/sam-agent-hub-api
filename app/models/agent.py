from typing import Literal

from pydantic import BaseModel

AgentStatus = Literal["online", "offline", "busy", "error"]


class Agent(BaseModel):
    """Shape the Angular UI expects (src/app/core/models/agent.model.ts)."""

    id: str
    name: str
    description: str | None = None
    status: AgentStatus
    version: str | None = None
    lastSeenAt: str | None = None  # ISO 8601
