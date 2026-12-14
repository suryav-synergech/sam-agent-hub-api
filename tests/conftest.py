"""Keep tests independent of the developer's machine.

Settings reads `.env` and the process environment, so a local `.env` (for example with
GIT_COMMIT_ENABLED=true) would change test behaviour. Tests build Settings explicitly instead.
"""
import os

import pytest

from app.core.config import Settings


@pytest.fixture(autouse=True)
def _isolate_settings_from_local_env(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in list(os.environ):
        if name.startswith(("GIT_", "AZURE_", "SUBMISSIONS_", "LLM_", "ANTHROPIC_", "PROVIDER_")) or name in {
            "CONTENT_DIR", "DEPLOYER_TOKEN", "USER_TOKEN", "APP_ENV", "CORS_ORIGINS",
        }:
            monkeypatch.delenv(name, raising=False)
