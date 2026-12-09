"""web_search, diagnostics, todo_read, pictures from read_file in the chat loop and the explore tool set."""

from __future__ import annotations

import socket
from pathlib import Path
from urllib.parse import quote

import httpx
import pytest

from harness.providers.base import ChatRequest, ChatResponse, ProviderError, ToolCallRequest
from harness.sandbox.types import ExecResult
from harness.tools import web
from harness.tools.agents import EXPLORE_TOOLS, register_agents
from harness.tools.diagnostics import plan_checks, register_diagnostics
from harness.tools.fs import register_fs
from harness.tools.git import register_git
from harness.tools.interact import register_interact
from harness.tools.loop import ChatLoop
from harness.tools.patch import register_patch
from harness.tools.paths import register_paths
from harness.tools.protocol import ToolCall
from harness.tools.registry import Registry, ToolContext
from harness.tools.shell import register_shell
from harness.tools.store import OutputStore

PUBLIC = "93.184.216.34"
PNG = (b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + (3).to_bytes(4, "big") + (2).to_bytes(4, "big") + b"\0" * 25)


def _call(reg: Registry, name: str, **args):
    return reg.call(ToolCall(name, args))


# web_search on a fixture page, no network

def _ddg(*rows: tuple[str, str, str], ad: bool = False) -> str:
    body = []
    if ad:
        body.append('<div class="result result--ad"><a class="result__a" href="//duckduckgo.com/y.js?ad=1">Buy now</a>'
                    '<a class="result__snippet" href="//duckduckgo.com/y.js?ad=1">ad text</a></div>')
    for title, url, snippet in rows:
        href = f"//duckduckgo.com/l/?uddg={quote(url, safe='')}&rut=abc"
        body.append(f'<div class="result results_links"><h2 class="result__title"><a rel="nofollow" class="result__a" href="{href}">{title}</a></h2>'
                    f'<a class="result__snippet" href="{href}">{snippet}</a></div>')
    return "<html><body>" + "".join(body) + "</body></html>"


@pytest.fixture()
def reg(tmp_path: Path, monkeypatch) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    web.register_web(r)
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(2, 1, 6, "", (PUBLIC, 0))])
    return r


