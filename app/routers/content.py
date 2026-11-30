"""Content endpoints. Contract used by the agents-repo pipeline:

  PUT    /{kind}/{name}   multipart field "file"   (deployer)
  DELETE /{kind}/{name}                            (deployer)
  GET    /{kind}                                   (any authenticated)
  GET    /{kind}/{name}                            (any authenticated)
  GET    /{kind}/{name}/files/{path}               (any authenticated)

kind = agents | prompts | skills | skills-test
"""
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.auth.security import require_deployer, require_reader
from app.core.config import Settings, get_settings
from app.services.content_store import KINDS, ContentStore

router = APIRouter()


def _store(settings: Settings = Depends(get_settings)) -> ContentStore:
    return ContentStore(settings.content_dir)


def _check_kind(kind: str) -> None:
    if kind not in KINDS:
        raise HTTPException(404, f"Unknown content type '{kind}'")


@router.get("/{kind}", dependencies=[Depends(require_reader)])
def list_items(kind: str, store: ContentStore = Depends(_store)):
    _check_kind(kind)
    return {"kind": kind, "items": store.list_names(kind)}


@router.get("/{kind}/{name}", dependencies=[Depends(require_reader)])
def get_item(kind: str, name: str, store: ContentStore = Depends(_store)):
    _check_kind(kind)
    try:
        files = store.files(kind, name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if files is None:
        raise HTTPException(404, "Not found")
    return {"kind": kind, "name": name, "files": files}


@router.get("/{kind}/{name}/files/{path:path}", dependencies=[Depends(require_reader)])
def get_file(kind: str, name: str, path: str, store: ContentStore = Depends(_store)):
    _check_kind(kind)
    try:
        data = store.read(kind, name, path)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if data is None:
        raise HTTPException(404, "Not found")
    return Response(content=data, media_type="application/octet-stream")


@router.put("/{kind}/{name}", dependencies=[Depends(require_deployer)])
async def put_item(
    kind: str,
    name: str,
    file: UploadFile = File(...),
    store: ContentStore = Depends(_store),
):
    _check_kind(kind)
    try:
        files = store.put(kind, name, file.filename or name, await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"kind": kind, "name": name, "files": files}


@router.delete("/{kind}/{name}", dependencies=[Depends(require_deployer)])
def delete_item(kind: str, name: str, store: ContentStore = Depends(_store)):
    _check_kind(kind)
    try:
        ok = store.delete(kind, name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(404, "Not found")
    return {"kind": kind, "name": name, "deleted": True}
