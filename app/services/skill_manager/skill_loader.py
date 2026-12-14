import re
from pathlib import Path
from typing import Any

import yaml

from app.services.content_store import ContentStore

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---[ \t]*(?:\n|\Z)(.*)\Z", re.DOTALL)


class SkillLoader:
    """Loads provider-independent Markdown skills from ContentStore.

    A skill is a folder `skills/<id>/` holding a `SKILL.md` (YAML frontmatter + instructions) and
    optional bundled files (references, scripts). Nothing here knows about any LLM provider.
    """

    def __init__(self, store: ContentStore):
        self.store = store
        # skill id -> reason it was skipped, rebuilt by load_all()
        self.errors: dict[str, str] = {}

    @staticmethod
    def _skill_file(files: list[str]) -> str | None:
        """The skill's SKILL.md: the shallowest one (root level preferred), first by name."""
        candidates = [f for f in files if Path(f).name.lower() == "skill.md"]
        if not candidates:
            return None
        return sorted(candidates, key=lambda f: (f.count("/"), f))[0]

    def load_one(self, skill_name: str) -> dict[str, Any] | None:
        """Load one skill folder. Returns None (and records the reason) if it is not a valid skill."""
        files = self.store.files("skills", skill_name) or []
        file_path = self._skill_file(files)
        if file_path is None:
            return None

        data = self.store.read("skills", skill_name, file_path)
        if data is None:
            return None

        try:
            metadata, instructions = self._parse(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, ValueError, yaml.YAMLError) as e:
            self.errors[skill_name] = f"{file_path}: {e}"
            return None

        return {
            "id": skill_name,
            "name": str(metadata.get("name") or skill_name),
            "description": str(metadata.get("description") or ""),
            "metadata": metadata,
            "instructions": instructions,
            "source": file_path,
        }

    def load_all(self) -> list[dict[str, Any]]:
        """Discover and load every valid skill folder."""
        self.errors = {}
        skills = []
        for skill_name in self.store.list_names("skills"):
            skill = self.load_one(skill_name)
            if skill is not None:
                skills.append(skill)
        return skills

    @staticmethod
    def _parse(content: str) -> tuple[dict, str]:
        """Parse YAML frontmatter and Markdown instructions."""
        content = content.replace("\r\n", "\n").replace("\r", "\n")

        match = _FRONTMATTER.match(content)
        if match is None:
            raise ValueError("Missing or unterminated YAML frontmatter")

        metadata = yaml.safe_load(match.group(1)) or {}
        if not isinstance(metadata, dict):
            raise ValueError("Skill metadata must be a YAML mapping")

        return metadata, match.group(2).strip()

    def get_skill(self, skill_name: str) -> dict | None:
        """Retrieve one skill by its directory name."""
        try:
            return self.load_one(skill_name)
        except ValueError:  # invalid folder name
            return None
