"""UI-facing program endpoints. Registered BEFORE the generic content router,
otherwise /programs would be treated as an unknown content kind.

  GET /programs                            Program[]
  GET /programs/{id}                       Program
  GET /programs/{id}/skills/{kind}         SkillFile        kind = match | score
  GET /programs/{id}/agent                 AgentFile        the program's agent .yaml
  PUT /programs/{id}/skills/{kind}         SkillFile        body {content, baseEtag?}  (user or deployer)
      422 {code:"invalid", errors:[...]}  frontmatter missing/broken
      409 {code:"conflict"}               baseEtag no longer matches the file
"""
from fastapi import APIRouter, Depends, HTTPException

from app.auth.security import require_reader, require_writer
from app.core.config import Settings, get_settings
from app.models.agent import AgentFile
from app.models.program import Program, SkillFile, SkillKind, SkillUpdate
from app.services import agent_service, program_service
from app.services.git_sync import GitSyncError, make_git_sync
from app.services.content_store import ContentStore

router = APIRouter()


def _store(settings: Settings = Depends(get_settings)) -> ContentStore:
    return ContentStore(settings.content_dir)


@router.get("/programs", response_model=list[Program], dependencies=[Depends(require_reader)])
def list_programs(store: ContentStore = Depends(_store)):
    return program_service.list_programs(store)


@router.get("/programs/{program_id}", response_model=Program, dependencies=[Depends(require_reader)])
def get_program(program_id: str, store: ContentStore = Depends(_store)):
    try:
        program = program_service.get_program(store, program_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if program is None:
        raise HTTPException(404, "Not found")
    return program


@router.get(
    "/programs/{program_id}/agent",
    response_model=AgentFile,
    dependencies=[Depends(require_reader)],
)
def get_program_agent(program_id: str, store: ContentStore = Depends(_store)):
    try:
        agent = agent_service.get_program_agent(store, program_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if agent is None:
        raise HTTPException(404, "No agent file found for this program")
    return agent


@router.get(
    "/programs/{program_id}/skills/{kind}",
    response_model=SkillFile,
    dependencies=[Depends(require_reader)],
)
def get_skill(program_id: str, kind: SkillKind, store: ContentStore = Depends(_store)):
    try:
        skill = program_service.get_skill(store, program_id, kind)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if skill is None:
        raise HTTPException(404, "Not found")
    return skill


@router.put(
    "/programs/{program_id}/skills/{kind}",
    response_model=SkillFile,
    dependencies=[Depends(require_writer)],
)
def put_skill(
    program_id: str,
    kind: SkillKind,
    body: SkillUpdate,
    store: ContentStore = Depends(_store),
    settings: Settings = Depends(get_settings),
):
    git = make_git_sync(settings)
    try:
        return program_service.save_skill(store, program_id, kind, body.content, body.baseEtag, git)
    except GitSyncError as e:
        raise HTTPException(
            502,
            {"code": "commit_failed", "message": f"Not saved: the change could not be committed to git. {e}"},
        )
    except program_service.SkillInvalid as e:
        raise HTTPException(422, {"code": "invalid", "errors": e.errors})
    except program_service.SkillConflict:
        raise HTTPException(
            409,
            {
                "code": "conflict",
                "message": "This skill was changed by someone else after you opened it.",
            },
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
