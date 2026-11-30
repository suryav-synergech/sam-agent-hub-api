"""UI-facing agent endpoints. Registered BEFORE the generic content router so
GET /agents and GET /agents/{id} return Agent objects (what the Angular UI expects).
PUT/DELETE /agents/{name} still fall through to the generic content router."""
from fastapi import APIRouter, Depends, HTTPException

from app.auth.security import require_reader
from app.core.config import Settings, get_settings
from app.models.agent import Agent
from app.services import agent_service
from app.services.content_store import ContentStore

router = APIRouter()


def _store(settings: Settings = Depends(get_settings)) -> ContentStore:
    return ContentStore(settings.content_dir)


@router.get("/agents", response_model=list[Agent], dependencies=[Depends(require_reader)])
def list_agents(store: ContentStore = Depends(_store)):
    return agent_service.list_agents(store)


@router.get("/agents/{agent_id}", response_model=Agent, dependencies=[Depends(require_reader)])
def get_agent(agent_id: str, store: ContentStore = Depends(_store)):
    try:
        agent = agent_service.get_agent(store, agent_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if agent is None:
        raise HTTPException(404, "Not found")
    return agent
