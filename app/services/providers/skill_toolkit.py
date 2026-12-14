"""Provider-neutral skill tools.

Any LLM that supports tool calling can use skills through these three tools, backed by the
SkillRegistry. Tool definitions use plain JSON Schema (`name`, `description`, `input_schema`);
an adapter maps them to its vendor's wire format. This is the same on-demand pattern as native
skills: the model sees only each skill's name and description, and loads the full instructions
(and any bundled files) when it decides it needs them.
"""
from dataclasses import dataclass
from typing import Any

from app.services.skill_manager.skill_registry import SkillRegistry

MAX_FILE_CHARS = 200_000


@dataclass
class ToolResult:
    text: str
    is_error: bool = False


class SkillToolkit:
    def __init__(self, registry: SkillRegistry, allowed: list[str] | None = None):
        """`allowed` limits the toolkit to those skill ids (an agent only sees its own skills)."""
        self.registry = registry
        ids = registry.ids()
        self.allowed = ids if allowed is None else [s for s in allowed if s in ids]

    def missing(self, wanted: list[str]) -> list[str]:
        return [s for s in wanted if s not in self.registry.ids()]

    def catalog_prompt(self) -> str:
        lines = ["Skills available to you (load one with the load_skill tool before using it):"]
        for sid in self.allowed:
            skill = self.registry.get_skill(sid)
            lines.append(f"- {sid}: {skill['description']}")
        return "\n".join(lines)

    def tool_definitions(self) -> list[dict[str, Any]]:
        name_prop: dict[str, Any] = {"type": "string", "description": "Skill id"}
        if self.allowed:
            name_prop["enum"] = list(self.allowed)
        return [
            {
                "name": "list_skills",
                "description": "List the skills available to you with their descriptions.",
                "input_schema": {"type": "object", "properties": {}},
            },
            {
                "name": "load_skill",
                "description": "Load a skill's full instructions and the list of files bundled with it.",
                "input_schema": {
                    "type": "object",
                    "properties": {"name": name_prop},
                    "required": ["name"],
                },
            },
            {
                "name": "read_skill_file",
                "description": "Read one file bundled with a skill (a path from load_skill's file list).",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "name": name_prop,
                        "path": {"type": "string", "description": "Path inside the skill folder"},
                    },
                    "required": ["name", "path"],
                },
            },
        ]

    def execute(self, tool_name: str, args: dict[str, Any] | None) -> ToolResult:
        args = args or {}
        try:
            if tool_name == "list_skills":
                return ToolResult("\n".join(self._describe(sid) for sid in self.allowed) or "No skills.")
            if tool_name == "load_skill":
                return self._load(self._skill_id(args))
            if tool_name == "read_skill_file":
                return self._read_file(self._skill_id(args), str(args.get("path", "")))
        except KeyError as e:
            return ToolResult(f"Error: {e.args[0]}", True)
        return ToolResult(f"Error: unknown tool '{tool_name}'", True)

    # -- internals -------------------------------------------------------------------------

    def _describe(self, sid: str) -> str:
        return f"{sid}: {self.registry.get_skill(sid)['description']}"

    def _skill_id(self, args: dict[str, Any]) -> str:
        sid = str(args.get("name", ""))
        if sid not in self.allowed:
            raise KeyError(f"skill '{sid}' is not available. Available: {', '.join(self.allowed)}")
        return sid

    def _load(self, sid: str) -> ToolResult:
        skill = self.registry.get_skill(sid)
        others = [f for f in self.registry.files(sid) or [] if f != skill["source"]]
        text = skill["instructions"]
        if others:
            text += "\n\n---\nBundled files (read with read_skill_file):\n" + "\n".join(f"- {f}" for f in others)
        return ToolResult(text)

    def _read_file(self, sid: str, path: str) -> ToolResult:
        data = self.registry.read_file(sid, path)
        if data is None:
            return ToolResult(f"Error: file '{path}' not found in skill '{sid}'", True)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return ToolResult(f"Error: '{path}' is a binary file", True)
        if len(text) > MAX_FILE_CHARS:
            text = text[:MAX_FILE_CHARS] + "\n[truncated]"
        return ToolResult(text)
