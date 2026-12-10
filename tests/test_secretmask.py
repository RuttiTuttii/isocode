"""values of .env and secrets.env never reach the model through a shell command."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from harness.tools.secretmask import mask_values, secret_values


def test_values_of_secret_files_are_masked_and_plain_settings_stay(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("API_KEY=SECRET_QA_123\nMODE=development\nSHORT=abc\n# C=Commented99\n")
    (tmp_path / ".harness").mkdir()
    (tmp_path / ".harness" / "secrets.env").write_text('P_API_KEY="sk-live-0000xxxx"\n')
    values = secret_values(tmp_path)
    assert set(values) == {"SECRET_QA_123", "sk-live-0000xxxx"}
    out = mask_values("API_KEY=SECRET_QA_123 mode development key sk-live-0000xxxx", values)
    assert "SECRET_QA_123" not in out and "sk-live-0000xxxx" not in out
    assert "[secret from .env]" in out and "[secret from secrets.env]" in out and "development" in out


def test_a_shell_command_cannot_show_the_env_file_to_the_model(tmp_path: Path) -> None:
    from harness.providers.base import ChatResponse
    from harness.sandbox.runner import LocalSandbox
    from harness.tools.loop import ChatLoop
    from harness.tools.registry import Registry, ToolContext
    from harness.tools.shell import register_shell
    from harness.tools.store import OutputStore

    (tmp_path / ".env").write_text("TOKEN=SECRET_QA_123\n")
    # the value alone, without its name: what echo $TOKEN or a crash dump would print; python works on every runner
    printer = f'"{sys.executable}" -c "print(open(\'.env\').read().split(\'=\')[1])"'

    class Script:
        def __init__(self):
            self.requests = []
            self.turns = [ChatResponse(text='```tool\n' + json.dumps({"tool": "run", "args": {"cmd": printer}}) + '\n```', model="m"),
                          ChatResponse(text='```tool\n{"tool": "read_output", "args": {"ref": "out#1"}}\n```', model="m"),
                          ChatResponse(text="done", model="m")]

        def chat(self, provider, request, timeout_s=60.0):
            self.requests.append(request)
            return self.turns.pop(0)

    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(tmp_path / ".harness" / "o"), runner=LocalSandbox(tmp_path)))
    register_shell(reg)
    gw = Script()
    loop = ChatLoop(gateway=gw, provider="p", model="m", registry=reg)
    assert loop.send("show env") == "done"
    sent = " ".join(str(m.content) for m in gw.requests[-1].messages)
    assert "SECRET_QA_123" not in sent and "[secret from .env]" in sent
