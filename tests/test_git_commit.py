"""Saving a skill commits it to the `dev` branch with [skip ci] and pushes.

Everything runs against throwaway repos in tmp_path; no real remote is touched.
"""
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

USER = {"Authorization": "Bearer user-token"}
URL = "/api/programs/demo-program/skills/match"
ORIGINAL = "---\nname: demo-program-match\ndescription: Demo.\n---\n\n# Original\n"
EDITED = "---\nname: demo-program-match\ndescription: Demo.\n---\n\n# Edited\n"


def git(cwd, *args):
    r = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args],
        cwd=cwd, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def repos(tmp_path):
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    work = tmp_path / "work"
    git(tmp_path, "init", "--bare", "-b", "dev", str(remote))
    git(tmp_path, "init", "-b", "dev", str(seed))
    skill = seed / "skills" / "demo-program-match"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_bytes(ORIGINAL.encode())
    git(seed, "add", ".")
    git(seed, "commit", "-m", "initial")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "origin", "dev")
    git(tmp_path, "clone", str(remote), str(work))
    return remote, seed, work


@pytest.fixture
def client(repos):
    _, _, work = repos
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(work),
        user_token="user-token",
        deployer_token="deploy-token",
        git_commit_enabled=True,
        git_branch="dev",
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def _file(work):
    return work / "skills" / "demo-program-match" / "SKILL.md"


def test_save_commits_with_skip_ci_and_pushes(client, repos):
    remote, _, work = repos
    r = client.put(URL, headers=USER, json={"content": EDITED})
    assert r.status_code == 200
    assert r.json()["commit"]
    message = git(remote, "log", "-1", "--format=%s", "dev")
    assert message.endswith("[skip ci]")
    assert "demo-program" in message
    assert git(remote, "show", "dev:skills/demo-program-match/SKILL.md").replace("\r", "") == EDITED.strip()
    assert git(work, "status", "--porcelain") == ""  # nothing left uncommitted


def test_only_the_edited_file_is_committed(client, repos):
    remote, _, work = repos
    (work / "notes.txt").write_text("unrelated work in progress")
    git(work, "add", "notes.txt")  # even staged changes must stay out of the commit
    assert client.put(URL, headers=USER, json={"content": EDITED}).status_code == 200
    assert git(remote, "show", "--name-only", "--format=", "dev") == "skills/demo-program-match/SKILL.md"
    assert "notes.txt" in git(work, "status", "--porcelain")  # still staged locally


def test_push_failure_restores_file_and_history(client, repos):
    remote, _, work = repos
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho rejected by test >&2\nexit 1\n")
    hook.chmod(0o755)
    head_before = git(work, "rev-parse", "HEAD")
    before = _file(work).read_bytes()
    r = client.put(URL, headers=USER, json={"content": EDITED})
    assert r.status_code == 502
    assert r.json()["detail"]["code"] == "commit_failed"
    assert _file(work).read_bytes() == before
    assert git(work, "rev-parse", "HEAD") == head_before
    assert git(work, "status", "--porcelain") == ""
    # the API still shows the old text, so UI and git agree
    assert "# Original" in client.get(URL, headers=USER).json()["content"]


def test_wrong_branch_is_refused(client, repos):
    _, _, work = repos
    git(work, "checkout", "-b", "feature")
    before = _file(work).read_bytes()
    r = client.put(URL, headers=USER, json={"content": EDITED})
    assert r.status_code == 502
    assert "expected 'dev'" in r.json()["detail"]["message"]
    assert _file(work).read_bytes() == before


def test_unchanged_content_makes_no_commit(client, repos):
    remote, _, work = repos
    head = git(remote, "rev-parse", "dev")
    r = client.put(URL, headers=USER, json={"content": ORIGINAL})
    assert r.status_code == 200
    assert r.json()["commit"] is None
    assert git(remote, "rev-parse", "dev") == head


def test_remote_ahead_is_fast_forwarded_first(client, repos):
    remote, seed, work = repos
    (seed / "other.txt").write_text("someone else pushed")
    git(seed, "add", "other.txt")
    git(seed, "commit", "-m", "other change")
    git(seed, "push", "origin", "dev")
    assert client.put(URL, headers=USER, json={"content": EDITED}).status_code == 200
    assert (work / "other.txt").exists()
    assert git(remote, "log", "--format=%s", "dev").splitlines()[1] == "other change"


def test_disabled_by_default_makes_no_commit(repos):
    remote, _, work = repos
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(work), user_token="user-token"
    )
    try:
        head = git(remote, "rev-parse", "dev")
        r = TestClient(app).put(URL, headers=USER, json={"content": EDITED})
        assert r.status_code == 200
        assert r.json()["commit"] is None
        assert git(remote, "rev-parse", "dev") == head
    finally:
        app.dependency_overrides.clear()
