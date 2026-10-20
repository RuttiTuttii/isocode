"""Build the core as a single executable for the Tauri shell, on any OS.

    python scripts/build_sidecar.py            (needs: project deps + pyinstaller + wasmtime in this python, rustc for the triple)

Output: ui/src-tauri/binaries/harness-<target-triple>[.exe], the name Tauri's externalBin expects. The sandbox files
(build/wasi-assets) are NOT packed into the executable: Tauri ships them as app resources and the core is pointed at
them with HARNESS_WASI_DIR, otherwise PyInstaller would unpack 44 MB on every call.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def target_triple() -> str:
    if os.environ.get("TARGET_TRIPLE"):
        return os.environ["TARGET_TRIPLE"]
    out = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    match = re.search(r"^host: (\S+)", out, re.MULTILINE)
    if not match:
        raise SystemExit("cannot detect the target triple, set TARGET_TRIPLE")
    return match.group(1)


def main() -> int:
    triple = target_triple()
    exe = ".exe" if "windows" in triple else ""
    sep = os.pathsep  # PyInstaller wants ';' on Windows and ':' elsewhere
    work = ROOT / "build" / "pyinstaller"
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--name", "harness",
            "--distpath", str(ROOT / "dist"), "--workpath", str(work), "--specpath", str(work),
            "--paths", str(ROOT / "src"),
            "--add-data", f"{ROOT / 'sql' / 'schema.sql'}{sep}sql",
            "--add-data", f"{ROOT / 'config.example.yaml'}{sep}.",
            "--collect-all", "wasmtime",  # the engine library lives next to the package, not in an import
            str(ROOT / "src" / "harness" / "__main__.py"),
        ],
        check=True,
    )
    dest_dir = ROOT / "ui" / "src-tauri" / "binaries"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"harness-{triple}{exe}"
    shutil.copy(ROOT / "dist" / f"harness{exe}", dest)
    print(f"built {dest} ({dest.stat().st_size // 1024 // 1024} MiB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
