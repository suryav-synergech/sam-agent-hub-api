"""Provider interface plus a generic tool-calling loop for vendors without native skills."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app.services.providers.agent_spec import AgentSpec
from app.services.providers.skill_toolkit import SkillToolkit
from app.services.skill_manager.skill_registry import SkillRegistry


class ProviderError(RuntimeError):
    pass


@dataclass
class SkillSyncResult:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    # Pushed to the provider earlier but no longer in the skills directory. Never deleted automatically.
    orphaned: list[str] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "created": self.created, "updated": self.updated, "unchanged": self.unchanged,
            "orphaned": self.orphaned, "errors": self.errors,
        }


@dataclass
class RunResult:
    provider: str
    output_text: str                       # the agent's final answer (the JSON document)
    output_files: dict[str, bytes] = field(default_factory=dict)
    run_id: str | None = None              # provider session / response id, for tracing


class LLMProvider(ABC):
    name: str

    def sync_skills(self, registry: SkillRegistry, names: list[str] | None = None) -> SkillSyncResult:
        """Make the skills available to the provider. Providers that read skills at run time
        through the SkillToolkit have nothing to push, so the default is a no-op."""
        return SkillSyncResult(unchanged=list(names if names is not None else registry.ids()))

    @abstractmethod
    def run_agent(self, spec: AgentSpec, registry: SkillRegistry, user_input: str) -> RunResult:
        """Run one agent against one input and return its final answer."""


# --- Generic tool-calling provider ---------------------------------------------------------

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Turn:
    """One model response. `raw` is whatever the subclass needs to replay the turn."""
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw: Any = None


GENERIC_ADAPTER_NOTE = """\
Environment notes:
- Skills are provided through tools, not files. Wherever these instructions say to "read" or
  "consult" a skill, call load_skill with its name (and read_skill_file for bundled files).
- Do not write files. Where the instructions say to write the final JSON to a file, return that
  raw JSON object as your final message instead, with no markdown fences and no other text.
"""


class ToolLoopProvider(LLMProvider):
    """Base class for vendors without native skills.

    Skills reach the model through SkillToolkit's tools. A new vendor only implements `complete()`:
    translate the neutral messages and tool definitions to its API, call it, and return a Turn.

    Neutral messages (dicts):
      {"role": "user", "content": str}
      {"role": "assistant", "text": str, "tool_calls": [ToolCall, ...], "raw": Turn.raw}
      {"role": "tool", "tool_call_id": str, "name": str, "content": str, "is_error": bool}
    """

    max_turns = 25

    @abstractmethod
    def complete(self, *, model: str, system: str, messages: list[dict[str, Any]],
                 tools: list[dict[str, Any]]) -> Turn:
        ...

    def run_agent(self, spec: AgentSpec, registry: SkillRegistry, user_input: str) -> RunResult:
        toolkit = SkillToolkit(registry, allowed=spec.skills)
        missing = toolkit.missing(spec.skills)
        if missing:
            raise ProviderError(f"Agent '{spec.id}' lists skills that do not exist: {', '.join(missing)}")

        system = "\n\n".join(p for p in (spec.system.rstrip(), toolkit.catalog_prompt(), GENERIC_ADAPTER_NOTE) if p)
        tools = toolkit.tool_definitions()
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_input}]

        for _ in range(self.max_turns):
            turn = self.complete(model=spec.model_id, system=system, messages=messages, tools=tools)
            if not turn.tool_calls:
                return RunResult(provider=self.name, output_text=turn.text)
            messages.append({"role": "assistant", "text": turn.text, "tool_calls": turn.tool_calls, "raw": turn.raw})
            for call in turn.tool_calls:
                result = toolkit.execute(call.name, call.arguments)
                messages.append({
                    "role": "tool", "tool_call_id": call.id, "name": call.name,
                    "content": result.text, "is_error": result.is_error,
                })
        raise ProviderError(f"Agent '{spec.id}' did not finish within {self.max_turns} turns")
