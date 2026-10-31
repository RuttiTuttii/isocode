"""harness chat command tests, scripted gateway behind the real cli parser."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness import cli
from harness.cli import main
from harness.providers.base import ChatRequest, ChatResponse
from harness.tools import cli as chat_cli


class _Script:
    def __init__(self, *answers: str):
        self.answers = list(answers)

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        return ChatResponse(text=self.answers.pop(0), model="m", prompt_tokens=7, completion_tokens=3)


def _project(tmp_path: Path) -> Path:
    # a config with one active provider, the gateway itself is replaced by the script
    (tmp_path / "config.yaml").write_text(
        "providers:\n  - name: fake\n    protocol_type: openai\n    base_url: http://127.0.0.1:1\n"
        "    api_key: x\n    is_active: true\n"
    )
    return tmp_path


def _tool(name: str, **args) -> str:
    return f"```tool\n{json.dumps({'tool': name, 'args': args})}\n```"


def test_chat_one_shot_json_reads_a_file_and_reports_tokens(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    (root / "notes.txt").write_text("alpha\n")
    script = _Script(_tool("read_file", path="notes.txt"), "it says alpha")
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: script)
    code = main(["chat", "what is in notes.txt", "--root", str(root), "--mode", "direct", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True
    assert out["replies"] == ["it says alpha"]
    assert (out["prompt_tokens"], out["completion_tokens"]) == (14, 6)


def test_chat_repl_reads_stdin_until_exit(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Script("one", "two"))
    lines = iter(["hi", "", "again", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))
    assert main(["chat", "--root", str(root), "--mode", "direct"]) == 0
    printed = capsys.readouterr().out
    assert "one" in printed and "two" in printed


def test_chat_without_config_or_providers_fails_with_a_hint(tmp_path: Path, capsys) -> None:
    assert main(["chat", "hi", "--root", str(tmp_path), "--mode", "direct"]) == 2
    assert "harness init" in capsys.readouterr().out
    (tmp_path / "config.yaml").write_text("providers: []\n")
    assert main(["chat", "hi", "--root", str(tmp_path), "--mode", "direct"]) == 1


def test_strict_mode_without_isolation_suggests_direct(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)

    def no_isolation(backend: str) -> str:
        raise RuntimeError("no isolation available")

    monkeypatch.setattr(chat_cli, "resolve_backend", no_isolation)
    assert main(["chat", "hi", "--root", str(root)]) == 2
    assert "--mode direct" in capsys.readouterr().out


def test_loop_failure_becomes_a_clean_exit_code(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Script(*[_tool("list_dir")] * 5))
    assert main(["chat", "go", "--root", str(root), "--mode", "direct", "--max-steps", "2"]) == 1
    assert "step limit" in capsys.readouterr().out


def test_chat_is_registered_in_the_main_parser() -> None:
    assert cli.build_parser().parse_args(["chat", "--mode", "direct"]).func is chat_cli.cmd_chat
