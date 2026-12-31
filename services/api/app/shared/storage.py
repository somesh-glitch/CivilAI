"""Safe SHA-256 content-addressed artifact storage helper (zero path traversal)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings

_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,12}$")


def sanitize_extension(filename: str, *, allowed_extensions: set[str]) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in allowed_extensions or not _SAFE_EXT.match(ext):
        raise ValueError(f"Unsupported or invalid file extension '{ext}'. Allowed: {sorted(allowed_extensions)}")
    return ext


def write_artifact_bytes(*, artifact_id: UUID, extension: str, data: bytes) -> tuple[str, str, int]:
    """Persist bytes safely under CIVILAI_STORAGE_ROOT/{artifact_id}{ext}.

    Returns (storage_key, sha256_hex, size_bytes).
    """
    settings = get_settings()
    root = Path(settings.civilai_storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    if not _SAFE_EXT.match(extension):
        raise ValueError(f"Invalid extension '{extension}'")

    storage_key = f"{artifact_id}{extension}"
    dest = (root / storage_key).resolve()
    if dest.parent != root:
        raise ValueError("Path traversal detected.")

    dest.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return storage_key, digest, len(data)


def read_artifact_bytes(*, storage_key: str) -> bytes:
    """Safely read bytes for a previously stored storage_key."""
    settings = get_settings()
    root = Path(settings.civilai_storage_root).resolve()
    if "/" in storage_key or "\\" in storage_key or ".." in storage_key:
        raise ValueError("Invalid storage_key.")
    target = (root / storage_key).resolve()
    if target.parent != root or not target.is_file():
        raise FileNotFoundError(f"Artifact '{storage_key}' not found.")
    return target.read_bytes()
