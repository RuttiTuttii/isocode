"""sandbox image distribution: manifest + tarball from a plain https host, verified, then `docker load`."""

from __future__ import annotations

import hashlib
import platform
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import httpx


class ImageError(RuntimeError):
    pass


def host_arch() -> str:
    # manifest entries use docker's names
    machine = platform.machine().lower()
    return {"x86_64": "amd64", "amd64": "amd64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine)


def image_present(runtime: str, ref: str) -> bool:
    # cheap local check, a missing runtime counts as "not present"
    try:
        done = subprocess.run([runtime, "image", "inspect", ref], capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def pick_entry(manifest: dict[str, Any], arch: str) -> dict[str, Any]:
    """Choose the tarball for this CPU. Entries: {arch, file, sha256, size}."""
    entries = manifest.get("images")
    if not isinstance(entries, list):
        raise ImageError("manifest has no images list")
    for entry in entries:
        if isinstance(entry, dict) and entry.get("arch") == arch and entry.get("file") and entry.get("sha256"):
            return entry
    have = ", ".join(str(e.get("arch")) for e in entries if isinstance(e, dict)) or "none"
    raise ImageError(f"no image for {arch} in manifest (have: {have})")


def fetch_manifest(url: str, timeout_s: float = 20.0) -> dict[str, Any]:
    try:
        resp = httpx.get(url, timeout=timeout_s, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ImageError(f"cannot read manifest {url}: {exc}") from exc
    if not isinstance(data, dict):
        raise ImageError("manifest is not a json object")
    return data


def download_verified(url: str, dest: Path, sha256: str, timeout_s: float = 600.0) -> int:
    """Stream to disk and check the digest before anything touches docker. Returns bytes written."""
    digest = hashlib.sha256()
    size = 0
    try:
        with httpx.stream("GET", url, timeout=timeout_s, follow_redirects=True) as resp:
            resp.raise_for_status()
            with dest.open("wb") as out:
                for chunk in resp.iter_bytes(1 << 20):
                    digest.update(chunk)
                    out.write(chunk)
                    size += len(chunk)
    except httpx.HTTPError as exc:
        raise ImageError(f"download failed: {exc}") from exc
    if digest.hexdigest() != sha256.lower():
        dest.unlink(missing_ok=True)
        raise ImageError(f"sha256 mismatch for {url}: got {digest.hexdigest()[:16]}…, expected {sha256[:16]}…")
    return size


def pull_image(
    manifest_url: str,
    runtime: str,
    pinned_sha256: str = "",
    arch: str = "",
) -> dict[str, Any]:
    """manifest -> pick -> download -> verify -> docker load. `pinned_sha256` (from config) beats the manifest."""
    manifest = fetch_manifest(manifest_url)
    entry = pick_entry(manifest, arch or host_arch())
    expected = pinned_sha256 or str(entry["sha256"])
    file_url = str(entry["file"])
    if not file_url.startswith(("http://", "https://")):
        file_url = manifest_url.rsplit("/", 1)[0] + "/" + file_url.lstrip("/")
    with tempfile.TemporaryDirectory(prefix="isocode-image-") as raw:
        tarball = Path(raw) / "image.tar.gz"
        size = download_verified(file_url, tarball, expected)
        done = subprocess.run([runtime, "load", "-i", str(tarball)], capture_output=True, text=True, timeout=600)
        if done.returncode != 0:
            raise ImageError(f"{runtime} load failed: {(done.stderr or done.stdout).strip()[:400]}")
    return {
        "name": manifest.get("name"),
        "tag": manifest.get("tag"),
        "arch": entry.get("arch"),
        "bytes": size,
        "sha256": expected,
    }
