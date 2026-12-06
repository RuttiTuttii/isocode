"""project-level mcp servers stay off until the person trusts that exact .mcp.json (sha256), the record lives in $HARNESS_HOME."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def atomic_write_private(path: Path, text: str) -> None:
    # write next to the file with mode 0600 and swap, a crash must not leave half a file behind
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def trust_path() -> Path:
    from harness.gitprovision import harness_home

    return harness_home() / "mcp-trust.json"


def project_mcp_file(root: str | Path) -> Path:
    return Path(root).expanduser().resolve() / ".mcp.json"


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read() -> dict[str, Any]:
    try:
        data = json.loads(trust_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"projects": {}}
    if not isinstance(data, dict) or not isinstance(data.get("projects"), dict):
        return {"projects": {}}
    return data


def trust_state(root: str | Path) -> dict[str, Any]:
    # state: no_file, untrusted, trusted, or changed (trusted once, the file differs now)
    path = project_mcp_file(root)
    key = str(path.parent)
    if not path.is_file():
        return {"root": key, "path": str(path), "state": "no_file", "sha256": "", "trusted_sha256": ""}
    current = file_sha256(path)
    record = _read()["projects"].get(key)
    stored = str(record.get("sha256", "")) if isinstance(record, dict) else ""
    state = "untrusted" if not stored else "trusted" if stored == current else "changed"
    return {"root": key, "path": str(path), "state": state, "sha256": current, "trusted_sha256": stored}


def trust_project(root: str | Path) -> dict[str, Any]:
    path = project_mcp_file(root)
    if not path.is_file():
        raise ValueError(f"no .mcp.json in {path.parent}")
    data = _read()
    data["projects"][str(path.parent)] = {
        "sha256": file_sha256(path), "trusted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    atomic_write_private(trust_path(), json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return trust_state(root)


def untrust_project(root: str | Path) -> bool:
    key = str(project_mcp_file(root).parent)
    data = _read()
    if data["projects"].pop(key, None) is None:
        return False
    atomic_write_private(trust_path(), json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return True
