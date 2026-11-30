import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app

DEPLOY = {"Authorization": "Bearer deploy-token"}
USER = {"Authorization": "Bearer user-token"}

AGENT_YAML = b"""name: Demo Underwriting Agent
model:
  id: claude-sonnet-5-5
system: |

  You are a specialized underwriting agent.
  More text.
metadata:
  version: "1.2"
"""


@pytest.fixture
def client(tmp_path):
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(tmp_path), deployer_token="deploy-token", user_token="user-token"
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n, c in files.items():
            zf.writestr(n, c)
    return buf.getvalue()


def test_health_open(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_version_under_prefix(client):
    assert client.get("/api/version").json()["version"]


def test_requires_auth(client):
    assert client.get("/api/skills").status_code == 401
    assert client.get("/api/agents").status_code == 401
    assert client.get("/api/skills", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_user_cannot_write(client):
    r = client.put("/api/skills/x", headers=USER, files={"file": ("x.md", b"hi")})
    assert r.status_code == 403


def test_put_get_delete_zip(client):
    z = _zip({"SKILL.md": "# skill"})
    r = client.put("/api/skills/demo", headers=DEPLOY, files={"file": ("demo.zip", z)})
    assert r.status_code == 200 and r.json()["files"] == ["SKILL.md"]
    assert client.get("/api/skills", headers=USER).json()["items"] == ["demo"]
    assert client.get("/api/skills/demo/files/SKILL.md", headers=USER).content == b"# skill"
    assert client.delete("/api/skills/demo", headers=DEPLOY).status_code == 200
    assert client.get("/api/skills/demo", headers=USER).status_code == 404


def test_unknown_kind_and_traversal(client):
    assert client.get("/api/bogus", headers=USER).status_code == 404
    z = _zip({"../evil.txt": "x"})
    r = client.put("/api/skills/bad", headers=DEPLOY, files={"file": ("bad.zip", z)})
    assert r.status_code == 400


def test_agents_list_matches_ui_shape(client):
    assert client.get("/api/agents", headers=USER).json() == []
    r = client.put("/api/agents/demo", headers=DEPLOY, files={"file": ("demo.yaml", AGENT_YAML)})
    assert r.status_code == 200
    items = client.get("/api/agents", headers=USER).json()
    assert len(items) == 1
    a = items[0]
    assert a["id"] == "demo"
    assert a["name"] == "Demo Underwriting Agent"
    assert a["description"] == "You are a specialized underwriting agent."
    assert a["version"] == "1.2"
    assert a["status"] == "online"
    assert a["lastSeenAt"]


def test_agent_detail_and_missing(client):
    client.put("/api/agents/demo", headers=DEPLOY, files={"file": ("demo.yaml", AGENT_YAML)})
    assert client.get("/api/agents/demo", headers=USER).json()["id"] == "demo"
    assert client.get("/api/agents/nope", headers=USER).status_code == 404


def test_bad_yaml_is_error_status(client):
    client.put("/api/agents/broken", headers=DEPLOY, files={"file": ("b.yaml", b"name: [unclosed")})
    assert client.get("/api/agents/broken", headers=USER).json()["status"] == "error"
