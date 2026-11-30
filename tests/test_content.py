import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app

DEPLOY = {"Authorization": "Bearer deploy-token"}
USER = {"Authorization": "Bearer user-token"}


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


def test_requires_auth(client):
    assert client.get("/skills").status_code == 401
    assert client.get("/skills", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_user_cannot_write(client):
    r = client.put("/skills/x", headers=USER, files={"file": ("x.md", b"hi")})
    assert r.status_code == 403


def test_put_get_delete_zip(client):
    z = _zip({"SKILL.md": "# skill"})
    r = client.put("/skills/demo", headers=DEPLOY, files={"file": ("demo.zip", z)})
    assert r.status_code == 200 and r.json()["files"] == ["SKILL.md"]
    assert client.get("/skills", headers=USER).json()["items"] == ["demo"]
    assert client.get("/skills/demo/files/SKILL.md", headers=USER).content == b"# skill"
    assert client.delete("/skills/demo", headers=DEPLOY).status_code == 200
    assert client.get("/skills/demo", headers=USER).status_code == 404


def test_single_file(client):
    r = client.put("/agents/a1", headers=DEPLOY, files={"file": ("a1.yaml", b"name: a1")})
    assert r.json()["files"] == ["a1.yaml"]


def test_unknown_kind_and_traversal(client):
    assert client.get("/bogus", headers=USER).status_code == 404
    z = _zip({"../evil.txt": "x"})
    r = client.put("/skills/bad", headers=DEPLOY, files={"file": ("bad.zip", z)})
    assert r.status_code == 400
