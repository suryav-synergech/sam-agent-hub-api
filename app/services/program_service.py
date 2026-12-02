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
from app.services.content_store import ContentStore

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


def _build(store: ContentStore, program_id: str) -> Program | None:
    for kind in SKILL_KINDS:
        f = _skill_file(store, program_id, kind)
        if f is None:
            continue
        fm = _frontmatter(_read(f))
        meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}
        return Program(
            id=program_id,
            name=str(meta.get("program") or program_id),
            description=_first_sentence(fm.get("description")),
        )
    return None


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
    store: ContentStore, program_id: str, kind: str, content: str, base_etag: str | None = None
) -> SkillFile:
    """Overwrites SKILL.md in place (creates it if the program has no such skill yet).

    Raises SkillInvalid if the content would break the skill, and SkillConflict if
    base_etag is given and the file is no longer the version the editor started from.
    """
    errors = validate(content, program_id, kind)
    if errors:
        raise SkillInvalid(errors)
    f = _skill_file(store, program_id, kind)
    if base_etag is not None and (f is None or _etag(f) != base_etag):
        raise SkillConflict()
    eol = "\n"
    if f is None:
        folder = store._dir(KIND, f"{program_id}-{kind}")
        folder.mkdir(parents=True, exist_ok=True)
        f = folder / "SKILL.md"
    elif CRLF.encode() in f.read_bytes():
        eol = CRLF  # keep the file's existing style so git diffs show only the real edit
    text = _to_lf(content).replace("\n", eol)
    f.write_bytes(text.encode("utf-8"))  # bytes: no platform newline translation
    return get_skill(store, program_id, kind)  # type: ignore[return-value]
