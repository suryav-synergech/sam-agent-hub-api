"""Provider-neutral view of an agent YAML.

Skills are listed by NAME (the folder name under skills/). Provider-specific IDs never appear in
the YAML; each provider adapter resolves names to whatever it needs at run time.
"""
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

import yaml

from app.services.agent_service import find_program_agent_file
from app.services.content_store import ContentStore


class AgentSpecError(ValueError):
    pass


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    system: str
    model: str | dict[str, Any]
    tools: list[dict[str, Any]] = field(default_factory=list)
    mcp_servers: list[dict[str, Any]] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def model_id(self) -> str:
        return self.model if isinstance(self.model, str) else str(self.model.get("id", ""))

    def digest(self, extra: Any = None) -> str:
        """Hash of everything that defines the agent (plus `extra`, e.g. resolved skill refs)."""
        payload = {
            "name": self.name, "system": self.system, "model": self.model, "tools": self.tools,
            "mcp_servers": self.mcp_servers, "skills": self.skills, "extra": extra,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def _skill_names(raw: Any, agent_id: str) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AgentSpecError(f"{agent_id}: 'skills' must be a list of skill names")
    names: list[str] = []
    for item in raw:
        if isinstance(item, str) and item.strip():
            name = item.strip()
        elif isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip():
            name = item["name"].strip()
        else:
            raise AgentSpecError(
                f"{agent_id}: unsupported skills entry {item!r}. List skills by name, "
                "e.g. '- my-skill-match'; provider IDs such as skill_id are not used."
            )
        if name not in names:
            names.append(name)
    return names


def parse_agent_spec(agent_id: str, text: str) -> AgentSpec:
    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError as e:
        raise AgentSpecError(f"{agent_id}: invalid YAML: {e}") from e
    if not isinstance(data, dict):
        raise AgentSpecError(f"{agent_id}: YAML root must be a mapping")

    model = data.get("model")
    if isinstance(model, dict):
        if not model.get("id"):
            raise AgentSpecError(f"{agent_id}: model.id is required")
    elif not (isinstance(model, str) and model.strip()):
        raise AgentSpecError(f"{agent_id}: 'model' is required")

    meta = data.get("metadata")
    return AgentSpec(
        id=agent_id,
        name=str(data.get("name") or agent_id),
        system=str(data.get("system") or ""),
        model=model,
        tools=list(data.get("tools") or []),
        mcp_servers=list(data.get("mcp_servers") or []),
        skills=_skill_names(data.get("skills"), agent_id),
        metadata=meta if isinstance(meta, dict) else {},
    )


def load_agent_spec(store: ContentStore, agent_id: str) -> AgentSpec | None:
    """Load the deployed agent YAML for `agent_id` (same lookup the program endpoints use)."""
    f = find_program_agent_file(store, agent_id)
    if f is None:
        return None
    return parse_agent_spec(agent_id, f.read_text(encoding="utf-8-sig"))
