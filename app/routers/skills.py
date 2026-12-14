
from fastapi import APIRouter, Depends, HTTPException, Query

from app.auth.security import require_deployer
from app.core.config import Settings, get_settings
from app.services.providers.base import ProviderError
from app.services.providers.factory import make_provider
from app.services.skill_manager.skill_registry import SkillRegistry, get_shared_registry

router = APIRouter()


def get_registry(
    settings: Settings = Depends(get_settings),
) -> SkillRegistry:
    # Shared across requests; reloaded only when files under skills/ change.
    return get_shared_registry(settings.content_dir)


@router.get("/skills/catalog")
def list_skills(
    registry: SkillRegistry = Depends(get_registry),
):
    return {
        "total": registry.count(),
        "skills": registry.list_skills(),
        "invalid": registry.errors,
    }


@router.get("/skills/catalog/search")
def search_skills(
    q: str = Query(..., min_length=1),
    registry: SkillRegistry = Depends(get_registry),
):
    results = registry.search(q)

    return {
        "query": q,
        "total": len(results),
        "skills": results,
    }


@router.get("/skills/catalog/{skill_id}")
def get_skill(
    skill_id: str,
    registry: SkillRegistry = Depends(get_registry),
):
    skill = registry.get_skill(skill_id)

    if skill is None:
        raise HTTPException(404, "Skill not found")

    return {
        "id": skill["id"],
        "name": skill["name"],
        "description": skill["description"],
        "metadata": skill["metadata"],
        "files": registry.files(skill_id),
    }


@router.get("/skills/catalog/{skill_id}/instructions")
def get_skill_instructions(
    skill_id: str,
    registry: SkillRegistry = Depends(get_registry),
):
    skill = registry.get_skill(skill_id)

    if skill is None:
        raise HTTPException(404, "Skill not found")

    return {
        "id": skill["id"],
        "instructions": skill["instructions"],
    }


@router.post("/skills/provider/sync", dependencies=[Depends(require_deployer)])
def sync_skills_to_provider(
    registry: SkillRegistry = Depends(get_registry),
    settings: Settings = Depends(get_settings),
):
    """Push new or changed skills from the skills directory to the configured LLM provider.
    Idempotent: unchanged skills are skipped. Optional: runs also sync the skills they use."""
    try:
        result = make_provider(settings).sync_skills(registry)
    except ProviderError as e:
        raise HTTPException(502, str(e))
    return {"provider": settings.llm_provider, **result.to_dict()}
