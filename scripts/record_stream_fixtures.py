"""Record real `harness stream --json` output into ui/src/mocks for the browser replay mode.

    python scripts/record_stream_fixtures.py

stream-offline.ndjson : `harness worker run --offline` followed by `harness review run --offline`
stream-model.ndjson   : recorded by hand from a real model run (deepseek-v4.1-flash via an OpenAI-compatible proxy), not regenerated here
stream-recovery.ndjson: scripted model that breaks the format once, fails a test once, then succeeds
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from harness.cli import main  # noqa: E402
from harness.clarifier.types import TaskNode  # noqa: E402
from harness.gitbus.manager import GitBus  # noqa: E402
from harness.providers.base import ChatResponse  # noqa: E402
from harness.sandbox.runner import LocalSandbox  # noqa: E402
from harness.sandbox.worker import WorkerLoop  # noqa: E402
from harness import stream  # noqa: E402

OUT = ROOT / "ui" / "src" / "mocks"


def git(path: Path, *argv: str) -> None:
    subprocess.run(["git", *argv], cwd=path, check=True, capture_output=True)


def make_repo(path: Path) -> None:
    path.mkdir()
    git(path, "init", "-b", "main")
    git(path, "config", "user.email", "demo@example.com")
    git(path, "config", "user.name", "demo")
    (path / "README.md").write_text("# demo\n", encoding="utf-8")
    git(path, "add", "-A")
    git(path, "commit", "-m", "init")


def cli(*argv: str) -> str:
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
        code = main(list(argv))
    if code != 0:
        raise SystemExit(f"harness {' '.join(argv)} exited {code}: {buffer.getvalue()}")
    return buffer.getvalue()


def write(name: str, events: list[dict], tmp: Path) -> None:
    # fixtures are committed, so the machine's temp path must not leak into them
    text = "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events)
    for prefix in sorted({str(tmp), str(tmp.resolve())}, key=len, reverse=True):
        text = text.replace(prefix, "/work")
    (OUT / name).write_text(text, encoding="utf-8")
    print(f"{name}: {len(events)} events")


def offline(tmp: Path) -> None:
    repo = tmp / "offline"
    make_repo(repo)
    cli("init", "--root", str(repo))
    clarified = json.loads(cli("clarify", "--root", str(repo), "--title", "Refresh токена", "--offline", "--answers", "a;b", "--json"))
    task = clarified["task_id"]
    tree = Path(json.loads(cli("gitbus", "checkout", "--root", str(repo), "--task", task, "--json"))["worktree"])
    git(tree, "config", "user.email", "demo@example.com")
    git(tree, "config", "user.name", "demo")
    cli("worker", "run", "--root", str(repo), "--task", task, "--offline", "--backend", "local", "--json")
    cli("review", "run", "--root", str(repo), "--task", task, "--offline", "--json")
    lines = cli("stream", "--root", str(repo), "--task", task, "--json").splitlines()
    write("stream-offline.ndjson", [json.loads(line) for line in lines], tmp)


class ScriptedGateway:
    def __init__(self, replies: list[str]):
        self.replies = list(replies)

    def chat(self, provider, request):
        return ChatResponse(text=self.replies.pop(0), model="scripted", prompt_tokens=1800, completion_tokens=240)


def recovery(tmp: Path) -> None:
    repo = tmp / "recovery"
    make_repo(repo)
    cli("init", "--root", str(repo))
    clarified = json.loads(cli("clarify", "--root", str(repo), "--title", "Refresh токена", "--offline", "--answers", "a", "--json"))
    task = clarified["task_id"]
    # worktree outside .harness: the worker's snapshot helpers skip any path containing that segment
    from harness.db import init_db
    from harness.gitbus.store import fetch_task, mark_in_sandbox

    db = repo / ".harness" / "harness.db"
    init_db(db)
    bus = GitBus(repo)
    branch = str(fetch_task(db, task)["branch_name"])
    bus.create_branch(branch, "main")
    tree = bus.worktree_add(tmp / "recovery-tree", branch)
    mark_in_sandbox(db, task, str(tree))
    git(tree, "config", "user.email", "demo@example.com")
    git(tree, "config", "user.name", "demo")
    # a failed attempt leaves its file behind, so the fixing plan declares it as read and rewrites it
    plan = lambda cmd, reads=(): json.dumps(
        {"read_files": list(reads), "files": [{"path": "auth.py", "content": "def refresh():\n    return True\n"}],
         "commands": [cmd], "commit_subject": "feat: refresh"}
    )
    gateway = ScriptedGateway(["{'files': oops", plan("false"), plan("test -f auth.py", ["auth.py"])])
    loop = WorkerLoop(sandbox=LocalSandbox(tree), gitbus=GitBus(repo), worktree=tree, gateway=gateway, provider_name="p", model="scripted")
    loop.run_all([TaskNode(id="t1", title="Атомарный refresh токена")], task, "spec", db)
    write("stream-recovery.ndjson", stream.snapshot(db, task), tmp)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as raw:
        offline(Path(raw))
        recovery(Path(raw))
