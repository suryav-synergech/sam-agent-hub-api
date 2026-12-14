import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app

DEPLOY = {"Authorization": "Bearer deploy-token"}
USER = {"Authorization": "Bearer user-token"}

SKILL = """---
name: demo-program-{kind}
description: Evaluates a demo submission. Second sentence is dropped.
metadata:
  program: "Demo Program"
---

# Demo {kind}
"""


@pytest.fixture
def client(tmp_path):
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(tmp_path), deployer_token="deploy-token", user_token="user-token"
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _deploy(client, kind, name, content):
    r = client.put(
        f"/api/skills/{name}", headers=DEPLOY, files={"file": ("SKILL.md", content.encode())}
    )
    assert r.status_code == 200


def test_programs_require_auth(client):
    assert client.get("/api/programs").status_code == 401


def test_list_and_get_program(client):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    _deploy(client, "score", "demo-program-score", SKILL.format(kind="score"))
    listing = client.get("/api/programs", headers=USER).json()
    assert listing == [
        {"id": "demo-program", "name": "Demo Program", "description": "Evaluates a demo submission.",
         "practiceGroup": None}
    ]
    assert client.get("/api/programs/demo-program", headers=USER).json()["name"] == "Demo Program"
    assert client.get("/api/programs/missing", headers=USER).status_code == 404


def test_program_with_only_one_skill(client):
    _deploy(client, "score", "solo-score", SKILL.format(kind="score"))
    assert [p["id"] for p in client.get("/api/programs", headers=USER).json()] == ["solo"]


def test_get_skill(client):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    body = client.get("/api/programs/demo-program/skills/match", headers=USER).json()
    assert body["programId"] == "demo-program"
    assert body["kind"] == "match"
    assert body["fileName"] == "demo-program-match/SKILL.md"
    assert "# Demo match" in body["content"]
    assert body["updatedAt"]
    assert client.get("/api/programs/demo-program/skills/score", headers=USER).status_code == 404
    assert client.get("/api/programs/demo-program/skills/bogus", headers=USER).status_code == 422


URL = "/api/programs/demo-program/skills/match"
EDITED = SKILL.format(kind="match") + "\nEdited line.\n"


def test_put_skill_by_user_and_reread(client):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    r = client.put(URL, headers=USER, json={"content": EDITED})
    assert r.status_code == 200
    assert r.json()["content"] == EDITED
    assert client.get(URL, headers=USER).json()["content"] == EDITED


@pytest.mark.parametrize("eol", ["\r\n", "\n"])
def test_put_skill_keeps_line_endings(client, tmp_path, eol):
    folder = tmp_path / "skills" / "demo-program-match"
    folder.mkdir(parents=True)
    original = SKILL.format(kind="match").replace("\n", eol)
    (folder / "SKILL.md").write_bytes(original.encode())
    r = client.put(URL, headers=USER, json={"content": EDITED})
    assert r.status_code == 200
    assert (folder / "SKILL.md").read_bytes() == EDITED.replace("\n", eol).encode()
    assert r.json()["content"] == EDITED  # the API always hands the editor LF text


def test_get_returns_etag_and_put_changes_it(client):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    first = client.get(URL, headers=USER).json()["etag"]
    saved = client.put(URL, headers=USER, json={"content": EDITED, "baseEtag": first}).json()
    assert saved["etag"] != first
    assert client.get(URL, headers=USER).json()["etag"] == saved["etag"]


def test_put_with_stale_etag_is_a_conflict(client):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    stale = client.get(URL, headers=USER).json()["etag"]
    # someone else saves first
    assert client.put(URL, headers=USER, json={"content": EDITED}).status_code == 200
    r = client.put(URL, headers=USER, json={"content": EDITED + "mine\n", "baseEtag": stale})
    assert r.status_code == 409
    assert r.json()["detail"]["code"] == "conflict"
    assert client.get(URL, headers=USER).json()["content"] == EDITED  # their edit survives


@pytest.mark.parametrize(
    "content,fragment",
    [
        ("", "empty"),
        ("# no frontmatter\n", "frontmatter"),
        ("---\nname: [unclosed\n---\nbody\n", "valid YAML"),
        ("---\nname: wrong-name\ndescription: x\n---\n", "must be 'demo-program-match'"),
        ("---\nname: demo-program-match\n---\n", "'description' is required"),
    ],
)
def test_put_rejects_invalid_skill_and_leaves_file_alone(client, content, fragment):
    _deploy(client, "match", "demo-program-match", SKILL.format(kind="match"))
    r = client.put(URL, headers=USER, json={"content": content})
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert detail["code"] == "invalid"
    assert any(fragment in e for e in detail["errors"])
    assert "# Demo match" in client.get(URL, headers=USER).json()["content"]


def test_put_skill_requires_auth_and_valid_id(client):
    assert (
        client.put("/api/programs/demo-program/skills/match", json={"content": "x"}).status_code == 401
    )
    r = client.put("/api/programs/..%2Fx/skills/match", headers=USER, json={"content": "x"})
    assert r.status_code in (400, 404)


def test_program_agent_yaml(client):
    yaml_text = "name: Demo Agent\nmodel:\n  id: x\n"
    r = client.put("/api/agents/Demo-Program", headers=DEPLOY, files={"file": ("Demo-Program.yaml", yaml_text.encode())})
    assert r.status_code == 200
    body = client.get("/api/programs/demo-program/agent", headers=USER).json()
    assert body["programId"] == "demo-program"
    assert body["fileName"] == "Demo-Program.yaml"
    assert body["content"] == yaml_text
    assert client.get("/api/programs/other/agent", headers=USER).status_code == 404
    assert client.get("/api/programs/demo-program/agent").status_code == 401


def test_program_agent_loose_file(tmp_path):
    from app.services import agent_service
    from app.services.content_store import ContentStore

    (tmp_path / "agents").mkdir()
    (tmp_path / "agents" / "Texas-FAIR-Plan-POA.yaml").write_bytes(b"name: x\r\n")
    got = agent_service.get_program_agent(ContentStore(str(tmp_path)), "texas-fair-plan-poa")
    assert got and got.fileName == "Texas-FAIR-Plan-POA.yaml" and got.content == "name: x\n"
