"""Anthropic adapter: the ONLY module that knows about Anthropic.

- Skills: the skills directory stays the source of truth. `sync_skills` uploads each skill folder to
  the Skills API (create the first time, a new version when the folder's content hash changed) and
  remembers `name -> skill_id` in ProviderState. Unchanged skills are not re-uploaded.
- Agents: the neutral AgentSpec is turned into a Managed Agent whose `skills` are resolved from
  names to those IDs. The agent is re-created only when its definition changes.
- Run: one Managed Agents session per run; the final JSON is read from the agent's output file.

The anthropic SDK is imported lazily, so the API runs without it when another provider is selected.
"""
import io
import mimetypes
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.services.providers.agent_spec import AgentSpec
from app.services.providers.base import LLMProvider, ProviderError, RunResult, SkillSyncResult
from app.services.providers.state import ProviderState
from app.services.skill_manager.skill_registry import SkillRegistry

OUTPUT_FILE = "underwriting_response.json"   # the file the agent YAML tells the agent to write
_NAME_RE = re.compile(r"^[a-z0-9-]{1,64}$")
_RESERVED = ("anthropic", "claude")
_MANAGED_AGENTS_BETA = "managed-agents-2026-04-01"


def _validate_skill(skill: dict[str, Any]) -> str | None:
    """Anthropic's rules for an uploaded skill. Returns the problem, or None if it is acceptable."""
    sid, name = skill["id"], skill["name"]
    if name != sid:
        return f"SKILL.md name '{name}' must equal the folder name '{sid}'"
    if not _NAME_RE.match(name):
        return "name must be 1-64 characters: lowercase letters, numbers and hyphens"
    if any(word in name for word in _RESERVED):
        return "name may not contain 'anthropic' or 'claude'"
    description = skill["description"]
    if not description or len(description) > 1024:
        return "description is required and at most 1,024 characters"
    return None


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, settings: Settings, state: ProviderState, client: Any = None):
        self.settings = settings
        self.state = state
        self._client_obj = client
        self._lock = threading.Lock()

    def _client(self) -> Any:
        if self._client_obj is None:
            try:
                import anthropic
            except ImportError as e:
                raise ProviderError("The 'anthropic' package is not installed (pip install anthropic)") from e
            kwargs = {"api_key": self.settings.anthropic_api_key} if self.settings.anthropic_api_key else {}
            self._client_obj = anthropic.Anthropic(**kwargs)
        return self._client_obj

    # -- skills --------------------------------------------------------------------------------

    @staticmethod
    def _upload_files(registry: SkillRegistry, sid: str) -> list[tuple[str, io.BytesIO, str]]:
        files = []
        for rel in registry.files(sid) or []:
            data = registry.read_file(sid, rel) or b""
            if rel.lower() == "skill.md":
                rel = "SKILL.md"   # Anthropic requires this exact name at the top of the folder
            mime = "text/markdown" if rel.lower().endswith(".md") else (mimetypes.guess_type(rel)[0] or "application/octet-stream")
            files.append((f"{sid}/{rel}", io.BytesIO(data), mime))
        return files

    def sync_skills(self, registry: SkillRegistry, names: list[str] | None = None) -> SkillSyncResult:
        result = SkillSyncResult()
        wanted = registry.ids() if names is None else names
        with self._lock:
            for sid in wanted:
                skill = registry.get_skill(sid)
                if skill is None:
                    result.errors[sid] = "skill not found in the skills directory"
                    continue
                problem = _validate_skill(skill)
                if problem:
                    result.errors[sid] = problem
                    continue
                digest = registry.digest(sid)
                known = self.state.get("skills", sid)
                if known and known.get("digest") == digest:
                    result.unchanged.append(sid)
                    continue
                try:
                    client = self._client()
                    if known:
                        version = client.skills.versions.create(skill_id=known["skill_id"], files=self._upload_files(registry, sid))
                        entry = {"skill_id": known["skill_id"], "version_id": version.id, "digest": digest}
                        result.updated.append(sid)
                    else:
                        created = client.skills.create(files=self._upload_files(registry, sid))
                        entry = {"skill_id": created.id, "version_id": created.latest_version_id, "digest": digest}
                        result.created.append(sid)
                except ProviderError:
                    raise
                except Exception as e:  # SDK errors vary by release; report per skill and keep going
                    result.errors[sid] = f"{type(e).__name__}: {e}"
                    continue
                self.state.put("skills", sid, entry)
            if names is None:
                result.orphaned = sorted(set(self.state.section("skills")) - set(registry.ids()))
        return result

    def resolve_skill_refs(self, names: list[str]) -> list[dict[str, str]]:
        refs, missing = [], []
        for name in names:
            known = self.state.get("skills", name)
            if known is None:
                missing.append(name)
            else:
                refs.append({"type": "custom", "skill_id": known["skill_id"], "version": "latest"})
        if missing:
            raise ProviderError(f"Skills not uploaded to Anthropic yet: {', '.join(missing)}")
        return refs

    # -- agents --------------------------------------------------------------------------------

    @staticmethod
    def build_agent_params(spec: AgentSpec, skill_refs: list[dict[str, str]]) -> dict[str, Any]:
        params: dict[str, Any] = {
            "name": spec.name[:256],
            "model": spec.model,
            "system": spec.system,
            "tools": spec.tools,
            "skills": skill_refs,
        }
        if spec.mcp_servers:
            params["mcp_servers"] = spec.mcp_servers
        if spec.metadata:
            params["metadata"] = {str(k)[:64]: str(v)[:512] for k, v in list(spec.metadata.items())[:16]}
        return params

    def ensure_agent(self, spec: AgentSpec) -> tuple[str, int]:
        """Create the Managed Agent for this spec, or reuse the one already created for the same
        definition. A changed definition creates a new agent (agents cannot be deleted; the old one
        is left in place)."""
        params = self.build_agent_params(spec, self.resolve_skill_refs(spec.skills))
        digest = spec.digest(extra=params["skills"])
        known = self.state.get("agents", spec.id)
        if known and known.get("digest") == digest:
            return known["agent_id"], known["version"]
        agent = self._client().beta.agents.create(**params)
        self.state.put("agents", spec.id, {"agent_id": agent.id, "version": agent.version, "digest": digest})
        return agent.id, agent.version

    # -- run -----------------------------------------------------------------------------------

    def run_agent(self, spec: AgentSpec, registry: SkillRegistry, user_input: str, *, timeout_s: float = 900) -> RunResult:
        env_id = self.settings.anthropic_environment_id
        if not env_id:
            raise ProviderError("ANTHROPIC_ENVIRONMENT_ID is not set (create an environment once in the Console)")

        synced = self.sync_skills(registry, spec.skills)
        if synced.errors:
            raise ProviderError("Cannot upload skills: " + "; ".join(f"{k}: {v}" for k, v in synced.errors.items()))
        agent_id, version = self.ensure_agent(spec)

        client = self._client()
        session = client.beta.sessions.create(
            agent={"type": "agent", "id": agent_id, "version": version},
            environment_id=env_id,
            title=f"{spec.id} run",
        )
        text = self._stream_session(client, session.id, user_input, timeout_s)
        files = self._collect_output(client, session.id)
        output = files.get(OUTPUT_FILE)
        return RunResult(
            provider=self.name,
            output_text=output.decode("utf-8") if output is not None else text,
            output_files=files,
            run_id=session.id,
        )

    @staticmethod
    def _stream_session(client: Any, session_id: str, user_input: str, timeout_s: float) -> str:
        deadline = time.monotonic() + timeout_s
        parts: list[str] = []
        with client.beta.sessions.events.stream(session_id=session_id) as stream:
            # Stream first, then send, so no early events are missed.
            client.beta.sessions.events.send(
                session_id=session_id,
                events=[{"type": "user.message", "content": [{"type": "text", "text": user_input}]}],
            )
            for event in stream:
                if time.monotonic() > deadline:
                    raise ProviderError(f"Session {session_id} did not finish within {timeout_s:.0f}s")
                if event.type == "agent.message":
                    parts.extend(b.text for b in event.content if b.type == "text")
                elif event.type in ("agent.tool_use", "agent.mcp_tool_use") and getattr(event, "evaluated_permission", None) == "ask":
                    # Unattended run: never approve a paused call.
                    client.beta.sessions.events.send(
                        session_id=session_id,
                        events=[{"type": "user.tool_confirmation", "tool_use_id": event.id, "result": "deny"}],
                    )
                elif event.type == "session.status_idle":
                    if event.stop_reason.type != "requires_action":
                        break
                elif event.type == "session.status_terminated":
                    raise ProviderError(f"Session {session_id} terminated before finishing")
        return "".join(parts)

    @staticmethod
    def _collect_output(client: Any, session_id: str) -> dict[str, bytes]:
        """Files the agent wrote to /mnt/session/outputs. Listing lags the idle event by a few seconds."""
        found: dict[str, bytes] = {}
        for attempt in range(4):
            listing = client.beta.files.list(scope_id=session_id, betas=[_MANAGED_AGENTS_BETA])
            for f in listing.data:
                with tempfile.TemporaryDirectory() as tmp:
                    target = Path(tmp) / "download"
                    client.beta.files.download(f.id).write_to_file(str(target))
                    found[f.filename] = target.read_bytes()
            if found:
                break
            time.sleep(1.5 * (attempt + 1))
        return found

