"""mcp tests, breaker behavior and hub fallbacks."""

from __future__ import annotations

from harness.mcp.breaker import CircuitBreaker
from harness.mcp.graphify import NativeGraphProvider, build_import_graph, find_cycles
from harness.mcp.hub import Hub
from harness.mcp.ida import IdaProvider
from harness.mcp.types import ToolResult


class _flaky:
    # fails twice, then recovers, classic sidecar hiccup
    name = "flaky"
    calls = 0

    def ping(self) -> bool:
        return True

    def call(self, tool: str, args: dict) -> ToolResult:
        self.calls += 1
        if self.calls <= 2:
            raise RuntimeError("boom")
        return ToolResult(tool=tool, ok=True, result={"n": 1})


def test_breaker_opens_and_cools_down():
    # three strikes open the circuit, cooldown closes it again
    breaker = CircuitBreaker("x", max_failures=3, cooldown_s=0.01)
    assert not breaker.is_open
    for _ in range(3):
        breaker.record_failure("bad")
    assert breaker.is_open
    import time

    time.sleep(0.02)
    assert not breaker.is_open


def test_hub_falls_back_after_failures():
    # hub degrades to fallback with a warning instead of raising
    hub = Hub()
    flaky = _flaky()
    hub.register(flaky, fallback=lambda tool, args: ToolResult(tool=tool, ok=True, result="fb"), max_failures=2)
    first = hub.call("flaky", "t", {})
    assert first.fallback_used
    assert hub.warnings
    # breaker opens after two, third call skips the sidecar entirely
    hub.call("flaky", "t", {})
    assert hub._breakers["flaky"].is_open


def test_hub_unknown_provider():
    # unknown names fail cleanly as ToolResult, never an exception
    hub = Hub()
    result = hub.call("ghost", "t", {})
    assert not result.ok


def test_native_graph_finds_cycle(tmp_path):
    # two files importing each other are one cycle
    (tmp_path / "a.py").write_text("import b\n", encoding="utf-8")
    (tmp_path / "b.py").write_text("import a\n", encoding="utf-8")
    graph = build_import_graph(tmp_path)
    assert len(graph) == 2
    assert len(find_cycles(graph)) == 1


def test_ida_missing_is_noop():
    # no IDA on PATH means an honest unavailable result
    provider = IdaProvider(binary="definitely-not-ida-12345")
    assert not provider.ping()
    result = provider.call("analyze", {})
    assert not result.ok
    assert "not installed" in result.error


def test_native_graph_provider_call(tmp_path):
    # provider envelope wraps the graph numbers
    (tmp_path / "solo.py").write_text("x = 1\n", encoding="utf-8")
    result = NativeGraphProvider().call("analyze", {"path": str(tmp_path)})
    assert result.ok
    assert result.result["files"] == 1
