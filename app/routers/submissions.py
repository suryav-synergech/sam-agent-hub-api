"""Agent submissions stored as JSON blobs in Azure Blob Storage.

  GET /submissions            [{id, name, size, lastModified}]   newest first
  POST /submissions           multipart: file (.json only), program?  -> {id, name, size, lastModified}
                              409 if a submission with that name already exists
  GET /submissions/{id:path}  {id, content, valid}               content = parsed JSON (or raw text if invalid)
"""
import json
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.auth.security import require_reader, require_writer
from app.core.config import Settings, get_settings
from app.services import program_service, submission_service as svc
from app.services.content_store import ContentStore

router = APIRouter(dependencies=[Depends(require_reader)])


def _guard(fn, *args):
    try:
        return fn(*args)
    except svc.NotConfigured as e:
        raise HTTPException(503, f"Submissions storage is not configured: {e}")
    except svc.StorageError as e:
        raise HTTPException(502, f"Azure storage error: {e}")


@router.get("/submissions")
def list_submissions(settings: Settings = Depends(get_settings)):
    return _guard(svc.list_submissions, settings)


@router.get("/submissions/{submission_id:path}/candidates")
def get_candidate_programs(
    submission_id: str,
    all_groups: bool = False,
    settings: Settings = Depends(get_settings),
):
    """Programs this submission should be matched against: those in its practice group.

    Falls back to every program when the submission has no practice group or no program
    has it (`narrowed: false`); `all_groups=true` forces every program.
    """
    sub = _guard(svc.get_submission, settings, submission_id)
    if sub is None:
        raise HTTPException(404, "Not found")
    store = ContentStore(settings.content_dir)
    programs = program_service.list_programs(store)
    group = sub["practiceGroup"]
    if all_groups:
        candidates, narrowed = programs, False
    else:
        candidates, narrowed = program_service.candidates_for_group(programs, group)
    return {
        "id": sub["id"],
        "practiceGroup": group,
        "narrowed": narrowed,
        "totalPrograms": len(programs),
        "programs": candidates,
    }


@router.get("/submissions/{submission_id:path}")
def get_submission(submission_id: str, settings: Settings = Depends(get_settings)):
    result = _guard(svc.get_submission, settings, submission_id)
    if result is None:
        raise HTTPException(404, "Not found")
    return result


MAX_UPLOAD_BYTES = 5 * 1024 * 1024


@router.post("/submissions", status_code=201, dependencies=[Depends(require_writer)])
async def upload_submission(
    file: UploadFile = File(...),
    program: str | None = Form(None),
    settings: Settings = Depends(get_settings),
):
    filename = re.split(r"[\\/]", file.filename or "")[-1].strip()
    if not filename.lower().endswith(".json") or not re.fullmatch(r"[\w .()+-]+", filename):
        raise HTTPException(422, "Only .json files are accepted (letters, numbers, space and . _ - ( ) + in the name).")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 5 MB.")
    try:
        json.loads(data.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise HTTPException(422, "The file is not valid JSON.")
    try:
        return _guard(svc.upload_submission, settings, filename, data, program)
    except svc.AlreadyExists:
        raise HTTPException(409, f"A submission named '{filename}' already exists.")
