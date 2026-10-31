"""tool protocol and registry tests, parsing, schema checks and error containment."""

from __future__ import annotations

from pathlib import Path

import pytest

from harness.tools.protocol import ToolCall, ToolFormatError, format_result, parse_tool_calls
from harness.tools.registry import Param, Registry, Tool, ToolContext
from harness.tools.store import OutputStore


def _registry(tmp_path: Path) -> Registry:
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    reg.add(Tool("echo", "return text", {"text": Param(str, "text"), "times": Param(int, "n", False)},
                 lambda ctx, a: a["text"] * a.get("times", 1)))
    reg.add(Tool("boom", "always fails", {}, lambda ctx, a: 1 / 0))
    return reg


def test_plain_answer_has_no_calls() -> None:
    assert parse_tool_calls("done, all tests pass") == []


def test_parses_several_blocks_in_order() -> None:
    text = 'first\n```tool\n{"tool": "a", "args": {"x": 1}}\n```\nthen\n```tool\n{"tool": "b"}\n```'
    assert parse_tool_calls(text) == [ToolCall("a", {"x": 1}), ToolCall("b", {})]


@pytest.mark.parametrize(
    "block",
    ["{not json}", '{"args": {}}', '{"tool": "a", "args": [1]}', '["a"]', '{"tool": ""}'],
)
def test_bad_blocks_raise_with_a_fixable_message(block: str) -> None:
    with pytest.raises(ToolFormatError):
        parse_tool_calls(f"```tool\n{block}\n```")


def test_call_limit_is_enforced() -> None:
    text = "".join('```tool\n{"tool": "a"}\n```\n' for _ in range(3))
    with pytest.raises(ToolFormatError):
        parse_tool_calls(text, max_calls=2)


def test_result_header_marks_failures() -> None:
    assert format_result("x", True, "fine").startswith("[tool x: ok]")
    assert format_result("x", False, "bad").startswith("[tool x: error]")


def test_registry_runs_a_valid_call(tmp_path: Path) -> None:
    res = _registry(tmp_path).call(ToolCall("echo", {"text": "ab", "times": 2}))
    assert res.ok and res.result == "abab"


@pytest.mark.parametrize(
    ("args", "needle"),
    [({}, "missing arg"), ({"text": 5}, "bad type"), ({"text": "a", "times": True}, "bad type"),
     ({"text": "a", "extra": 1}, "unknown args")],
)
def test_registry_rejects_bad_args(tmp_path: Path, args: dict, needle: str) -> None:
    res = _registry(tmp_path).call(ToolCall("echo", args))
    assert not res.ok and needle in res.error


def test_unknown_tool_and_crashing_tool_do_not_raise(tmp_path: Path) -> None:
    reg = _registry(tmp_path)
    assert "unknown tool" in reg.call(ToolCall("nope")).error
    crashed = reg.call(ToolCall("boom"))
    assert not crashed.ok and "ZeroDivisionError" in crashed.error


def test_prompt_lists_tools_and_marks_optional_args(tmp_path: Path) -> None:
    prompt = _registry(tmp_path).prompt()
    assert "echo(text, times?)" in prompt and "boom()" in prompt


@pytest.mark.parametrize(
    "text",
    [
        '<｜DSML｜calls><｜DSML｜invoke name="show_user"></｜DSML｜invoke></｜DSML｜calls>',
        '<tool_call>{"name": "x"}</tool_call>',
        '<invoke name="run"><parameter name="cmd">ls</parameter></invoke>',
        '{"function_call": {"name": "x"}}',
    ],
)
def test_foreign_tool_syntax_is_a_format_error_not_a_final_answer(text: str) -> None:
    with pytest.raises(ToolFormatError, match="another syntax"):
        parse_tool_calls(text)


def test_foreign_markers_next_to_a_valid_block_do_not_block_the_call() -> None:
    text = 'I will not use <tool_call> tags.\n```tool\n{"tool": "a"}\n```'
    assert parse_tool_calls(text) == [ToolCall("a", {})]
