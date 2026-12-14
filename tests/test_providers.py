"""Provider layer: neutral skill loading, the generic tool loop, and the Anthropic adapter (fake client)."""
import os
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app
from app.services.content_store import ContentStore
from app.services.providers.agent_spec import AgentSpecError, load_agent_spec, parse_agent_spec
from app.services.providers.anthropic_provider import AnthropicProvider
from app.services.providers.base import ProviderError, ToolCall, ToolLoopProvider, Turn
from app.services.providers.factory import make_provider
from app.services.providers.skill_toolkit import SkillToolkit
from app.services.providers.state import ProviderState
from app.services.skill_manager.skill_loader import SkillLoader
from app.services.skill_manager.skill_registry import SkillRegistry, get_shared_registry

REPO_DIR = Path(os.environ.get("SKILL_TEST_CONTENT_DIR", Path(__file__).resolve().parents[2] / "sam-anthropic"))


def skill_md(name: str, description: str = "Does a thing.", body: str = "Step 1: do it.") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n"


@pytest.fixture
def content(tmp_path):
    root = tmp_path / "content"
    (root / "skills" / "demo-match").mkdir(parents=True)
    (root / "skills" / "demo-match" / "SKILL.md").write_text(skill_md("demo-match", "Match a demo."), encoding="utf-8")
    (root / "skills" / "demo-match" / "references").mkdir()
    (root / "skills" / "demo-match" / "references" / "rules.md").write_text("rule 1", encoding="utf-8")
    (root / "skills" / "demo-score").mkdir()
    (root / "skills" / "demo-score" / "SKILL.md").write_text(skill_md("demo-score", "Score a demo."), encoding="utf-8")
    (root / "agents").mkdir()
    (root / "agents" / "demo.yaml").write_text(
        "name: Demo Agent\nmodel:\n  id: claude-sonnet-5-5\nsystem: |\n  You are a demo agent.\n"
        "tools:\n  - type: agent_toolset_20260401\nskills:\n  - demo-match\n  - demo-score\n"
        "metadata:\n  tags: demo\n",
        encoding="utf-8",
    )
    return root


@pytest.fixture
def registry(content):
    reg = SkillRegistry(SkillLoader(ContentStore(str(content))))
    reg.refresh()
    return reg


# --- loader / registry -----------------------------------------------------------------------

def test_loader_reports_invalid_and_handles_dashes_in_body(content):
    bad = content / "skills" / "broken"
    bad.mkdir()
    (bad / "SKILL.md").write_text("no frontmatter here", encoding="utf-8")
    dashes = content / "skills" / "dashes"
    dashes.mkdir()
    (dashes / "SKILL.md").write_text("---\r\nname: dashes\r\ndescription: d\r\n---\r\nBefore\n---\nAfter\r\n", encoding="utf-8")

    loader = SkillLoader(ContentStore(str(content)))
    ids = [s["id"] for s in loader.load_all()]

    assert "broken" not in ids and "broken" in loader.errors
    assert loader.get_skill("dashes")["instructions"] == "Before\n---\nAfter"


def test_loader_prefers_root_skill_file_over_nested(content):
    d = content / "skills" / "demo-match"
    (d / "references" / "SKILL.md").write_text(skill_md("wrong"), encoding="utf-8")
    skill = SkillLoader(ContentStore(str(content))).get_skill("demo-match")
    assert skill["source"] == "SKILL.md" and skill["name"] == "demo-match"


def test_registry_refreshes_when_skills_change(content):
    reg = get_shared_registry(str(content))
    assert reg.count() == 2
    new = content / "skills" / "added"
    new.mkdir()
    (new / "SKILL.md").write_text(skill_md("added"), encoding="utf-8")
    assert get_shared_registry(str(content)) is reg
    assert reg.count() == 3


