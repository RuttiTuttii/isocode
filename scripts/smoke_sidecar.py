"""Run a freshly built core executable the way the app will, fail loudly if it is broken.

    python scripts/smoke_sidecar.py dist/harness            (dist/harness.exe on windows)

PyInstaller happily produces a binary that dies on first start (a missing data file, a missing native library),
so the release must not be published before the binary has initialised a project from its own bundled files.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path


def run(cmd: list[str]) -> str:
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=120, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise SystemExit(f"FAIL {' '.join(cmd)}\nexit {done.returncode}\n{done.stdout}\n{done.stderr}")
    return done.stdout


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    exe = str(Path(sys.argv[1]).resolve())
    run([exe, "--help"])
    with tempfile.TemporaryDirectory() as tmp:
        run([exe, "init", "--root", tmp])  # needs sql/schema.sql and config.example.yaml packed inside
        for rel in ("config.yaml", ".harness/harness.db"):
            if not (Path(tmp) / rel).is_file():
                raise SystemExit(f"FAIL init did not create {rel}")
    run([exe, "sandbox", "probe"])  # imports the sandbox stack, probes accelerators; no network, no docker needed
    print("sidecar smoke ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
