"""Token handling, clone-on-first-use and remote-URL switching for GitSync."""
import base64
import shutil
import subprocess

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import app
from app.services.git_sync import GitSync, GitSyncError, make_git_sync

needs_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

USER = {"Authorization": "Bearer user-token"}
URL = "/api/programs/demo-program/skills/match"
ORIGINAL = "---\nname: demo-program-match\ndescription: Demo.\n---\n\n# Original\n"
EDITED = "---\nname: demo-program-match\ndescription: Demo.\n---\n\n# Edited\n"


def git(cwd, *args):
    r = subprocess.run(
        ["git", "-c", "user.name=T", "-c", "user.email=t@t", *args], cwd=cwd, capture_output=True, text=True
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _sync(tmp_path, **kw):
    return GitSync(str(tmp_path / "repo"), **kw)


# ---- authentication: no git needed ------------------------------------------------------


def test_basic_auth_env_is_scoped_to_the_host(tmp_path):
    sync = _sync(tmp_path, token="s3cret", username="bot")
    env = sync._auth_env("https://dev.azure.com/org/project/_git/sam-anthropic")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://dev.azure.com/.extraheader"
    expected = base64.b64encode(b"bot:s3cret").decode()
    assert env["GIT_CONFIG_VALUE_0"] == f"Authorization: Basic {expected}"


def test_bearer_auth_env(tmp_path):
    sync = _sync(tmp_path, token="tok", auth_style="bearer")
    env = sync._auth_env("https://github.com/org/repo.git")
    assert env["GIT_CONFIG_VALUE_0"] == "Authorization: Bearer tok"


def test_user_info_in_url_is_not_used_as_scope(tmp_path):
    sync = _sync(tmp_path, token="t")
    env = sync._auth_env("https://org@dev.azure.com/org/p/_git/r")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://dev.azure.com/.extraheader"


@pytest.mark.parametrize("url", ["/some/local/path", "file:///x/y.git", "git@github.com:org/r.git", ""])
def test_no_token_is_sent_to_non_http_remotes(tmp_path, url):
    assert _sync(tmp_path, token="s3cret")._auth_env(url) == {}


def test_no_auth_without_a_token(tmp_path):
    assert _sync(tmp_path)._auth_env("https://github.com/org/repo.git") == {}


def test_token_is_redacted_from_messages(tmp_path):
    sync = _sync(tmp_path, token="s3cret", username="bot")
    header = base64.b64encode(b"bot:s3cret").decode()
    text = sync._redact(f"failed with s3cret and Basic {header}")
    assert "s3cret" not in text
    assert header not in text


def test_make_git_sync_is_none_when_disabled():
    assert make_git_sync(Settings()) is None


def test_make_git_sync_reads_settings(tmp_path):
    s = Settings(
        content_dir=str(tmp_path),
        git_commit_enabled=True,
        git_remote_url="https://github.com/o/r.git",
        git_token="t",
        git_auth_style="bearer",
        git_branch="dev",
    )
    sync = make_git_sync(s)
    assert (sync.remote_url, sync.token, sync.auth_style, sync.branch) == (
        "https://github.com/o/r.git", "t", "bearer", "dev",
    )


# ---- clone on first use and URL switching: need git -------------------------------------


@pytest.fixture
def remote(tmp_path):
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    git(tmp_path, "init", "--bare", "-b", "dev", str(remote))
    git(tmp_path, "init", "-b", "dev", str(seed))
    skill = seed / "skills" / "demo-program-match"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_bytes(ORIGINAL.encode())
    git(seed, "add", ".")
    git(seed, "commit", "-m", "initial")
    git(seed, "remote", "add", "origin", str(remote))
    git(seed, "push", "origin", "dev")
    return remote


@needs_git
def test_ensure_repo_clones_when_missing(tmp_path, remote):
    sync = _sync(tmp_path, remote_url=str(remote))
    sync.ensure_repo()
    assert (tmp_path / "repo" / "skills" / "demo-program-match" / "SKILL.md").exists()
    assert git(tmp_path / "repo", "rev-parse", "--abbrev-ref", "HEAD") == "dev"


@needs_git
def test_ensure_repo_is_a_noop_when_already_cloned(tmp_path, remote):
    sync = _sync(tmp_path, remote_url=str(remote))
    sync.ensure_repo()
    (tmp_path / "repo" / "marker.txt").write_text("keep me")
    sync.ensure_repo()
    assert (tmp_path / "repo" / "marker.txt").read_text() == "keep me"


@needs_git
def test_ensure_repo_refuses_a_non_empty_non_repo_folder(tmp_path, remote):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "stuff.txt").write_text("not a repo")
    with pytest.raises(GitSyncError, match="not empty"):
        _sync(tmp_path, remote_url=str(remote)).ensure_repo()


def test_ensure_repo_needs_a_url_to_clone(tmp_path):
    with pytest.raises(GitSyncError, match="GIT_REMOTE_URL"):
        _sync(tmp_path).ensure_repo()


@needs_git
def test_changing_the_remote_url_repoints_origin(tmp_path, remote):
    _sync(tmp_path, remote_url=str(remote)).ensure_repo()
    other = tmp_path / "other.git"
    shutil.copytree(remote, other)
    _sync(tmp_path, remote_url=str(other)).ensure_repo()  # e.g. GitHub -> Azure DevOps
    assert git(tmp_path / "repo", "remote", "get-url", "origin") == str(other)


@needs_git
def test_first_save_clones_then_commits_and_pushes(tmp_path, remote):
    """The API starts with no clone at all; the first save sets everything up."""
    work = tmp_path / "work"
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(work),
        user_token="user-token",
        git_commit_enabled=True,
        git_remote_url=str(remote),
        git_branch="dev",
    )
    try:
        r = TestClient(app).put(URL, headers=USER, json={"content": EDITED})
        assert r.status_code == 200, r.text
        assert r.json()["commit"]
        assert git(remote, "log", "-1", "--format=%s", "dev").endswith("[skip ci]")
    finally:
        app.dependency_overrides.clear()


@needs_git
def test_clone_failure_is_reported_and_nothing_is_saved(tmp_path):
    work = tmp_path / "work"
    app.dependency_overrides[get_settings] = lambda: Settings(
        content_dir=str(work),
        user_token="user-token",
        git_commit_enabled=True,
        git_remote_url=str(tmp_path / "does-not-exist.git"),
    )
    try:
        r = TestClient(app).put(URL, headers=USER, json={"content": EDITED})
        assert r.status_code == 502
        assert r.json()["detail"]["code"] == "commit_failed"
    finally:
        app.dependency_overrides.clear()