def test_digest_ignores_line_endings(tmp_path):
    a, b = ContentStore(str(tmp_path / "a")), ContentStore(str(tmp_path / "b"))
    a.put("skills", "s", "SKILL.md", b"---\nname: s\n---\nbody\n")
    b.put("skills", "s", "SKILL.md", b"---\r\nname: s\r\n---\r\nbody\r\n")
    assert a.digest("skills", "s") == b.digest("skills", "s")
    b.put("skills", "s", "SKILL.md", b"---\nname: s\n---\nother\n")
    assert a.digest("skills", "s") != b.digest("skills", "s")


# --- agent spec ------------------------------------------------------------------------------

def test_agent_spec_lists_skills_by_name(content):
    spec = load_agent_spec(ContentStore(str(content)), "demo")
    assert spec.skills == ["demo-match", "demo-score"]
    assert spec.model_id == "claude-sonnet-5-5"


def test_agent_spec_rejects_provider_ids():
    with pytest.raises(AgentSpecError):
        parse_agent_spec("x", "model: m\nskills:\n  - skill_id: abc\n    type: custom\n")


def test_repo_agents_use_only_existing_skills_and_no_field_definitions_skill():
    if not (REPO_DIR / "agents").is_dir():
        pytest.skip("sam-anthropic repo not found")
    store = ContentStore(str(REPO_DIR))
    available = set(store.list_names("skills"))
    for f in sorted((REPO_DIR / "agents").glob("*.yaml")):
        spec = parse_agent_spec(f.stem, f.read_text(encoding="utf-8-sig"))
        assert spec.skills and set(spec.skills) <= available, f.name
        assert not any("field-definitions" in s for s in spec.skills), f.name
        assert "field-definitions skill" not in spec.system, f.name


# --- toolkit ---------------------------------------------------------------------------------

def test_toolkit_loads_skill_and_bundled_files(registry):
    tk = SkillToolkit(registry, allowed=["demo-match"])
    assert "demo-match: Match a demo." in tk.catalog_prompt()
    assert "demo-score" not in tk.catalog_prompt()

    loaded = tk.execute("load_skill", {"name": "demo-match"})
    assert "Step 1: do it." in loaded.text and "references/rules.md" in loaded.text

    assert tk.execute("read_skill_file", {"name": "demo-match", "path": "references/rules.md"}).text == "rule 1"
    assert tk.execute("read_skill_file", {"name": "demo-match", "path": "../demo-score/SKILL.md"}).is_error
    assert tk.execute("load_skill", {"name": "demo-score"}).is_error      # not one of this agent's skills
    assert tk.execute("nope", {}).is_error


# --- generic tool loop -----------------------------------------------------------------------

class ScriptedProvider(ToolLoopProvider):
    name = "scripted"

    def __init__(self, turns):
        self.turns, self.calls = list(turns), []

    def complete(self, *, model, system, messages, tools):
        self.calls.append({"model": model, "system": system, "messages": list(messages), "tools": tools})
        return self.turns.pop(0)


def test_tool_loop_runs_skill_tools_then_returns_final_text(content, registry):
    spec = load_agent_spec(ContentStore(str(content)), "demo")
    provider = ScriptedProvider([
        Turn(text="", tool_calls=[ToolCall("t1", "load_skill", {"name": "demo-match"})]),
        Turn(text='{"ok": true}'),
    ])
    result = provider.run_agent(spec, registry, "submission json")

    assert result.output_text == '{"ok": true}'
    first, second = provider.calls
    assert "You are a demo agent." in first["system"] and "demo-score: Score a demo." in first["system"]
    assert {t["name"] for t in first["tools"]} == {"list_skills", "load_skill", "read_skill_file"}
    tool_msg = second["messages"][-1]
    assert tool_msg["role"] == "tool" and "Step 1: do it." in tool_msg["content"]


def test_tool_loop_rejects_missing_skills_and_runaway_loops(content, registry):
    store = ContentStore(str(content))
    spec = parse_agent_spec("demo", "model: m\nskills: [demo-match, ghost]\n")
    with pytest.raises(ProviderError, match="ghost"):
        ScriptedProvider([]).run_agent(spec, registry, "x")

    loop = ScriptedProvider([Turn(text="", tool_calls=[ToolCall("t", "list_skills", {})])] * 3)
    loop.max_turns = 3
    with pytest.raises(ProviderError, match="did not finish"):
        loop.run_agent(load_agent_spec(store, "demo"), registry, "x")


