"""atomic commit messages, machine-readable trailers for audit."""

from __future__ import annotations


def build_commit_message(
    subject: str,
    agent: str = "worker",
    task_id: str = "",
    extra: dict[str, str] | None = None,
) -> str:
    # subject first line, trailers below, git log --format=%B stays parseable
    lines = [subject.strip() or "chore: empty step"]
    lines.append("")
    if task_id:
        lines.append(f"Harness-Task: {task_id}")
    lines.append(f"Harness-Agent: {agent}")
    for key, value in (extra or {}).items():
        # skip empties so the trailer block stays clean
        if value != "":
            lines.append(f"{key}: {value}")
    return "\n".join(lines) + "\n"


def parse_trailers(message: str) -> dict[str, str]:
    # read back the trailer block, last wins on duplicates
    trailers: dict[str, str] = {}
    for line in message.splitlines():
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        # only harness and common ci keys, ignore free prose with colons
        if key.startswith("Harness-") or key in ("Tests-Passed", "Confidence", "Context-Tokens"):
            trailers[key] = value.strip()
    return trailers
