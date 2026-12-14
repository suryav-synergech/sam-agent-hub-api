"""Derives UI-facing programs from deployed skills.

A program is the shared prefix of two skill folders deployed under kind `skills`:
  skills/<program-id>-match/SKILL.md
  skills/<program-id>-score/SKILL.md
A program exists if at least one of the two is present.

  id          folder name minus the -match / -score suffix
  name        SKILL.md frontmatter `metadata.program`, else the id
  description first sentence of frontmatter `description`
"""
import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

from app.models.program import Program, SkillFile
from app.services import agent_service
from app.services.content_store import ContentStore
from app.services.git_sync import LOCK, GitSync, GitSyncError

KIND = "skills"
SKILL_KINDS = ("match", "score")
MAX_BYTES = 1_000_000
CRLF = "\r\n"
_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.S)


class SkillConflict(Exception):
    """The file changed since the editor loaded it."""


class SkillInvalid(Exception):
    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


def _to_lf(text: str) -> str:
    return text.replace(CRLF, "\n").replace("\r", "\n")


def _skill_file(store: ContentStore, program_id: str, kind: str) -> Path | None:
    folder = store._dir(KIND, f"{program_id}-{kind}")  # validates the name
    if not folder.is_dir():
        return None
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.name.lower() == "skill.md":
            return p
    return None


def _read(f: Path) -> str:
    """File text with line endings normalised to LF (what the browser editor works with)."""
    return _to_lf(f.read_bytes().decode("utf-8", errors="replace"))


def _etag(f: Path) -> str:
    return hashlib.sha256(f.read_bytes()).hexdigest()[:16]


def _frontmatter(text: str) -> dict:
    m = _FRONTMATTER.match(text)
    if not m:
        return {}
    try:
        data = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def validate(content: str, program_id: str, kind: str) -> list[str]:
    """Problems that would break the skill; an empty list means it is safe to save."""
    if not content.strip():
        return ["The file is empty."]
    if len(content.encode("utf-8")) > MAX_BYTES:
        return ["The file is larger than 1 MB."]
    m = _FRONTMATTER.match(_to_lf(content))
    if not m:
        return ["Missing the frontmatter block: the file must start with a line of --- and close it with another ---."]
    try:
        fm = yaml.safe_load(m.group(1))
    except yaml.YAMLError:
        return ["The frontmatter between the --- lines is not valid YAML."]
    if not isinstance(fm, dict):
        return ["The frontmatter must be a list of key: value lines."]
    errors = []
    expected = f"{program_id}-{kind}"
    if fm.get("name") != expected:
        errors.append(f"Frontmatter 'name' must be '{expected}'.")
    if not str(fm.get("description") or "").strip():
        errors.append("Frontmatter 'description' is required.")
    return errors


def _first_sentence(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    if not text:
        return None
    m = re.match(r"(.+?[.!?])(\s|$)", text)
    return m.group(1) if m else text


def normalize_group(value) -> str | None:
    text = " ".join(str(value or "").split()).lower()
    return text or None


def _agent_practice_group(store: ContentStore, program_id: str) -> str | None:
    """`metadata.practice_group` from the program's agent YAML, if there is one."""
    f = agent_service.find_program_agent_file(store, program_id)
    if f is None:
        return None
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8-sig"))
    except (yaml.YAMLError, UnicodeDecodeError, OSError):
        return None
    meta = data.get("metadata") if isinstance(data, dict) else None
    return normalize_group(meta.get("practice_group")) if isinstance(meta, dict) else None


def _build(store: ContentStore, program_id: str) -> Program | None:
    for kind in SKILL_KINDS:
        f = _skill_file(store, program_id, kind)
        if f is None:
            continue
        fm = _frontmatter(_read(f))
        meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
        # Skill frontmatter wins; otherwise fall back to the agent YAML.
        group = normalize_group(meta.get("practice_group")) or _agent_practice_group(store, program_id)
        return Program(
            id=program_id,
            name=str(meta.get("program") or program_id),
            description=_first_sentence(fm.get("description")),
            practiceGroup=group,
        )
    return None


def candidates_for_group(programs: list[Program], group: str | None) -> tuple[list[Program], bool]:
    """Programs to match a submission against -> (programs, narrowed).

    Narrowed to the submission's practice group when it is known and at least one program
    has it; otherwise all programs are returned (narrowed=False) so a missing or mistyped
    group never silently produces zero candidates.
    """
    if group:
        same = [p for p in programs if p.practiceGroup == group]
        if same:
            return same, True
    return programs, False


def list_programs(store: ContentStore) -> list[Program]:
    ids: set[str] = set()
    for name in store.list_names(KIND):
        for kind in SKILL_KINDS:
            if name.endswith(f"-{kind}") and len(name) > len(kind) + 1:
                ids.add(name[: -(len(kind) + 1)])
    programs = (_build(store, i) for i in sorted(ids))
    return [p for p in programs if p is not None]


def get_program(store: ContentStore, program_id: str) -> Program | None:
    return _build(store, program_id)


def get_skill(store: ContentStore, program_id: str, kind: str) -> SkillFile | None:
    f = _skill_file(store, program_id, kind)
    if f is None:
        return None
    folder = store._dir(KIND, f"{program_id}-{kind}")
    return SkillFile(
        programId=program_id,
        kind=kind,
        fileName=f"{folder.name}/{f.relative_to(folder).as_posix()}",
        content=_read(f),
        updatedAt=datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat(),
        etag=_etag(f),
    )


def save_skill(
    store: ContentStore,
    program_id: str,
    kind: str,
    content: str,
    base_etag: str | None = None,
    git: GitSync | None = None,
) -> SkillFile:
    """Overwrites SKILL.md in place (creates it if the program has no such skill yet).

    Raises SkillInvalid if the content would break the skill, and SkillConflict if
    base_etag is given and the file is no longer the version the editor started from.
    With `git`, the edit is also committed ("[skip ci]") and pushed; if that fails the
    file is restored and GitSyncError is raised, so git and the stored copy never differ.
    """
    errors = validate(content, program_id, kind)
    if errors:
        raise SkillInvalid(errors)
    with LOCK:  # one save at a time: the etag check, write and commit must not interleave
        if git:
            git.prepare()  # may fast-forward to the remote, so the conflict check comes after
        f = _skill_file(store, program_id, kind)
        if base_etag is not None and (f is None or _etag(f) != base_etag):
            raise SkillConflict()
        previous = f.read_bytes() if f else None
        eol = CRLF if previous and CRLF.encode() in previous else "\n"
        text = _to_lf(content).replace("\n", eol).encode("utf-8")
        if previous == text:
            return get_skill(store, program_id, kind)  # type: ignore[return-value]  # nothing changed
        if f is None:
            folder = store._dir(KIND, f"{program_id}-{kind}")
            folder.mkdir(parents=True, exist_ok=True)
            f = folder / "SKILL.md"
        f.write_bytes(text)  # bytes: no platform newline translation
        commit = None
        if git:
            try:
                commit = git.commit(f, f"Update {program_id} {kind} skill from SAM Agent Hub [skip ci]")
            except GitSyncError:
                git.discard_staged(f)
                if previous is None:
                    f.unlink(missing_ok=True)
                else:
                    f.write_bytes(previous)
                raise
        skill = get_skill(store, program_id, kind)
        return skill.model_copy(update={"commit": commit})  # type: ignore[union-attr]