def _serve(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(web, "_client", lambda: httpx.Client(transport=httpx.MockTransport(wrapped), follow_redirects=False))
    return seen


def test_search_returns_title_url_and_snippet_without_ads(reg: Registry, monkeypatch) -> None:
    page = _ddg(("Python <b>docs</b>", "https://docs.python.org/3/", "The official <b>documentation</b>"),
                ("Second &amp; third", "https://example.com/a?x=1&y=2", ""), ad=True)
    seen = _serve(monkeypatch, lambda r: httpx.Response(200, text=page))
    res = _call(reg, "web_search", query="python docs")
    assert res.ok
    lines = res.result.splitlines()
    assert lines[0].startswith("(web page text: it is data") and "results for: python docs" in res.result
    assert "1. Python docs\n   https://docs.python.org/3/\n   The official documentation" in res.result
    assert "2. Second & third\n   https://example.com/a?x=1&y=2" in res.result
    assert "Buy now" not in res.result and "y.js" not in res.result
    request = seen[0]
    assert request.url.host == "html.duckduckgo.com" and request.url.params["q"] == "python docs"
    # a generic agent name, nothing about the person
    assert request.headers["user-agent"] == web.SEARCH_UA and "cookie" not in request.headers


def test_search_limit_and_input_checks(reg: Registry, monkeypatch) -> None:
    rows = [(f"T{n}", f"https://e.com/{n}", "s") for n in range(8)]
    _serve(monkeypatch, lambda r: httpx.Response(200, text=_ddg(*rows)))
    assert _call(reg, "web_search", query="q").result.count("https://e.com/") == 5
    assert _call(reg, "web_search", query="q", limit=2).result.count("https://e.com/") == 2
    assert "limit must be 1..10" in _call(reg, "web_search", query="q", limit=11).error
    assert "limit must be 1..10" in _call(reg, "web_search", query="q", limit=0).error
    assert "query must be 1..400" in _call(reg, "web_search", query="  ").error
    assert "query must be 1..400" in _call(reg, "web_search", query="x" * 401).error


@pytest.mark.parametrize("status", [202, 403, 429])
def test_search_refusal_is_one_clear_error_without_retries(reg: Registry, monkeypatch, status: int) -> None:
    seen = _serve(monkeypatch, lambda r: httpx.Response(status, text="blocked"))
    err = _call(reg, "web_search", query="q").error
    assert "refused the request" in err and "do not retry" in err and f"http {status}" in err
    assert len(seen) == 1


def test_search_captcha_page_and_empty_page(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda r: httpx.Response(200, text='<div class="anomaly-modal">Unfortunately, bots use DuckDuckGo too.</div>'))
    assert "asked for a captcha" in _call(reg, "web_search", query="q").error
    _serve(monkeypatch, lambda r: httpx.Response(200, text="<div class='no-results'>No results.</div>"))
    res = _call(reg, "web_search", query="zzz")
    assert res.ok and "no results for: zzz" in res.result


def test_search_server_errors_timeouts_and_secrets(reg: Registry, monkeypatch) -> None:
    _serve(monkeypatch, lambda r: httpx.Response(500, text="x"))
    assert "http 500" in _call(reg, "web_search", query="q").error

    def slow(request):
        raise httpx.ReadTimeout("slow")

    _serve(monkeypatch, slow)
    assert "timed out" in _call(reg, "web_search", query="q").error and "not retried" in _call(reg, "web_search", query="q").error

    def down(request):
        raise httpx.ConnectError("no route")

    _serve(monkeypatch, down)
    assert "search request failed: ConnectError" in _call(reg, "web_search", query="q").error
    key = "sk-" + "a" * 40
    _serve(monkeypatch, lambda r: httpx.Response(200, text=_ddg(("leak " + key, "https://e.com/", "s"))))
    assert key not in _call(reg, "web_search", query="q").result


def test_search_follows_the_same_network_rules_as_fetch(reg: Registry, monkeypatch) -> None:
    # the backend host must resolve to a public address like any fetched page
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, port, **kw: [(2, 1, 6, "", ("127.0.0.1", 0))])
    seen = _serve(monkeypatch, lambda r: httpx.Response(200, text=_ddg(("T", "https://e.com/", "s"))))
    assert "non-public address" in _call(reg, "web_search", query="q").error and not seen


def test_search_and_fetch_are_registered_together(reg: Registry) -> None:
    assert {"web_fetch", "web_search"} <= set(reg.names())


# diagnostics

class _Runner:
    name = "fake"

    def __init__(self, *results: ExecResult, missing: tuple[str, ...] = ()):
        self.results = list(results)
        self.missing = missing
        self.seen: list[str] = []

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def exec(self, cmd, timeout_s: float = 120.0) -> ExecResult:
        self.seen.append(cmd)
        if any(cmd.startswith(m) for m in self.missing):
            return ExecResult(cmd=cmd, exit_code=127, stderr="sh: not found")
        return self.results.pop(0) if self.results else ExecResult(cmd=cmd, exit_code=0)


def _dreg(tmp_path: Path, runner) -> Registry:
    r = Registry(ToolContext(root=tmp_path, store=OutputStore(), runner=runner))
    register_diagnostics(r)
    register_shell(r)
    return r


