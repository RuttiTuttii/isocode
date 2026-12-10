"""fetch and verify the guest image into ~/.harness/images/<arch>, user dir only, no admin.

source is a manifest.json url or a local path (offline bundle on a usb stick).
integrity is checked with sha256 from the manifest; authenticity needs manifest signing (not done yet).
"""

from __future__ import annotations

import hashlib
import json
import lzma
import shutil
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin

import httpx

from harness.sandbox.probe import normalize_arch
from harness.sandbox.vm import image_dir

Progress = Callable[[str, int, int], None]


def _home() -> Path:
    # HARNESS_HOME moves the whole ~/.harness folder (tests, locked down profiles), images and probes included
    from harness.gitprovision import harness_home

    return harness_home()


class InstallError(RuntimeError):
    pass


def _is_url(source: str) -> bool:
    return source.startswith(("http://", "https://"))


def _read_manifest(source: str) -> tuple[dict, str]:
    if _is_url(source):
        resp = httpx.get(source, follow_redirects=True, timeout=30)
        resp.raise_for_status()
        return resp.json(), source
    path = Path(source)
    if path.is_dir():
        path = path / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8")), str(path)


def _fetch(base: str, asset: str, dest: Path, progress: Progress | None) -> None:
    # resume is intentionally simple: restart the file, assets are ~100-250 MB
    if _is_url(base):
        with httpx.stream("GET", urljoin(base, asset), follow_redirects=True, timeout=60) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            done = 0
            with dest.open("wb") as fh:
                for chunk in resp.iter_bytes(1 << 20):
                    fh.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(asset, done, total)
    else:
        src = Path(base).parent / asset
        if not src.is_file():
            raise InstallError(f"bundle is missing {asset}")
        shutil.copyfile(src, dest)
        if progress:
            size = dest.stat().st_size
            progress(asset, size, size)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def install_image(
    source: str, home: Path | None = None, arch: str | None = None, progress: Progress | None = None
) -> Path:
    # downloads into a staging dir, verifies every file, then swaps it in atomically
    import platform

    home = home or _home()
    arch = arch or normalize_arch(platform.machine())
    manifest, base = _read_manifest(source)
    entry = next((img for img in manifest.get("images", []) if img.get("arch") == arch), None)
    if entry is None:
        raise InstallError(f"no image for {arch} in manifest")
    target = image_dir(home, arch)
    staging = target.with_name(arch + ".staging")
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        for f in entry["files"]:
            tmp = staging / (f["name"] + ".part")
            _fetch(base, f.get("asset", f["name"]), tmp, progress)
            if _sha256(tmp) != f["sha256"]:
                raise InstallError(f"checksum mismatch for {f['name']}, refusing to install")
            if f["name"].endswith(".xz"):
                with lzma.open(tmp, "rb") as src, (staging / f["name"][:-3]).open("wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                tmp.unlink()
            else:
                tmp.rename(staging / f["name"])
        shutil.rmtree(target, ignore_errors=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target