# --- Anthropic adapter (fake client) ---------------------------------------------------------

class FakeClient:
    def __init__(self, events=None, files=None):
        self.calls = []
        self.n = 0
        self.sent = []
        self._events, self._files = events or [], files or {}
        outer = self

        def create_skill(files):
            outer.calls.append(("skills.create", [f[0] for f in files]))
            outer.n += 1
            return SimpleNamespace(id=f"skill_{outer.n}", latest_version_id=f"skver_{outer.n}")

        def create_version(skill_id, files):
            outer.calls.append(("skills.versions.create", skill_id))
            return SimpleNamespace(id=f"skver_new_{skill_id}")

        def create_agent(**params):
            outer.calls.append(("agents.create", params))
            outer.n += 1
            return SimpleNamespace(id=f"agent_{outer.n}", version=1)

        def create_session(**params):
            outer.calls.append(("sessions.create", params))
            return SimpleNamespace(id="sesn_1")

        @contextmanager
        def stream(session_id):
            yield iter(outer._events)

        def send(session_id, events):
            outer.sent.append(events)

        def list_files(scope_id, betas):
            return SimpleNamespace(data=[SimpleNamespace(id=k, filename=k) for k in outer._files])

        def download(file_id):
            data = outer._files[file_id]
            return SimpleNamespace(write_to_file=lambda path: Path(path).write_bytes(data))

        self.skills = SimpleNamespace(create=create_skill, versions=SimpleNamespace(create=create_version))
        self.beta = SimpleNamespace(
            agents=SimpleNamespace(create=create_agent),
            sessions=SimpleNamespace(create=create_session, events=SimpleNamespace(stream=stream, send=send)),
            files=SimpleNamespace(list=list_files, download=download),
        )


def make_anthropic(tmp_path, client, **settings):
    s = Settings(provider_state_file=str(tmp_path / "state.json"), **settings)
    return AnthropicProvider(s, ProviderState(s.provider_state_file, "anthropic"), client=client)


def test_anthropic_sync_creates_then_skips_then_versions(tmp_path, content, registry):
    client = FakeClient()
    provider = make_anthropic(tmp_path, client)

    first = provider.sync_skills(registry)
    assert sorted(first.created) == ["demo-match", "demo-score"] and not first.errors
    upload = next(c for c in client.calls if c[0] == "skills.create" and c[1][0].startswith("demo-match/"))
    assert sorted(upload[1]) == ["demo-match/SKILL.md", "demo-match/references/rules.md"]

    assert sorted(provider.sync_skills(registry).unchanged) == ["demo-match", "demo-score"]

    (content / "skills" / "demo-score" / "SKILL.md").write_text(skill_md("demo-score", "Score v2."), encoding="utf-8")
    registry.refresh()
    third = provider.sync_skills(registry)
    assert third.updated == ["demo-score"] and third.unchanged == ["demo-match"]
    assert [c[0] for c in client.calls].count("skills.versions.create") == 1


def test_anthropic_sync_reports_invalid_skills_and_orphans(tmp_path, content, registry):
    bad = content / "skills" / "claude-helper"
    bad.mkdir()
    (bad / "SKILL.md").write_text(skill_md("claude-helper"), encoding="utf-8")
    registry.refresh()
    provider = make_anthropic(tmp_path, FakeClient())
    provider.state.put("skills", "removed-skill", {"skill_id": "skill_x", "version_id": "v", "digest": "d"})

    result = provider.sync_skills(registry)
    assert "claude-helper" in result.errors and "claude" in result.errors["claude-helper"]
    assert sorted(result.created) == ["demo-match", "demo-score"]
    assert result.orphaned == ["removed-skill"]


