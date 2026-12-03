"""Agent submissions stored as JSON blobs in Azure Blob Storage.

  GET /submissions            [{id, name, size, lastModified}]   newest first
  GET /submissions/{id:path}  {id, content, valid}               content = parsed JSON (or raw text if invalid)
"""
from fastapi import APIRouter, Depends, HTTPException

from app.auth.security import require_reader
from app.core.config import Settings, get_settings
from app.services import submission_service as svc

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


@router.get("/submissions/{submission_id:path}")
def get_submission(submission_id: str, settings: Settings = Depends(get_settings)):
    result = _guard(svc.get_submission, settings, submission_id)
    if result is None:
        raise HTTPException(404, "Not found")
    return result
