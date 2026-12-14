from typing import Literal

from pydantic import BaseModel

SkillKind = Literal["match", "score"]


class Program(BaseModel):
    """Shape the Angular UI expects (src/app/core/models/program.model.ts)."""

    id: str
    name: str
    description: str | None = None
    # Lower-case practice group (e.g. "casualty"); used to narrow which programs a submission is matched against.
    practiceGroup: str | None = None


class SkillFile(BaseModel):
    programId: str
    kind: SkillKind
    fileName: str
    content: str
    updatedAt: str | None = None  # ISO 8601
    # Fingerprint of the file's current bytes. Send it back as `baseEtag` when saving.
    etag: str
    # Short id of the git commit made by this save (only when git commits are enabled).
    commit: str | None = None


class SkillUpdate(BaseModel):
    content: str
    # etag of the version the editor started from. If the file has changed since,
    # the save is rejected with 409 instead of overwriting someone else's edit.
    baseEtag: str | None = None
