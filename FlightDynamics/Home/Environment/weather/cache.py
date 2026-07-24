"""Small content-addressed cache for imported weather artifacts."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


class ContentAddressedCache:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory).expanduser()

    @staticmethod
    def digest(content: bytes) -> str:
        return hashlib.sha256(content).hexdigest()

    def put(self, content: bytes, suffix: str = "") -> Path:
        if not isinstance(content, bytes):
            raise TypeError("cached content must be bytes")
        if suffix and (not suffix.startswith(".") or "/" in suffix):
            raise ValueError("cache suffix must be empty or a simple extension")
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / f"{self.digest(content)}{suffix}"
        if target.exists():
            return target
        temporary = self.directory / f".{target.name}.{os.getpid()}.tmp"
        try:
            temporary.write_bytes(content)
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return target

    def storeFile(self, source: str | Path) -> Path:
        path = Path(source)
        return self.put(path.read_bytes(), path.suffix.lower())

    def get(self, digest: str, suffix: str = "") -> Path | None:
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError("digest must be a lowercase SHA-256 hex string")
        path = self.directory / f"{digest}{suffix}"
        return path if path.is_file() else None