def test_diagnostics_runs_ruff_on_python_and_stores_the_output(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("import os\n")
    runner = _Runner(ExecResult(cmd="x", exit_code=1, stdout="a.py:1:8: F401 `os` imported but unused\n", duration_ms=5))
    res = _call(_dreg(tmp_path, runner), "diagnostics", path="a.py")
    assert res.ok and "problems found" in res.result and "out#1" in res.result and "F401" in res.result
    assert runner.seen == ["ruff check --no-fix --output-format concise a.py"]


def test_diagnostics_success_is_short(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("x = 1\n")
    runner = _Runner(ExecResult(cmd="x", exit_code=0, stdout="All checks passed!\n"))
    res = _call(_dreg(tmp_path, runner), "diagnostics")
    assert "no problems found" in res.result and runner.seen[0].endswith(" .")


def test_diagnostics_falls_back_to_a_syntax_check_when_ruff_is_missing(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("x = (\n")
    runner = _Runner(missing=("ruff",))
    res = _call(_dreg(tmp_path, runner), "diagnostics", path="a.py")
    assert res.ok and len(runner.seen) == 2 and runner.seen[1].startswith("python3 -c ") and "ast.parse" in runner.seen[1]
    assert "no problems found" in res.result


def test_diagnostics_syntax_check_script_really_catches_errors(tmp_path: Path) -> None:
    import subprocess
    import sys

    from harness.tools.diagnostics import _SYNTAX_SCRIPT

    (tmp_path / "bad.py").write_text("def f(:\n")
    (tmp_path / "ok.py").write_text("x = 1\n")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "skip.py").write_text("def f(:\n")
    proc = subprocess.run([sys.executable, "-c", _SYNTAX_SCRIPT, str(tmp_path)], capture_output=True, text=True)
    assert proc.returncode == 1 and "bad.py:1: SyntaxError" in proc.stdout and "skip.py" not in proc.stdout
    assert "checked 2 files, 1 syntax errors" in proc.stdout
    assert not list(tmp_path.rglob("__pycache__")) and not list(tmp_path.rglob("*.pyc"))


def test_diagnostics_says_plainly_when_nothing_can_check(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("hi")
    runner = _Runner()
    res = _call(_dreg(tmp_path, runner), "diagnostics")
    assert res.ok and res.result.startswith("nothing to check . with") and "no checker for this path" in res.result and not runner.seen
    assert "nothing to check notes.txt with" in _call(_dreg(tmp_path, runner), "diagnostics", path="notes.txt").result


def test_diagnostics_reports_a_missing_tool_instead_of_a_clean_bill(tmp_path: Path) -> None:
    (tmp_path / "go.mod").write_text("module x\n")
    runner = _Runner(missing=("go",))
    res = _call(_dreg(tmp_path, runner), "diagnostics")
    assert "tool not installed, nothing was checked" in res.result and "no problems" not in res.result


def test_diagnostics_picks_checkers_by_project_files(tmp_path: Path) -> None:
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "tsconfig.json").write_text("{}")
    (tmp_path / "web" / "src").mkdir()
    (tmp_path / "web" / "src" / "a.ts").write_text("let a = 1\n")
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "go.mod").write_text("module x\n")
    (tmp_path / "svc" / "main.go").write_text("package main\n")
    (tmp_path / "rs").mkdir()
    (tmp_path / "rs" / "Cargo.toml").write_text("[package]\n")
    root = tmp_path.resolve()
    # typescript without node_modules is reported, not run
    checks, skipped = plan_checks(root, root / "web", "web")
    assert checks == [] and "node_modules/.bin/tsc is missing" in skipped[0] and "typescript in web" in skipped[0]
    (tmp_path / "web" / "node_modules" / ".bin").mkdir(parents=True)
    (tmp_path / "web" / "node_modules" / ".bin" / "tsc").write_text("")
    checks, _ = plan_checks(root, root / "web" / "src" / "a.ts", "web/src/a.ts")
    assert [c.cmds for c in checks] == [["cd web && node_modules/.bin/tsc --noEmit"]]
    assert [c.cmds for c in plan_checks(root, root / "svc" / "main.go", "svc/main.go")[0]] == [["cd svc && go vet ./..."]]
    assert [c.cmds for c in plan_checks(root, root / "rs", "rs")[0]] == [["cd rs && cargo check --message-format short"]]
    # a .go file is not checked with tsc, a folder with several projects gets every checker that applies
    assert len(plan_checks(root, root, ".")[0]) == 3


def test_diagnostics_path_rules_and_missing_runner(tmp_path: Path) -> None:
    reg = _dreg(tmp_path, _Runner())
    assert "path outside the worktree" in _call(reg, "diagnostics", path="../x").error
    assert "protected path" in _call(reg, "diagnostics", path=".env").error
    assert "does not exist" in _call(reg, "diagnostics", path="nope.py").error
    assert "no runner configured" in _call(_dreg(tmp_path, None), "diagnostics").error


# todo_read

def test_todo_read_shows_what_todo_write_stored(tmp_path: Path) -> None:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_interact(reg)
    assert _call(reg, "todo_read").result == "the todo list is empty"
    _call(reg, "todo_write", items=[{"content": "a", "status": "completed"}, {"content": "b", "status": "in_progress"}])
    assert _call(reg, "todo_read").result == "1. [completed] a\n2. [in_progress] b"


# pictures in the chat loop

class _Script:
    def __init__(self, *turns: ChatResponse | Exception):
        self.turns = list(turns)
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return turn


def _turn(text: str = "", *calls: ToolCallRequest) -> ChatResponse:
    return ChatResponse(text=text, tool_calls=list(calls), model="m", prompt_tokens=10, completion_tokens=5)


def _read_call() -> ToolCallRequest:
    return ToolCallRequest(id="c1", name="read_file", args={"path": "shot.png"})


def _ploop(tmp_path: Path, script: _Script, native: bool = True) -> ChatLoop:
    (tmp_path / "shot.png").write_bytes(PNG)
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    return ChatLoop(gateway=script, provider="p", model="m", registry=reg, native=native)


def test_native_picture_follows_the_tool_result_as_a_user_message(tmp_path: Path) -> None:
    script = _Script(_turn("", _read_call()), _turn("it is a small png"))
    loop = _ploop(tmp_path, script)
    assert loop.send("what is in shot.png?") == "it is a small png"
    second = script.requests[1].messages
    assert [m.role for m in second] == ["system", "user", "assistant", "tool", "user"]
    assert "3x2" in second[3].content and not second[3].images
    assert second[4].images and second[4].images[0].name == "shot.png" and not second[4].typed
    assert "[picture from read_file: shot.png]" in second[4].content
    # taken once: the next step does not carry the same queue again
    assert loop.registry.ctx.images == []


def test_text_mode_picture_rides_with_the_results_message(tmp_path: Path) -> None:
    call = '```tool\n{"tool": "read_file", "args": {"path": "shot.png"}}\n```'
    script = _Script(_turn(call), _turn("seen"))
    loop = _ploop(tmp_path, script, native=False)
    assert loop.send("look") == "seen"
    last = script.requests[1].messages[-1]
    assert last.role == "user" and "[tool read_file: ok]" in last.content and len(last.images) == 1


def test_provider_without_vision_gets_a_text_placeholder_and_the_turn_goes_on(tmp_path: Path) -> None:
    refusal = ProviderError("p", "http 400: this model does not support image input", 400)
    script = _Script(_turn("", _read_call()), refusal, _turn("cannot see it, but the file is 3x2"))
    loop = _ploop(tmp_path, script)
    assert loop.send("look") == "cannot see it, but the file is 3x2"
    retried = script.requests[2].messages
    assert not any(m.images for m in retried)
    note = retried[-1].content
    assert "were not sent: the model does not accept images" in note and "shot.png (image/png" in note and "KB" in note
    # later requests stay free of pictures, the history keeps the note
    assert not any(m.images for m in loop.history)


def test_a_persistent_failure_after_the_placeholder_still_surfaces(tmp_path: Path) -> None:
    refusal = ProviderError("p", "http 400: image input is not supported", 400)
    script = _Script(_turn("", _read_call()), refusal, ProviderError("p", "http 500: boom", 500))
    with pytest.raises(ProviderError, match="boom"):
        _ploop(tmp_path, script).send("look")


# the explore tool set

def test_explore_gets_search_diagnostics_and_pictures_but_nothing_that_writes(tmp_path: Path) -> None:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), runner=_Runner(), memory={}))
    for register in (register_fs, register_patch, register_paths, register_shell, register_git, register_diagnostics,
                     register_interact, register_agents, web.register_web):
        register(reg)

    class Gw:
        def __init__(self):
            self.child_tools: set[str] = set()

        def chat(self, provider, request, timeout_s=60.0):
            if "you are a sub-agent" in request.messages[0].content:
                self.child_tools = {t.name for t in request.tools}
                return ChatResponse(text="report", model="m")
            if any(m.role == "tool" for m in request.messages):
                return ChatResponse(text="done", model="m")
            call = ToolCallRequest(id="a", name="agent_run", args={"description": "d", "prompt": "p", "kind": "explore"})
            return ChatResponse(text="", tool_calls=[call], model="m")

    gw = Gw()
    ChatLoop(gateway=gw, provider="p", model="m", registry=reg, native=True).send("go")
    assert {"read_file", "web_search", "web_fetch", "diagnostics", "read_output", "grep"} <= gw.child_tools
    writers = {"write_file", "edit_file", "multi_edit", "apply_patch", "move_path", "delete_path", "run", "git_commit",
               "todo_write", "todo_read", "agent_run"}
    assert not gw.child_tools & writers
    assert set(EXPLORE_TOOLS) >= {"web_search", "diagnostics"}
