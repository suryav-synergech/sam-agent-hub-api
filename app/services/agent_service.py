"""Builds UI-facing Agent objects from deployed agent YAML files.

Mapping (agent YAML -> Agent):
  id          folder/file name it was deployed under (the {name} in PUT /agents/{name})
  name        YAML `name`, falling back to id
  description YAML `description`, else `metadata.description`, else first line of `system`
  version     YAML `version`, else `metadata.version`
  status      "online" if the YAML parses, "error" if it does not
  lastSeenAt  last-modified time of the deployed file (i.e. last deploy)
"""
from datetime import datetime, timezone
from pathlib import Path

import yaml

from app.models.agent import Agent
from app.services.content_store import ContentStore

KIND = "agents"


def _first_line(text: str | None) -> str | None:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return None


def _yaml_file(folder: Path) -> Path | None:
    for p in sorted(folder.rglob("*")):
        if p.is_file() and p.suffix.lower() in (".yaml", ".yml"):
            return p
    return None


def _build(agent_id: str, folder: Path) -> Agent:
    f = _yaml_file(folder)
    if f is None:
        return Agent(id=agent_id, name=agent_id, status="error")
    last_seen = datetime.fromtimestamp(f.stat().st_mtime, tz=timezone.utc).isoformat()
    try:
        data = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise ValueError("YAML root must be a mapping")
    except (yaml.YAMLError, ValueError, UnicodeDecodeError):
        return Agent(id=agent_id, name=agent_id, status="error", lastSeenAt=last_seen)
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    version = data.get("version") or meta.get("version")
    return Agent(
        id=agent_id,
        name=str(data.get("name") or agent_id),
        description=data.get("description") or meta.get("description") or _first_line(data.get("system")),
        status="online",
        version=str(version) if version is not None else None,
        lastSeenAt=last_seen,
    )


def list_agents(store: ContentStore) -> list[Agent]:
    return [_build(n, store.root / KIND / n) for n in store.list_names(KIND)]


def get_agent(store: ContentStore, agent_id: str) -> Agent | None:
    folder = store._dir(KIND, agent_id)  # validates the name
    return _build(agent_id, folder) if folder.exists() else None
