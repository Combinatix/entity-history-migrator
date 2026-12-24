"""Verified snapshots of local HA Store envelopes for offline schema checks."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path


@dataclass(frozen=True)
class LocalState:
    path: Path
    raw: bytes
    version: int
    data: object

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.raw).hexdigest()

    def export_storage(self, backup: Path, writer) -> None:
        writer(backup / self.path.name, self.raw)

    def reset_storage(self, name: str) -> None:
        if self.path.is_symlink() or self.path.read_bytes() != self.raw:
            raise ValueError(f"{name} changed during reset; restore the backup before reload")
        self.path.unlink()


def read_snapshots(directory: Path, stores: dict[str, tuple[str, int]]) -> dict[str, LocalState]:
    """Read only the explicitly named files, never all HA storage."""
    result = {}
    for name, (key, _) in stores.items():
        path = directory / key
        try:
            if path.is_symlink():
                raise ValueError(f"{name} storage is a symbolic link")
            raw = path.read_bytes()
        except FileNotFoundError:
            continue
        envelope = json.loads(raw)
        if (not isinstance(envelope, dict) or envelope.get("key") != key
                or type(envelope.get("version")) is not int
                or envelope["version"] < 1 or "data" not in envelope
                or type(envelope.get("minor_version", 1)) is not int
                or envelope.get("minor_version", 1) != 1):
            raise ValueError(f"Invalid {name} storage envelope; restore matching metadata")
        result[name] = LocalState(path, raw, envelope["version"], envelope["data"])
    return result
