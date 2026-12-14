"""Small JSON file remembering what was pushed to a provider (skill IDs + content hashes, agent IDs).

Kept outside the content directory on purpose: CONTENT_DIR can be a git working copy and this is
runtime state, not content. Namespaced per provider, so switching providers keeps each one's state.
Use a persistent volume in a container, otherwise skills are re-uploaded after a restart.
"""
import json
import os
import threading
from pathlib import Path
from typing import Any


class ProviderState:
    def __init__(self, path: str, provider: str):
        self.path = Path(path)
        self.provider = provider
        self._lock = threading.RLock()

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}

    def get(self, section: str, key: str) -> dict[str, Any] | None:
        with self._lock:
            return self._load().get(self.provider, {}).get(section, {}).get(key)

    def section(self, section: str) -> dict[str, Any]:
        with self._lock:
            return dict(self._load().get(self.provider, {}).get(section, {}))

    def put(self, section: str, key: str, value: dict[str, Any]) -> None:
        with self._lock:
            data = self._load()
            data.setdefault(self.provider, {}).setdefault(section, {})[key] = value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            os.replace(tmp, self.path)