def test_anthropic_agent_is_created_once_per_definition(tmp_path, content, registry):
    client = FakeClient()
    provider = make_anthropic(tmp_path, client)
    spec = load_agent_spec(ContentStore(str(content)), "demo")

    with pytest.raises(ProviderError, match="not uploaded"):
        provider.ensure_agent(spec)

    provider.sync_skills(registry)
    agent_id, version = provider.ensure_agent(spec)
    assert provider.ensure_agent(spec) == (agent_id, version)
    creates = [c for c in client.calls if c[0] == "agents.create"]
    assert len(creates) == 1
    params = creates[0][1]
    assert [s["type"] for s in params["skills"]] == ["custom", "custom"]
    assert {s["skill_id"] for s in params["skills"]} == {"skill_1", "skill_2"}
    assert params["metadata"] == {"tags": "demo"}

    changed = parse_agent_spec("demo", "name: Demo Agent\nmodel: claude-sonnet-5-5\nsystem: changed\nskills: [demo-match]\n")
    assert provider.ensure_agent(changed)[0] != agent_id


def test_anthropic_run_returns_output_file_and_denies_paused_calls(tmp_path, content, registry):
    text_block = SimpleNamespace(type="text", text="chatty summary")
    events = [
        SimpleNamespace(type="agent.message", content=[text_block]),
        SimpleNamespace(type="agent.tool_use", id="tu_1", evaluated_permission="ask"),
        SimpleNamespace(type="session.status_idle", stop_reason=SimpleNamespace(type="requires_action")),
        SimpleNamespace(type="session.status_idle", stop_reason=SimpleNamespace(type="end_turn")),
    ]
    client = FakeClient(events=events, files={"underwriting_response.json": b'{"Score": 67}'})
    provider = make_anthropic(tmp_path, client, anthropic_environment_id="env_1")
    spec = load_agent_spec(ContentStore(str(content)), "demo")

    result = provider.run_agent(spec, registry, "the submission")

    assert result.output_text == '{"Score": 67}' and result.run_id == "sesn_1"
    session_call = next(c for c in client.calls if c[0] == "sessions.create")[1]
    assert session_call["environment_id"] == "env_1" and session_call["agent"]["type"] == "agent"
    assert client.sent[0][0]["content"][0]["text"] == "the submission"
    assert client.sent[1][0] == {"type": "user.tool_confirmation", "tool_use_id": "tu_1", "result": "deny"}


def test_anthropic_run_needs_environment(tmp_path, content, registry):
    provider = make_anthropic(tmp_path, FakeClient())
    with pytest.raises(ProviderError, match="ANTHROPIC_ENVIRONMENT_ID"):
        provider.run_agent(load_agent_spec(ContentStore(str(content)), "demo"), registry, "x")


def test_factory_picks_provider_and_rejects_unknown(tmp_path):
    assert make_provider(Settings(provider_state_file=str(tmp_path / "s.json"))).name == "anthropic"
    with pytest.raises(ProviderError, match="Unknown LLM_PROVIDER"):
        make_provider(Settings(llm_provider="nope"))


# --- API endpoints ---------------------------------------------------------------------------

def test_sync_endpoint_requires_deployer_and_reports_provider_errors(content):
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(content), deployer_token="d", user_token="u", llm_provider="nope"
    )
    try:
        client = TestClient(app)
        assert client.post("/api/skills/provider/sync").status_code == 401
        assert client.post("/api/skills/provider/sync", headers={"Authorization": "Bearer u"}).status_code == 403
        r = client.post("/api/skills/provider/sync", headers={"Authorization": "Bearer d"})
        assert r.status_code == 502 and "Unknown LLM_PROVIDER" in r.json()["detail"]

        catalog = client.get("/api/skills/catalog").json()
        assert catalog["total"] == 2 and catalog["invalid"] == {}
        assert client.get("/api/skills/catalog/demo-match").json()["files"] == ["SKILL.md", "references/rules.md"]
    finally:
        app.dependency_overrides.clear()
