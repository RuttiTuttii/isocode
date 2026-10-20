"""write manifest.part.json next to built image files: sha256 + size per file."""

import hashlib
import json
import sys
from pathlib import Path

FILES = ["vmlinuz", "initrd.img", "rootfs.qcow2.xz"]


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(arch: str, out: str) -> None:
    out_dir = Path(out)
    files = [{"name": n, "sha256": digest(out_dir / n), "size": (out_dir / n).stat().st_size} for n in FILES]
    (out_dir / "manifest.part.json").write_text(json.dumps({"arch": arch, "files": files}, indent=2) + "\n")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
