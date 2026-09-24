"""deterministic review checks, no model needed, fast and testable."""

from __future__ import annotations

import re
from dataclasses import dataclass

# well-known secret shapes, keep the list short and precise to dodge noise
_SECRET_PATTERNS = [
    (r"AKIA[0-9A-Z]{16}", "possible aws access key"),
    (r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", "private key material"),
    (r"(?i)api[_-]?key\s*[:=]\s*['\"][^'\"]{8,}['\"]", "hardcoded api key"),
    (r"xox[bap]- [A-Za-z0-9-]+", "slack token"),
    (r"ghp_[A-Za-z0-9]{30,}", "github token"),
]

_COMPILED = [(re.compile(pattern), label) for pattern, label in _SECRET_PATTERNS]


@dataclass
class SecretHit:
    # file plus line number so the author can jump straight to it
    file: str
    line_no: int
    label: str


def scan_secrets(diff_text: str, file_hint: str = "diff") -> list[SecretHit]:
    # scan added lines only, deletions cannot leak anything new
    hits: list[SecretHit] = []
    for line_no, line in enumerate(diff_text.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        body = line[1:]
        for pattern, label in _COMPILED:
            if pattern.search(body):
                hits.append(SecretHit(file=file_hint, line_no=line_no, label=label))
                break
    return hits


def check_size(files: list[str], diff_stat: str, max_files: int = 50) -> str | None:
    # huge prs need splitting, one complaint string or none
    if len(files) > max_files:
        return f"too many files ({len(files)} > {max_files}), split the task"
    return None
