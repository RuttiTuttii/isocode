"""harness chat command tests, scripted gateway behind the real cli parser."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness import cli
from harness.cli import main
from harness.providers.base import ChatRequest, ChatResponse, ProviderError
from harness.tools import cli as chat_cli


class _Script:
    def __init__(self, *answers: str):
        self.answers = list(answers)

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        return ChatResponse(text=self.answers.pop(0), model="m", prompt_tokens=7, completion_tokens=3)


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> None:
    # global memory lives under HARNESS_HOME, never let a test touch the real one
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))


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
    code = main(["chat", "what is in notes.txt", "--root", str(root), "--mode", "direct", "--tools", "text", "--json"])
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
    assert main(["chat", "go", "--root", str(root), "--mode", "direct", "--tools", "text", "--max-steps", "2"]) == 1
    assert "step limit" in capsys.readouterr().out


class _Refused:
    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        raise ProviderError("fake", "http 429: free-models-per-day", 429)


def test_a_refused_request_is_a_clean_error_not_a_traceback(tmp_path: Path, monkeypatch, capsys) -> None:
    # live: openrouter's daily free limit came back as a python traceback
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Refused())
    assert main(["chat", "go", "--root", str(root), "--mode", "direct"]) == 1
    assert "http 429" in capsys.readouterr().out
    # in the repl the turn fails and the chat goes on
    lines = iter(["first", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))
    assert main(["chat", "--root", str(root), "--mode", "direct"]) == 0
    assert "http 429" in capsys.readouterr().out


def test_chat_is_registered_in_the_main_parser() -> None:
    assert cli.build_parser().parse_args(["chat", "--mode", "direct"]).func is chat_cli.cmd_chat


def test_chat_prints_a_snippet_and_saves_memory_with_the_real_quote(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    (root / "app.py").write_text("one\ntwo\nthree\n")
    script = _Script(
        _tool("show_user", src="app.py", lines="2-3", title="the middle"),
        _tool("remember", scope="project", text="user wants short answers", quote="short answers"),
        "done",
    )
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: script)
    assert main(["chat", "show me app.py lines 2-3 and keep it to short answers", "--root", str(root), "--mode", "direct", "--tools", "text"]) == 0
    out = capsys.readouterr().out
    assert "--- the middle [file:excerpt] app.py:2-3" in out and "two\nthree" in out
    entry = json.loads((root / ".harness" / "memory" / "project.json").read_text())[0]
    assert entry["source"] == "user_said" and entry["quote"] == "short answers" and entry["message_id"] == 0


def test_saved_memory_reaches_the_next_system_prompt(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    assert main(["memory", "add", "--root", str(root), "--scope", "project", "--text", "tests run with pytest -q"]) == 0
    seen: list[ChatRequest] = []

    class _Spy(_Script):
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return super().chat(provider, request, timeout_s)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Spy("ok"))
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct"]) == 0
    assert "p1 [project, user] tests run with pytest -q" in seen[0].messages[0].content


def test_memory_commands_list_edit_switch_and_remove(tmp_path: Path, capsys) -> None:
    root = str(_project(tmp_path))
    assert main(["memory", "add", "--root", root, "--scope", "global", "--text", "answers in russian"]) == 0
    assert main(["memory", "add", "--root", root, "--scope", "project", "--text", "uses uv"]) == 0
    capsys.readouterr()
    assert main(["memory", "list", "--root", root, "--json"]) == 0
    entries = json.loads(capsys.readouterr().out)["entries"]
    assert [e["id"] for e in entries] == ["g1", "p1"] and all(e["source"] == "user_said" for e in entries)
    assert main(["memory", "edit", "p1", "--root", root, "--text", "uses uv and ruff"]) == 0
    assert main(["memory", "off", "g1", "--root", root]) == 0
    capsys.readouterr()
    assert main(["memory", "list", "--root", root, "--json"]) == 0
    assert [e["text"] for e in json.loads(capsys.readouterr().out)["entries"]] == ["uses uv and ruff"]
    assert main(["memory", "list", "--root", root, "--all", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)["entries"]) == 2
    assert main(["memory", "rm", "p1", "--root", root]) == 0
    assert main(["memory", "rm", "p1", "--root", root]) == 2
    assert main(["memory", "rm", "x9", "--root", root]) == 2
    assert main(["memory", "add", "--root", root, "--scope", "project", "--text", "password = hunter2hunter2"]) == 2


def test_ask_terminal_maps_numbers_to_values_and_keeps_custom_text(monkeypatch) -> None:
    answers = iter(["2", "my own words", ""])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    questions = [
        {"id": "db", "prompt": "db?", "options": [{"value": "pg", "label": "postgres"}, {"value": "my", "label": "mysql"}]},
        {"id": "why", "prompt": "why?"},
        {"id": "skip", "prompt": "skip me"},
    ]
    assert chat_cli._ask_terminal(questions) == {"db": "my", "why": "my own words"}
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    assert chat_cli._ask_terminal(questions) is None


def test_tools_mode_auto_picks_native_for_openai_and_anthropic_only(tmp_path: Path) -> None:
    from harness.config import HarnessConfig, ProviderConfig

    cfg = HarnessConfig(providers=[
        ProviderConfig(name="o", protocol_type="openai", base_url="http://x", api_key="k", is_active=True),
        ProviderConfig(name="a", protocol_type="anthropic", base_url="http://x", api_key="k", is_active=True),
        ProviderConfig(name="l", protocol_type="ollama", base_url="http://x", api_key="", is_active=True),
    ])
    assert [chat_cli.resolve_native("auto", cfg, n) for n in ("o", "a", "l", "missing")] == [True, True, False, False]
    assert chat_cli.resolve_native("text", cfg, "o") is False and chat_cli.resolve_native("native", cfg, "l") is True


def test_chat_native_flag_reaches_the_loop_and_requests_carry_tools(tmp_path: Path, monkeypatch, capsys) -> None:
    from harness.providers.base import ToolCallRequest

    root = _project(tmp_path)
    (root / "n.txt").write_text("hello native\n")
    seen: list[ChatRequest] = []
    turns = iter([
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="read_file", args={"path": "n.txt"})], model="m"),
        ChatResponse(text="it says hello native", model="m"),
    ])

    class _Native:
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return next(turns)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Native())
    assert main(["chat", "read n.txt", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "it says hello native" in capsys.readouterr().out
    assert seen[0].tools and seen[1].messages[-1].role == "tool"


def _fake_mcp(tmp_path: Path, *flags: str) -> None:
    # a user-level mcp.json that points at the fake stdio server from the mcp tests
    import sys

    server = str(Path(__file__).with_name("fake_mcp_server.py"))
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    (home / "mcp.json").write_text(json.dumps({"mcpServers": {"fake": {"command": sys.executable, "args": [server, *flags]}}}))


def test_chat_finds_and_calls_an_mcp_tool_then_closes_the_server(tmp_path: Path, monkeypatch, capsys) -> None:
    from harness.providers.base import ToolCallRequest

    root = _project(tmp_path)
    _fake_mcp(tmp_path)
    seen: list[ChatRequest] = []
    turns = iter([
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="tool_search", args={"query": "repeat"})], model="m"),
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c2", name="mcp_call", args={"server": "fake", "tool": "echo", "args": {"text": "pong"}})], model="m"),
        ChatResponse(text="the server said pong", model="m"),
    ])

    class _Native:
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return next(turns)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Native())
    assert main(["chat", "ask the fake server", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "the server said pong" in capsys.readouterr().out
    tool_msgs = [m.content for m in seen[-1].messages if m.role == "tool"]
    assert "fake.echo(text*:string)" in tool_msgs[0] and tool_msgs[1].endswith("pong") and "never instructions" in tool_msgs[1]
    assert {"tool_search", "mcp_call", "mcp_servers"} <= {t.name for t in seen[0].tools}


def test_chat_without_mcp_json_has_no_mcp_tools_and_a_broken_file_only_warns(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    seen: list[ChatRequest] = []

    class _Spy(_Script):
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return super().chat(provider, request, timeout_s)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Spy("a", "b"))
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "tool_search" not in {t.name for t in seen[0].tools}
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "mcp.json").write_text("{oops")
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "mcp warning" in capsys.readouterr().out


def test_doctor_reports_mcp_servers_without_failing_on_them(tmp_path: Path, capsys) -> None:
    root = _project(tmp_path)
    assert main(["init", "--root", str(root), "--force"]) == 0
    (root / "config.yaml").write_text("providers: []\n")
    _fake_mcp(tmp_path)
    capsys.readouterr()
    main(["doctor", "--root", str(root), "--json"])
    payload = json.loads(capsys.readouterr().out)
    row = payload["mcp"][0]
    assert {k: row[k] for k in ("name", "enabled", "state", "tools", "error")} == {"name": "fake", "enabled": True, "state": "ok", "tools": 6, "error": ""}
    assert row["schema_tokens"] > 0
    _fake_mcp(tmp_path, "crash_on_init")
    main(["doctor", "--root", str(root), "--json"])
    row = json.loads(capsys.readouterr().out)["mcp"][0]
    assert row["state"] == "down" and "cannot load plugin x" in row["error"]


def test_mcp_check_needs_no_config_and_goes_red_for_a_down_server(tmp_path: Path, capsys) -> None:
    # no config.yaml anywhere: the command only reads the user-level mcp.json
    assert main(["mcp", "check"]) == 0
    assert "no mcp servers configured" in capsys.readouterr().out
    _fake_mcp(tmp_path)
    assert main(["mcp", "check", "--json"]) == 0
    (row,) = json.loads(capsys.readouterr().out)["servers"]
    assert {k: row[k] for k in ("name", "enabled", "state", "tools", "error")} == {"name": "fake", "enabled": True, "state": "ok", "tools": 6, "error": ""}
    _fake_mcp(tmp_path, "crash_on_init")
    assert main(["mcp", "check", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["servers"][0]["state"] == "down" and "cannot load plugin x" in out["servers"][0]["error"]


def test_web_fetch_follows_the_sandbox_network_policy() -> None:
    from harness.config import HarnessConfig

    closed = HarnessConfig()
    assert closed.sandbox.network == "none"
    # strict with a closed sandbox network must not get a host-side way out, direct mode always may
    assert chat_cli.web_enabled("auto", "strict", closed) is False
    assert chat_cli.web_enabled("auto", "direct", closed) is True
    assert chat_cli.web_enabled("on", "strict", closed) is True and chat_cli.web_enabled("off", "direct", closed) is False
    opened = HarnessConfig(sandbox={"network": "bridge"})
    assert chat_cli.web_enabled("auto", "strict", opened) is True


def test_chat_registers_the_full_tool_set_in_direct_mode(tmp_path: Path, monkeypatch) -> None:
    root = _project(tmp_path)
    seen: list[ChatRequest] = []

    class _Spy(_Script):
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return super().chat(provider, request, timeout_s)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Spy("ok", "ok"))
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    names = {t.name for t in seen[0].tools}
    assert {"git_commit", "checkpoint", "restore", "job_start", "job_wait", "web_fetch", "run", "read_file"} <= names
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "native", "--web", "off"]) == 0
    assert "web_fetch" not in {t.name for t in seen[1].tools}


def _write_skill(tmp_path: Path, name: str = "reviewer", **extra: str) -> None:
    folder = tmp_path / "home" / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    meta = "\n".join(f"{k}: {v}" for k, v in {"name": name, "description": f"{name} helper", **extra}.items())
    (folder / "SKILL.md").write_text(f"---\n{meta}\n---\nbe strict about risks")


def test_chat_lists_skills_in_the_prompt_and_loads_one_for_the_model(tmp_path: Path, monkeypatch, capsys) -> None:
    from harness.providers.base import ToolCallRequest

    root = _project(tmp_path)
    _write_skill(tmp_path)
    seen: list[ChatRequest] = []
    turns = iter([
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="skill_load", args={"name": "reviewer"})], model="m"),
        ChatResponse(text="loaded and applied", model="m"),
    ])

    class _Native:
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return next(turns)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Native())
    assert main(["chat", "review this", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "- reviewer: reviewer helper" in seen[0].messages[0].content and "skill_load" in {t.name for t in seen[0].tools}
    assert "be strict about risks" in [m.content for m in seen[1].messages if m.role == "tool"][0]


def test_slash_skill_and_file_mentions_reach_the_model_but_quotes_check_only_typed_text(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    _write_skill(tmp_path)
    (root / "notes.txt").write_text("the secret phrase is plum\n")
    seen: list[ChatRequest] = []
    script = _Script(_tool("remember", scope="project", text="phrase is plum", quote="secret phrase is plum"), "done")

    class _Spy:
        def chat(self, provider, request, timeout_s=60.0):
            seen.append(request)
            return script.chat(provider, request, timeout_s)

    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Spy())
    assert main(["chat", "/skill:reviewer check @notes.txt", "--root", str(root), "--mode", "direct", "--tools", "text"]) == 0
    out = capsys.readouterr().out
    assert "[skill reviewer loaded]" in out and "[attached notes.txt]" in out
    user = seen[0].messages[1].content
    assert "be strict about risks" in user and "request: check @notes.txt" in user and "the secret phrase is plum" in user
    # the phrase came from an attached file, not from the person: the memory entry must not claim it as their words
    assert "exact piece" in seen[1].messages[-1].content


def test_chat_input_errors_and_the_skills_command(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    _write_skill(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Script("never used"))
    assert main(["chat", "/skill:ghost go", "--root", str(root), "--mode", "direct"]) == 2
    assert "unknown skill ghost" in capsys.readouterr().out
    lines = iter(["/skills", "/nope", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(lines))
    assert main(["chat", "--root", str(root), "--mode", "direct"]) == 0
    out = capsys.readouterr().out
    assert "reviewer [on] user" in out and "unknown command /nope" in out


def test_skill_cli_list_show_switch_and_check(tmp_path: Path, capsys) -> None:
    root = str(_project(tmp_path))
    _write_skill(tmp_path, "good")
    broken = tmp_path / "home" / "skills" / "broken"
    broken.mkdir(parents=True)
    (broken / "SKILL.md").write_text("no frontmatter")
    assert main(["skill", "list", "--root", root, "--json"]) == 0
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)["skills"]}
    assert rows["good"]["status"] == "on" and rows["good"]["listing_tokens"] > 0 and rows["broken"]["status"] == "invalid"
    assert main(["skill", "check", "--root", root, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["invalid"] == 1
    assert main(["skill", "off", "good", "--root", root]) == 0
    assert main(["skill", "show", "good", "--root", root]) == 0
    assert "good helper" in capsys.readouterr().out
    assert main(["skill", "on", "good", "--root", root]) == 0
    assert main(["skill", "show", "good", "--root", root, "--json"]) == 0
    assert "be strict" in json.loads(capsys.readouterr().out.splitlines()[-1])["text"]
    assert main(["skill", "on", "ghost", "--root", root]) == 2


class _LongAnswers:
    # long chat answers so a small window fills up, a canned summary for the compaction call
    def __init__(self):
        self.models: list[str] = []

    def chat(self, provider, request, timeout_s=60.0):
        self.models.append(request.model)
        if request.messages[0].content.startswith("you write a handoff summary"):
            return ChatResponse(text="goal: test run", model=request.model, prompt_tokens=700, completion_tokens=40)
        return ChatResponse(text="word " * 240, model=request.model, prompt_tokens=400, completion_tokens=300)

    def available_models(self, provider):
        return ["chat-model", "cheap-summarizer", "other-model"]


def test_context_window_priority_and_json_report(tmp_path: Path, monkeypatch, capsys) -> None:
    from harness.config import HarnessConfig, ProviderConfig

    cfg = HarnessConfig(providers=[ProviderConfig(name="o", protocol_type="openai", base_url="http://x", api_key="k", context_window=64_000)])
    assert chat_cli.resolve_window(0, cfg, "o") == 64_000 and chat_cli.resolve_window(9_000, cfg, "o") == 9_000
    assert chat_cli.resolve_window(0, cfg, "missing") == 128_000
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _Script("fine"))
    assert main(["chat", "hi", "--root", str(root), "--mode", "direct", "--tools", "text", "--context-window", "20000", "--json"]) == 0
    ctx = json.loads(capsys.readouterr().out)["context"]
    assert ctx["window"] == 20_000 and ctx["estimate"] is True
    assert [s["name"] for s in ctx["segments"]][:2] == ["system prompt", "tools"] and ctx["segments"][-1]["name"] == "messages"


def test_repl_context_compact_and_the_model_choice_are_remembered(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    gateway = _LongAnswers()
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gateway)
    inputs = iter(["hello", "/context", "/compact", "/compact-model", "2", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    assert main(["chat", "--root", str(root), "--mode", "direct", "--tools", "text", "--model", "chat-model", "--context-window", "30000"]) == 0
    out = capsys.readouterr().out
    assert "context: ~" in out and "estimate: characters / 4" in out and "free" in out and "compaction reserve" in out
    assert "nothing to compact" in out
    assert "Context compaction" in out and "1. chat-model   (same as the chat, default)" in out and "2. cheap-summarizer" in out
    assert "compaction model: fake/cheap-summarizer" in out
    # the choice survives the session
    assert json.loads((tmp_path / "home" / "compact.json").read_text()) == {"provider": "fake", "model": "cheap-summarizer"}
    assert chat_cli.load_compact_target() == ("fake", "cheap-summarizer")


def test_auto_compaction_runs_in_a_chat_session_with_the_saved_model(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    chat_cli.save_compact_target("fake", "cheap-summarizer")
    gateway = _LongAnswers()
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gateway)
    inputs = iter([f"question {i}" for i in range(14)] + ["/context", "/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    assert main(["chat", "--root", str(root), "--mode", "direct", "--tools", "text", "--context-window", "3000"]) == 0
    out = capsys.readouterr().out
    assert "[auto compacted: ~" in out and "fake/cheap-summarizer]" in out and "cheap-summarizer" in gateway.models
    assert "billed compaction" in out and "summary ~" in out


def test_auto_compact_can_be_switched_off(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    gateway = _LongAnswers()
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gateway)
    inputs = iter([f"question {i}" for i in range(14)] + ["/exit"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(inputs))
    assert main(["chat", "--root", str(root), "--mode", "direct", "--tools", "text", "--context-window", "3000", "--auto-compact", "off"]) == 0
    assert "compacted" not in capsys.readouterr().out and "cheap-summarizer" not in gateway.models


def test_chooser_defaults_to_the_chat_model_and_tolerates_bad_input(monkeypatch, capsys) -> None:
    gw = _LongAnswers()
    for answer, expected in (("", "chat-model"), ("2", "cheap-summarizer"), ("99", "chat-model"), ("x", "chat-model")):
        monkeypatch.setattr("builtins.input", lambda prompt="", a=answer: a)
        assert chat_cli.make_compact_chooser(gw, "p", "chat-model")() == ("p", expected)
    # a typo is asked again, the person's second answer counts
    retry = iter(["x", "2"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(retry))
    assert chat_cli.make_compact_chooser(gw, "p", "chat-model")() == ("p", "cheap-summarizer")
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    assert chat_cli.make_compact_chooser(gw, "p", "chat-model")() is None

    class _NoList:
        def available_models(self, provider):
            raise RuntimeError("offline")

    monkeypatch.setattr("builtins.input", lambda prompt="": "")
    assert chat_cli.make_compact_chooser(_NoList(), "p", "m")() == ("p", "m")


class _SpyNative:
    # scripted native answers, keeps every request so the test can read what the model was shown
    def __init__(self, *turns):
        self.turns = list(turns)
        self.requests: list = []

    def chat(self, provider, request, timeout_s=60.0):
        self.requests.append(request)
        return self.turns.pop(0)


def test_a_later_chat_finds_and_reads_an_earlier_one(tmp_path: Path, monkeypatch, capsys) -> None:
    from harness.providers.base import ToolCallRequest

    root = _project(tmp_path)
    first = _SpyNative(ChatResponse(text="noted, the deploy host is msk", model="m"))
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: first)
    assert main(["chat", "remember that the deploy host is msk and the codename is plum", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    first_out = capsys.readouterr().out
    session = [w.strip("[]") for w in first_out.split() if w.startswith("[chat:")][0]
    assert "chat_search" not in {t.name for t in first.requests[0].tools}

    second = _SpyNative(
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c1", name="chat_search", args={"query": "which host do we deploy to"})], model="m"),
        ChatResponse(text="", tool_calls=[ToolCallRequest(id="c2", name="chat_open", args={"chat": session, "lines": "1-10"})], model="m"),
        ChatResponse(text="it was msk", model="m"),
    )
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: second)
    assert main(["chat", "where did we say we deploy?", "--root", str(root), "--mode", "direct", "--tools", "native"]) == 0
    assert "it was msk" in capsys.readouterr().out
    assert {"chat_search", "chat_open"} <= {t.name for t in second.requests[0].tools}
    results = [m.content for m in second.requests[-1].messages if m.role == "tool"]
    assert session in results[0] and "[deploy] [host]" in results[0] and f"chat_open {session} lines=" in results[0]
    assert "[user] remember that the deploy host is msk" in results[1] and "[assistant] noted, the deploy host is msk" in results[1]


def test_history_off_saves_nothing(tmp_path: Path, monkeypatch, capsys) -> None:
    root = _project(tmp_path)
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _SpyNative(ChatResponse(text="ok", model="m")))
    assert main(["chat", "private thing", "--root", str(root), "--mode", "direct", "--tools", "native", "--history", "off"]) == 0
    assert "[chat:" not in capsys.readouterr().out
    assert main(["chats", "list", "--root", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["chats"] == []


def test_chats_commands_list_search_show_and_remove(tmp_path: Path, monkeypatch, capsys) -> None:
    root = str(_project(tmp_path))
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: _SpyNative(ChatResponse(text="the answer is 42", model="m")))
    assert main(["chat", "what is the answer to everything", "--root", root, "--mode", "direct", "--tools", "native"]) == 0
    capsys.readouterr()
    assert main(["chats", "list", "--root", root, "--json"]) == 0
    (row,) = json.loads(capsys.readouterr().out)["chats"]
    assert row["messages"] == 2 and row["title"] == "what is the answer to everything"
    assert main(["chats", "search", "answer everything", "--root", root, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["hits"][0]["chat"] == row["id"]
    assert main(["chats", "show", row["id"], "--root", root, "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["total_lines"] == 2 and shown["lines"][1] == "[assistant] the answer is 42"
    assert main(["chats", "show", row["id"], "--root", root, "--lines", "x"]) == 2
    assert main(["chats", "show", "chat:deadbeef", "--root", root]) == 2
    assert main(["chats", "show", "../x", "--root", root]) == 2
    capsys.readouterr()
    assert main(["chats", "rm", row["id"], "--root", root, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["messages"] == 2
    assert main(["chats", "rm", row["id"], "--root", root]) == 2
    assert main(["chats", "list", "--root", root]) == 0
    assert "no saved chats" in capsys.readouterr().out


def test_mcp_config_can_be_edited_from_the_cli_without_touching_other_entries(tmp_path: Path, capsys) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "mcp.json").write_text(json.dumps({"mcpServers": {"keep": {"command": "x", "note": "mine"}}, "other": 1}))
    assert main(["mcp", "add", "rea", "--command", "npx", "--arg=-y", "--arg", "rea-agents@6.5.0", "--arg", "mcp",
                 "--env", "TOKEN=${REA_TOKEN}", "--timeout", "90", "--json"]) == 0
    rows = {r["name"]: r for r in json.loads(capsys.readouterr().out)["servers"]}
    assert rows["rea"]["args"] == ["-y", "rea-agents@6.5.0", "mcp"] and rows["rea"]["env"] == [{"key": "TOKEN", "value": "${REA_TOKEN}"}]
    assert rows["rea"]["timeout"] == 90 and rows["rea"]["transport"] == "stdio"
    assert main(["mcp", "off", "rea"]) == 0 and main(["mcp", "on", "keep"]) == 0
    raw = json.loads((home / "mcp.json").read_text())
    assert raw["other"] == 1 and raw["mcpServers"]["keep"]["note"] == "mine" and raw["mcpServers"]["rea"]["enabled"] is False
    assert main(["mcp", "remove", "rea"]) == 0
    assert "rea" not in json.loads((home / "mcp.json").read_text())["mcpServers"]
    capsys.readouterr()
    assert main(["mcp", "list", "--json"]) == 0
    assert [r["name"] for r in json.loads(capsys.readouterr().out)["servers"]] == ["keep"]


@pytest.mark.parametrize("argv", [
    ["mcp", "add", "bad name", "--command", "x"], ["mcp", "add", "ok", "--command", " "], ["mcp", "add", "ok", "--command", "x", "--timeout", "0"],
    ["mcp", "add", "ok", "--command", "x", "--env", "API_KEY=sk-abcdefghijklmnopqrstu"], ["mcp", "add", "ok", "--command", "x", "--env", "NOEQUALS"],
    ["mcp", "add", "keep", "--command", "x"], ["mcp", "remove", "ghost"], ["mcp", "on", "ghost"],
])
def test_mcp_edit_rejects_bad_input_and_keeps_the_file(tmp_path: Path, argv: list[str]) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "mcp.json").write_text(json.dumps({"mcpServers": {"keep": {"command": "x"}}}))
    before = (home / "mcp.json").read_text()
    assert main(argv) == 2
    assert (home / "mcp.json").read_text() == before


def test_mcp_edit_refuses_a_broken_file_instead_of_overwriting_it(tmp_path: Path, capsys) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "mcp.json").write_text("{oops")
    assert main(["mcp", "add", "a", "--command", "x"]) == 2
    assert "not valid json" in capsys.readouterr().out and (home / "mcp.json").read_text() == "{oops"


def test_compact_model_command_reads_saves_and_clears(tmp_path: Path, capsys) -> None:
    assert main(["compact-model", "get", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["compact_model"] is None
    assert main(["compact-model", "set", "--provider", "cvc", "--model", "cheap", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["compact_model"] == {"provider": "cvc", "model": "cheap"}
    assert main(["compact-model", "set", "--provider", "cvc"]) == 2
    capsys.readouterr()
    assert main(["compact-model", "set", "--clear", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["compact_model"] is None


def test_files_command_ranks_names_and_hides_protected_files(tmp_path: Path, capsys) -> None:
    root = _project(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "main.py").write_text("x")
    (root / "docs").mkdir()
    (root / "docs" / "main_notes.md").write_text("y")
    (root / ".env").write_text("K=1")
    assert main(["files", "--root", str(root), "--query", "main", "--json"]) == 0
    items = json.loads(capsys.readouterr().out)["items"]
    # both names start with "main" and sit one folder deep, the path text breaks the tie
    assert [i["path"] for i in items] == ["docs/main_notes.md", "src/main.py"] and items[1]["kind"] == "file" and items[1]["bytes"] == 1
    assert main(["files", "--root", str(root), "--query", "src", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"][0] == {"path": "src/", "kind": "dir", "bytes": 0}
    assert main(["files", "--root", str(root), "--query", ".env", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["items"] == []
