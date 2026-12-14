import threading
from typing import Any

from app.services.content_store import ContentStore
from app.services.skill_manager.skill_loader import SkillLoader


class SkillRegistry:
    """Central registry for provider-independent skills."""

    def __init__(self, loader: SkillLoader):
        self.loader = loader
        self._skills: dict[str, dict[str, Any]] = {}
        self._fingerprint: str | None = None
        self._lock = threading.Lock()

    @property
    def store(self) -> ContentStore:
        return self.loader.store

    @property
    def errors(self) -> dict[str, str]:
        """Skill folders that were skipped on the last refresh, with the reason."""
        return dict(self.loader.errors)

    def refresh(self) -> int:
        """Discover skills and rebuild the registry."""
        with self._lock:
            fingerprint = self.store.fingerprint("skills")
            skills = self.loader.load_all()
            self._skills = {skill["id"]: skill for skill in skills}
            self._fingerprint = fingerprint
            return len(self._skills)

    def ensure_fresh(self) -> int:
        """Refresh only if something under skills/ changed since the last refresh."""
        if self._fingerprint is None or self.store.fingerprint("skills") != self._fingerprint:
            return self.refresh()
        return len(self._skills)

    def list_skills(self) -> list[dict[str, Any]]:
        """Return skill catalogue without full instructions."""

        return [
            {
                "id": skill["id"],
                "name": skill["name"],
                "description": skill["description"],
            }
            for skill in self._skills.values()
        ]

    def get_skill(self, skill_id: str) -> dict[str, Any] | None:
        """Retrieve a skill by its directory ID."""

        return self._skills.get(skill_id)

    def ids(self) -> list[str]:
        return sorted(self._skills)

    def files(self, skill_id: str) -> list[str] | None:
        """Every file in the skill folder (SKILL.md and bundled references/scripts)."""
        if skill_id not in self._skills:
            return None
        return self.store.files("skills", skill_id)

    def read_file(self, skill_id: str, path: str) -> bytes | None:
        """One file from the skill folder; None if the skill or file does not exist."""
        if skill_id not in self._skills:
            return None
        return self.store.read("skills", skill_id, path)

    def digest(self, skill_id: str) -> str | None:
        """Content hash of the whole skill folder, for change detection."""
        if skill_id not in self._skills:
            return None
        return self.store.digest("skills", skill_id)

    def search(self, query: str) -> list[dict[str, Any]]:
        """Search skill names and descriptions."""

        query = query.strip().lower()

        if not query:
            return []

        return [
            skill
            for skill in self.list_skills()
            if query in skill["name"].lower()
            or query in skill["description"].lower()
        ]

    def count(self) -> int:
        return len(self._skills)


_shared: dict[str, SkillRegistry] = {}
_shared_lock = threading.Lock()


def get_shared_registry(content_dir: str) -> SkillRegistry:
    """One registry per content directory, reused across requests and refreshed only when the
    files under skills/ change (so an upload, a UI save or a git pull is picked up automatically)."""
    store = ContentStore(content_dir)
    key = str(store.root)
    with _shared_lock:
        registry = _shared.get(key)
        if registry is None:
            registry = _shared[key] = SkillRegistry(SkillLoader(store))
    registry.ensure_fresh()
    return registry
