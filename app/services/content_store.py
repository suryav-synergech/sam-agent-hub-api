"""Filesystem-backed store for deployed content.

Layout: <content_dir>/<kind>/<name>/...   (kind = agents|prompts|skills|skills-test)
A zip upload is extracted into the folder; a single file is saved as-is.
Swap this class for blob storage later without touching the routers.
"""
import hashlib
import io
import shutil
import zipfile
from pathlib import Path

KINDS = ("agents", "prompts", "skills", "skills-test")
_TEXT_SUFFIXES = {".md", ".txt", ".py", ".yaml", ".yml", ".json"}


class ContentStore:
    def __init__(self, root: str):
        self.root = Path(root).resolve()

    def _dir(self, kind: str, name: str) -> Path:
        if kind not in KINDS:
            raise ValueError(f"Unknown kind: {kind}")
        if not name or name in (".", "..") or "/" in name or "\\" in name:
            raise ValueError("Invalid name")
        return self.root / kind / name

    def list_names(self, kind: str) -> list[str]:
        base = self.root / kind
        if kind not in KINDS or not base.exists():
            return []
        return sorted(p.name for p in base.iterdir() if p.is_dir())

    def files(self, kind: str, name: str) -> list[str] | None:
        d = self._dir(kind, name)
        if not d.exists():
            return None
        return sorted(str(p.relative_to(d)).replace("\\", "/") for p in d.rglob("*") if p.is_file())

    def read(self, kind: str, name: str, rel: str) -> bytes | None:
        d = self._dir(kind, name)
        target = (d / rel).resolve()
        if d.resolve() not in target.parents or not target.is_file():
            return None
        return target.read_bytes()

    def digest(self, kind: str, name: str) -> str | None:
        """Content hash of one item (paths + bytes). Stable across checkouts: CRLF is normalised in
        text files, so Windows and Linux copies of the same content hash alike."""
        d = self._dir(kind, name)
        if not d.exists():
            return None
        h = hashlib.sha256()
        for rel in self.files(kind, name) or []:
            data = (d / rel).read_bytes()
            if Path(rel).suffix.lower() in _TEXT_SUFFIXES:
                data = data.replace(b"\r\n", b"\n")
            h.update(rel.encode() + b"\0" + data + b"\0")
        return h.hexdigest()

    def fingerprint(self, kind: str) -> str:
        """Cheap change detector for a whole kind (path, mtime, size of every file; no file reads)."""
        base = self.root / kind
        if kind not in KINDS or not base.exists():
            return ""
        h = hashlib.sha256()
        for p in sorted(base.rglob("*")):
            if p.is_file():
                st = p.stat()
                h.update(f"{p.relative_to(base).as_posix()}|{st.st_mtime_ns}|{st.st_size}\n".encode())
        return h.hexdigest()

    def put(self, kind: str, name: str, filename: str, data: bytes) -> list[str]:
        d = self._dir(kind, name)
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        if zipfile.is_zipfile(io.BytesIO(data)):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for member in zf.infolist():
                    dest = (d / member.filename).resolve()
                    if d.resolve() not in dest.parents and dest != d.resolve():
                        raise ValueError("Unsafe path in zip")  # zip-slip guard
                zf.extractall(d)
        else:
            (d / Path(filename).name).write_bytes(data)
        return self.files(kind, name) or []

    def delete(self, kind: str, name: str) -> bool:
        d = self._dir(kind, name)
        if not d.exists():
            return False
        shutil.rmtree(d)
        return True
