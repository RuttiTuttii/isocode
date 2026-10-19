"""Fetch the files of the built-in sandbox into build/wasi-assets (layout read by harness.sandbox.wasi).

    python scripts/fetch_wasi_assets.py [--out build/wasi-assets]

python.wasm and the stdlib come from the vmware-labs webassembly-language-runtimes release pinned below and are
checked against the sha256 recorded here. pytest and its pure-python dependencies are installed with pip --target
(any host python works, the packages contain no native code).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

BASE = "https://github.com/vmware-labs/webassembly-language-runtimes/releases/download/python%2F3.12.0%2B20231211-040d5a6"
FILES = {
    "python-3.12.0.wasm": "e5dc5a398b07b54ea8fdb503bf68fb583d533f10ec3f930963e02b9505f7a763",
    "python-3.12.0-wasi-sdk-20.0.tar.gz": "6c1cddbb69ae09e87eee2906bdc70539bff5f2969818a6f8457d4e6a6eb67d4d",
}
PIP_PACKAGES = ["pytest==9.1.1", "pluggy==1.7.0", "iniconfig==2.3.1", "packaging==26.3", "pygments==2.21.0"]


def download(name: str, expected: str, dest: Path) -> Path:
    target = dest / name
    with urllib.request.urlopen(f"{BASE}/{name}", timeout=120) as resp, target.open("wb") as out:
        shutil.copyfileobj(resp, out)
    actual = hashlib.sha256(target.read_bytes()).hexdigest()
    if actual != expected:
        raise SystemExit(f"{name}: sha256 mismatch, got {actual}, expected {expected}")
    print(f"ok  {name}  {target.stat().st_size // 1024} KiB")
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path(__file__).resolve().parents[1] / "build" / "wasi-assets"))
    out = Path(parser.parse_args().out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw)
        shutil.copy(download("python-3.12.0.wasm", FILES["python-3.12.0.wasm"], tmp), out / "python.wasm")
        tar = download("python-3.12.0-wasi-sdk-20.0.tar.gz", FILES["python-3.12.0-wasi-sdk-20.0.tar.gz"], tmp)
        with tarfile.open(tar) as archive:
            members = [m for m in archive.getmembers() if m.name.startswith("usr/local/lib/") and ".." not in m.name]
            archive.extractall(out, members=members)  # noqa: S202  (members filtered to one subtree, digest-checked archive)
    site = out / "site"
    subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", "--no-compile", "--target", str(site), *PIP_PACKAGES],
        check=True,
    )
    for junk in list(site.glob("bin")) + list(site.rglob("__pycache__")):
        shutil.rmtree(junk, ignore_errors=True)
    # digests of every file, `harness preflight` re-checks them on each start (python.wasm is also pinned in the code)
    files = {
        path.relative_to(out).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(out.rglob("*"))
        if path.is_file()
    }
    (out / "manifest.json").write_text(json.dumps({"files": files}, indent=0), encoding="utf-8")
    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file())
    print(f"assets ready in {out} ({total // 1024 // 1024} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
