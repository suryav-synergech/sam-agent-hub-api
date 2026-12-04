"""Commits an edited content file straight to a branch (normally `dev`) and pushes it.

Used only when GIT_COMMIT_ENABLED=true, i.e. on the DEV API. The commit message ends
with `[skip ci]` so the Azure pipeline is not triggered by it.

Works with any HTTPS git host (GitHub today, Azure DevOps later): switching host means
changing GIT_REMOTE_URL and GIT_TOKEN, not code.

Safety rules:
  * Only the edited file is committed (`git commit -- <path>`), never other changes.
  * The repo must already be on the configured branch; the API never switches branches.
  * Before an edit the branch is fast-forwarded to the remote, so a push normally succeeds.
  * If the commit or push fails, the local commit is undone and the caller restores the
    file, so git and the stored content never disagree.
  * The token is handed to git through environment variables, scoped to the remote's host.
    It is never put in the remote URL, a command line, a git config file or an error message.
"""
import base64
import logging
import os
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger(__name__)

# One edit at a time: a git working tree cannot take two concurrent commits.
LOCK = threading.Lock()
TIMEOUT_SECONDS = 120  # a first clone can take a while


class GitSyncError(Exception):
    """Committing or pushing failed; the message is safe to show to the user."""


class GitSync:
    def __init__(
        self,
        repo_dir: str,
        branch: str = "dev",
        remote: str = "origin",
        author_name: str = "SAM Agent Hub",
        author_email: str = "sam-agent-hub@localhost",
        push: bool = True,
        remote_url: str = "",
        token: str = "",
        username: str = "git",
        auth_style: str = "basic",
    ):
        self.repo = Path(repo_dir).resolve()
        self.branch = branch
        self.remote = remote
        self.author_name = author_name
        self.author_email = author_email
        self.push = push
        self.remote_url = remote_url.strip()
        self.token = token
        self.username = username
        self.auth_style = auth_style

    # ---- authentication -------------------------------------------------------------

    def _auth_header(self) -> str:
        if self.auth_style == "bearer":
            return f"Bearer {self.token}"
        basic = base64.b64encode(f"{self.username}:{self.token}".encode()).decode()
        return f"Basic {basic}"

    def _auth_env(self, url: str) -> dict[str, str]:
        """Git config passed via environment (not argv), limited to the remote's own host."""
        if not self.token or not url.lower().startswith(("http://", "https://")):
            return {}
        parts = urlsplit(url)
        scope = f"{parts.scheme}://{parts.netloc.rsplit('@', 1)[-1]}/"  # host only, no user info
        return {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": f"http.{scope}.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: {self._auth_header()}",
        }

    def _redact(self, text: str) -> str:
        if not self.token:
            return text
        for secret in (self.token, self._auth_header().split(" ", 1)[1]):
            text = text.replace(secret, "***")
        return text

    # ---- running git ------------------------------------------------------------------

    def _run(self, args: list[str], cwd: Path, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        cmd = [
            "git",
            "-c", f"user.name={self.author_name}",
            "-c", f"user.email={self.author_email}",
            *args,
        ]
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(extra_env or {})}  # never hang on a prompt
        try:
            return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=TIMEOUT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GitSyncError(f"git could not run: {self._redact(str(e))}") from e

    def _remote_url(self) -> str:
        if self.remote_url:
            return self.remote_url
        r = self._run(["remote", "get-url", self.remote], self.repo)
        return r.stdout.strip() if r.returncode == 0 else ""

    def _git(self, *args: str, check: bool = True, cwd: Path | None = None, url: str | None = None) -> str:
        env = self._auth_env(url if url is not None else self._remote_url())
        r = self._run(list(args), cwd or self.repo, env)
        if check and r.returncode != 0:
            message = (r.stderr or r.stdout).strip() or f"git {args[0]} failed"
            raise GitSyncError(self._redact(message))
        return r.stdout.strip()

    # ---- operations -------------------------------------------------------------------

    def ensure_repo(self) -> None:
        """Clones the repo if it is not there yet, and keeps the remote URL in step with settings."""
        if (self.repo / ".git").exists():
            if self.remote_url and self._git("remote", "get-url", self.remote, check=False) != self.remote_url:
                self._git("remote", "set-url", self.remote, self.remote_url)
            return
        if not self.remote_url:
            raise GitSyncError(f"{self.repo} is not a git repository and GIT_REMOTE_URL is not set.")
        if self.repo.exists() and any(self.repo.iterdir()):
            raise GitSyncError(f"{self.repo} is not empty and not a git repository, so it cannot be cloned into.")
        self.repo.parent.mkdir(parents=True, exist_ok=True)
        log.info("Cloning %s (branch %s) into %s", self.remote_url, self.branch, self.repo)
        self._git(
            "clone", "--branch", self.branch, "--single-branch", "--origin", self.remote,
            self.remote_url, str(self.repo),
            cwd=self.repo.parent, url=self.remote_url,
        )

    def prepare(self) -> None:
        """Makes sure the repo exists, is on the right branch, and is up to date with the remote."""
        self.ensure_repo()
        current = self._git("rev-parse", "--abbrev-ref", "HEAD")
        if current != self.branch:
            raise GitSyncError(f"The repository is on branch '{current}', expected '{self.branch}'.")
        if self.push:
            self._git("fetch", self.remote, self.branch)
            self._git("merge", "--ff-only", f"{self.remote}/{self.branch}")

    def commit(self, path: Path, message: str) -> str:
        """Commits and pushes just `path`. Returns the short commit id."""
        rel = path.resolve().relative_to(self.repo).as_posix()
        self._git("add", "--", rel)
        if not self._git("diff", "--cached", "--name-only", "--", rel):
            raise GitSyncError("Nothing changed, so there is nothing to commit.")
        self._git("commit", "-m", message, "--", rel)
        sha = self._git("rev-parse", "--short", "HEAD")
        if self.push:
            try:
                self._git("push", self.remote, f"HEAD:{self.branch}")
            except GitSyncError:
                self.undo_commit(rel)
                raise
        return sha

    def undo_commit(self, rel: str) -> None:
        """Drops our last (unpushed) commit and unstages the file; other changes stay as they are."""
        self._git("reset", "--soft", "HEAD~1", check=False)
        self._git("reset", "-q", "--", rel, check=False)

    def discard_staged(self, path: Path) -> None:
        rel = path.resolve().relative_to(self.repo).as_posix()
        self._git("reset", "-q", "--", rel, check=False)


def make_git_sync(settings) -> GitSync | None:
    """Builds the GitSync described by the settings, or None when commits are turned off."""
    if not settings.git_commit_enabled:
        return None
    return GitSync(
        settings.git_repo_dir or settings.content_dir,
        branch=settings.git_branch,
        remote=settings.git_remote,
        author_name=settings.git_author_name,
        author_email=settings.git_author_email,
        push=settings.git_push,
        remote_url=settings.git_remote_url,
        token=settings.git_token,
        username=settings.git_username,
        auth_style=settings.git_auth_style,
    )
