"""chat attachments: wire form per provider, limits and saving, context accounting, quotes, and the event stream."""

from __future__ import annotations

import base64
import json
import os
import queue
import sys
import threading
from pathlib import Path

import httpx
import pytest

from harness.providers.anthropic import AnthropicAdapter
from harness.providers.anthropic import wire_messages as anthropic_wire
from harness.providers.base import ChatMessage, ChatRequest, ChatResponse, ImagePart, ProviderError
from harness.providers.ollama import OllamaAdapter
from harness.providers.openai import OpenAIAdapter
from harness.providers.openai import wire_messages as openai_wire
from harness.providers.responses import wire_input
from harness.tools import attachments as att
from harness.tools import cli as chat_cli
from harness.tools.compact import apply_summary, choose_cut, serialize
from harness.tools.context import IMAGE_TOKENS, message_tokens
from harness.tools.fs import register_fs
from harness.tools.inputs import InputError
from harness.tools.interact import register_interact
from harness.tools.loop import ChatLoop, ImagesRejected
from harness.tools.memory import MemoryStore
from harness.tools.registry import Registry, ToolContext
from harness.tools.store import OutputStore

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
JPEG = b"\xff\xd8\xff\xe0" + b"\0" * 16
GIF = b"GIF89a" + b"\0" * 10
WEBP = b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 8


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _item(name: str, data: bytes, mime: str = "") -> dict:
    return {"name": name, "mime": mime, "data": _b64(data)}


IMG = ImagePart(mime="image/png", data=_b64(PNG), name="a.png")


# wire form per adapter

def test_openai_image_becomes_a_content_array_text_first() -> None:
    wire = openai_wire([ChatMessage(role="user", content="what is this", images=[IMG])])
    assert wire == [{"role": "user", "content": [
        {"type": "text", "text": "what is this"},
        {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(PNG)}"}},
    ]}]


def test_openai_message_without_images_is_unchanged() -> None:
    assert openai_wire([ChatMessage(role="user", content="hi")]) == [{"role": "user", "content": "hi"}]


def test_anthropic_image_block_goes_before_the_text() -> None:
    wire = anthropic_wire([ChatMessage(role="user", content="what is this", images=[IMG])])
    assert wire == [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": _b64(PNG)}},
        {"type": "text", "text": "what is this"},
    ]}]


def test_responses_uses_input_image_next_to_input_text() -> None:
    _, items = wire_input([ChatMessage(role="user", content="what is this", images=[IMG])])
    assert items == [{"type": "message", "role": "user", "content": [
        {"type": "input_text", "text": "what is this"},
        {"type": "input_image", "image_url": f"data:image/png;base64,{_b64(PNG)}"},
    ]}]


class _Resp:
    status_code = 200
    text = ""

    def __init__(self, body: dict):
        self._body = body

    def json(self) -> dict:
        return self._body


def test_ollama_sends_pictures_on_its_openai_compatible_route(monkeypatch) -> None:
    seen: dict = {}

    def fake_post(url, json=None, timeout=None):
        seen.update(url=url, body=json)
        return _Resp({"model": "m", "choices": [{"message": {"content": "a cat"}}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    out = OllamaAdapter("o", "http://x").chat(ChatRequest(messages=[ChatMessage(role="user", content="look", images=[IMG])]))
    assert out.text == "a cat" and seen["url"].endswith("/v1/chat/completions")
    assert seen["body"]["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")


def test_openai_and_anthropic_post_the_picture_in_the_request_body(monkeypatch) -> None:
    bodies: list[dict] = []

    def fake_post(url, json=None, headers=None, timeout=None):
        bodies.append(json)
        return _Resp({"model": "m", "choices": [{"message": {"content": "ok"}}], "content": [{"type": "text", "text": "ok"}]})

    monkeypatch.setattr(httpx, "post", fake_post)
    req = ChatRequest(messages=[ChatMessage(role="user", content="look", images=[IMG])])
    OpenAIAdapter("o", "http://x").chat(req)
    AnthropicAdapter("a", "http://x").chat(req)
    assert bodies[0]["messages"][0]["content"][1]["type"] == "image_url"
    assert bodies[1]["messages"][0]["content"][0]["type"] == "image"


def test_images_survive_a_json_round_trip_of_the_history() -> None:
    m = ChatMessage(role="user", content="x", typed=True, images=[IMG])
    assert ChatMessage.model_validate(json.loads(m.model_dump_json())) == m
    # an old saved message without the field still loads
    assert ChatMessage.model_validate({"role": "user", "content": "old"}).images == []


# limits, names, saving

def test_names_lose_paths_and_odd_characters() -> None:
    assert att.sanitize_name("../../etc/passwd") == "passwd"
    assert att.sanitize_name("C:\\Users\\me\\scan 1.png") == "scan 1.png"
    assert att.sanitize_name("a\0b\nc<>|.txt") == "a_b_c___.txt"
    assert att.sanitize_name("...") == "file" and att.sanitize_name("") == "file"
    assert att.sanitize_name(".env") == "env"
    long = att.sanitize_name("x" * 300 + ".png")
    assert len(long) <= att.MAX_NAME_CHARS and long.endswith(".png")


def test_picture_kinds_come_from_the_bytes_not_the_label() -> None:
    assert [att.sniff_image(b) for b in (PNG, JPEG, GIF, WEBP)] == ["image/png", "image/jpeg", "image/gif", "image/webp"]
    assert att.sniff_image(b"<svg></svg>") == "" and att.sniff_image(b"") == ""


def test_prepare_saves_text_picture_and_binary_and_describes_each(tmp_path: Path) -> None:
    out = att.prepare(tmp_path, "chat:1a2b3c4d", [
        _item("shot.png", PNG, "image/png"), _item("notes.txt", "привет, мир\n".encode(), "text/plain"),
        _item("blob.bin", b"\x00\x01\x02" * 10, "application/octet-stream"),
    ])
    folder = tmp_path / ".harness" / "uploads" / "chat-1a2b3c4d"
    assert (folder / "shot.png").read_bytes() == PNG and (folder / "blob.bin").is_file()
    assert (folder / "notes.txt").read_text(encoding="utf-8") == "привет, мир\n"
    assert [i.mime for i in out.images] == ["image/png"] and out.images[0].data == _b64(PNG)
    assert [s["kind"] for s in out.saved] == ["image", "text", "binary"]
    assert out.saved[0]["path"] == ".harness/uploads/chat-1a2b3c4d/shot.png"
    assert "[attached image shot.png, image/png" in out.extra_text and "saved to .harness/uploads/chat-1a2b3c4d/shot.png" in out.extra_text
    assert "[attached file notes.txt, saved to .harness/uploads/chat-1a2b3c4d/notes.txt]\nпривет, мир" in out.extra_text
    assert "[attached file blob.bin, 30 B, saved to .harness/uploads/chat-1a2b3c4d/blob.bin; binary, inspect it with shell commands]" in out.extra_text


def test_a_mislabeled_picture_is_still_a_picture_and_a_fake_one_is_not(tmp_path: Path) -> None:
    out = att.prepare(tmp_path, "c", [_item("x.txt", PNG, "text/plain"), _item("y.png", b"just text", "image/png")])
    assert [s["kind"] for s in out.saved] == ["image", "text"]


def test_big_text_and_non_utf8_are_binary_for_the_model(tmp_path: Path) -> None:
    big = b"a" * (att.MAX_TEXT_BYTES + 1)
    out = att.prepare(tmp_path, "c", [_item("big.txt", big), _item("latin.txt", "caf\xe9".encode("latin-1"))])
    assert [s["kind"] for s in out.saved] == ["binary", "binary"]
    assert "a" * 50 not in out.extra_text


def test_equal_names_get_a_numeric_suffix_and_nothing_is_overwritten(tmp_path: Path) -> None:
    att.prepare(tmp_path, "c", [_item("a.txt", b"one")])
    out = att.prepare(tmp_path, "c", [_item("a.txt", b"two"), _item("a.txt", b"three")])
    folder = tmp_path / ".harness" / "uploads" / "c"
    assert [s["name"] for s in out.saved] == ["a-2.txt", "a-3.txt"]
    assert (folder / "a.txt").read_bytes() == b"one" and (folder / "a-3.txt").read_bytes() == b"three"


def test_a_name_with_dots_cannot_leave_the_uploads_folder(tmp_path: Path) -> None:
    out = att.prepare(tmp_path, "c", [_item("../../../escape.txt", b"x"), _item("..", b"y")])
    assert out.saved[0]["path"] == ".harness/uploads/c/escape.txt" and out.saved[1]["name"] == "file"
    assert not (tmp_path / "escape.txt").exists()


def test_a_symlinked_uploads_folder_cannot_lead_out_of_the_project(tmp_path: Path) -> None:
    project, outside = tmp_path / "p", tmp_path / "outside"
    (project / ".harness").mkdir(parents=True)
    outside.mkdir()
    os.symlink(outside, project / ".harness" / "uploads")
    with pytest.raises(InputError, match="outside the project"):
        att.prepare(project, "c", [_item("a.txt", b"x")])
    assert list(outside.rglob("*.txt")) == []


def test_limits_reject_the_whole_message_and_save_nothing(tmp_path: Path) -> None:
    over = [_item("a.bin", b"x" * (att.MAX_FILE_BYTES + 1))]
    with pytest.raises(InputError, match="limit is 10.0 MB per file"):
        att.prepare(tmp_path, "c", [_item("ok.txt", b"fine"), *over])
    with pytest.raises(InputError, match="too many attachments: 11"):
        att.prepare(tmp_path, "c", [_item(f"f{i}", b"x") for i in range(11)])
    chunk = b"x" * (att.MAX_FILE_BYTES - 1)
    with pytest.raises(InputError, match="over 25.0 MB together"):
        att.prepare(tmp_path, "c", [_item(f"f{i}", chunk) for i in range(3)])
    with pytest.raises(InputError, match="not valid base64"):
        att.prepare(tmp_path, "c", [{"name": "a", "mime": "", "data": "***"}])
    with pytest.raises(InputError, match="must be a list"):
        att.prepare(tmp_path, "c", {"name": "a"})
    assert not (tmp_path / ".harness" / "uploads").exists()


def test_exactly_at_the_limits_passes(tmp_path: Path) -> None:
    out = att.prepare(tmp_path, "c", [_item(f"f{i}.bin", b"\0" * 100) for i in range(att.MAX_FILES)])
    assert len(out.saved) == att.MAX_FILES
    assert att.prepare(tmp_path, "d", [_item("max.bin", b"\0" * att.MAX_FILE_BYTES)]).saved[0]["size"] == att.MAX_FILE_BYTES


def test_no_attachments_is_a_noop(tmp_path: Path) -> None:
    out = att.prepare(tmp_path, "c", None)
    assert out.extra_text == "" and out.images == [] and not (tmp_path / ".harness").exists()


def test_tools_can_read_an_upload_but_not_change_it_or_the_rest_of_harness(tmp_path: Path) -> None:
    att.prepare(tmp_path, "c", [_item("notes.txt", b"hello upload\n")])
    (tmp_path / ".harness" / "secret.txt").write_text("nope")
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore()))
    register_fs(reg)
    from harness.tools.protocol import ToolCall

    assert "hello upload" in reg.call(ToolCall("read_file", {"path": ".harness/uploads/c/notes.txt"})).result
    assert "notes.txt" in reg.call(ToolCall("list_dir", {"path": ".harness/uploads/c"})).result
    assert not reg.call(ToolCall("read_file", {"path": ".harness/secret.txt"})).ok
    assert not reg.call(ToolCall("write_file", {"path": ".harness/uploads/c/notes.txt", "content": "x"})).ok


# context accounting and compaction

def test_a_picture_costs_a_fixed_estimate() -> None:
    plain = ChatMessage(role="user", content="look")
    assert message_tokens(plain.model_copy(update={"images": [IMG, IMG]})) == message_tokens(plain) + 2 * IMAGE_TOKENS == message_tokens(plain) + 2000


def test_compaction_sees_pictures_as_notes_and_keeps_them_in_the_kept_tail() -> None:
    history = [
        ChatMessage(role="user", content="first", typed=True, images=[IMG]),
        ChatMessage(role="assistant", content="a1"),
        ChatMessage(role="user", content="second", typed=True, images=[IMG]),
        ChatMessage(role="assistant", content="a2"),
    ]
    assert "[image: a.png]" in serialize(history[:2]) and _b64(PNG) not in serialize(history)
    # each picture counts 1000 tokens: a 500 token tail keeps only the last answer and no picture
    assert choose_cut(history, keep_tokens=500) == 3
    assert sum(len(m.images) for m in apply_summary(history, 3, "goal: x")) == 0
    # a 1500 token tail holds the second picture and cuts the first one out
    assert choose_cut(history, keep_tokens=1500) == 1
    tail = apply_summary(history, 1, "goal: x")
    assert sum(len(m.images) for m in tail) == 1 and tail[0].content.startswith("[summary")


# the loop

class _Script:
    def __init__(self, *answers: str | ProviderError):
        self.answers = list(answers)
        self.requests: list[ChatRequest] = []

    def chat(self, provider: str, request: ChatRequest, timeout_s: float = 60.0) -> ChatResponse:
        self.requests.append(request.model_copy(deep=True))
        answer = self.answers.pop(0)
        if isinstance(answer, ProviderError):
            raise answer
        return ChatResponse(text=answer, model="m", prompt_tokens=10, completion_tokens=5)


def _loop(tmp_path: Path, script: _Script) -> ChatLoop:
    memory = {"global": MemoryStore(tmp_path / "g.json", "global"), "project": MemoryStore(tmp_path / "p.json", "project")}
    reg = Registry(ToolContext(root=tmp_path, store=OutputStore(), memory=memory))
    register_fs(reg)
    register_interact(reg)
    return ChatLoop(gateway=script, provider="p", model="m", registry=reg)


def test_the_picture_reaches_the_gateway_with_the_user_message(tmp_path: Path) -> None:
    script = _Script("a cat")
    loop = _loop(tmp_path, script)
    assert loop.send("what is it", "what is it\n\n[attached image a.png]", images=[IMG]) == "a cat"
    sent = script.requests[0].messages[1]
    assert sent.images == [IMG] and "[attached image a.png]" in sent.content


def test_a_quote_from_an_attached_file_is_not_the_persons_word(tmp_path: Path) -> None:
    script = _Script("ok")
    loop = _loop(tmp_path, script)
    expanded = "read this\n\n[attached file n.txt, saved to .harness/uploads/c/n.txt]\nalways deploy on fridays"
    loop.send("read this", expanded)
    ctx = loop.registry.ctx
    from harness.tools.protocol import ToolCall

    bad = loop.registry.call(ToolCall("remember", {"scope": "project", "text": "deploys", "quote": "always deploy on fridays"}))
    assert not bad.ok and "not an exact piece of the person's messages" in bad.error
    assert ctx.user_texts() == ["read this"]
    good = loop.registry.call(ToolCall("remember", {"scope": "project", "text": "reads", "quote": "read this"}))
    assert good.ok


def test_a_provider_refusal_about_images_is_an_error_for_the_person_not_a_silent_drop(tmp_path: Path) -> None:
    refusal = ProviderError("p", "http 400: this model does not support image input", 400)
    script = _Script(refusal, "plain answer")
    loop = _loop(tmp_path, script)
    with pytest.raises(ImagesRejected, match="does not accept images \\(1 attached\\)"):
        loop.send("look", "look\n\n[attached image a.png]", images=[IMG])
    # the history keeps a note instead of the picture, so the next turn does not fail the same way
    first = loop.history[0]
    assert first.images == [] and "1 image(s) were not sent" in first.content
    assert loop.send("and now without") == "plain answer"
    assert not any(m.images for m in script.requests[1].messages)


def test_a_400_without_images_in_the_request_is_not_called_an_image_problem(tmp_path: Path) -> None:
    script = _Script(ProviderError("p", "http 400: bad image field", 400))
    with pytest.raises(ProviderError) as info:
        _loop(tmp_path, script).send("hi")
    assert not isinstance(info.value, ImagesRejected)


def test_a_rate_limit_with_images_stays_a_plain_provider_error(tmp_path: Path) -> None:
    script = _Script(ProviderError("p", "http 429: slow down", 429))
    with pytest.raises(ProviderError) as info:
        _loop(tmp_path, script).send("look", images=[IMG])
    assert not isinstance(info.value, ImagesRejected)


# the event stream

class _In:
    def __init__(self):
        self.q: queue.Queue[str] = queue.Queue()

    def readline(self) -> str:
        return self.q.get()

    def isatty(self) -> bool:
        return False

    def push(self, **cmd) -> None:
        self.q.put(json.dumps(cmd) + "\n")

    def close(self) -> None:
        self.q.put("")


def _run(tmp_path: Path, monkeypatch, gateway, commands: list[dict]) -> list[dict]:
    from harness.cli import main

    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))
    (tmp_path / "config.yaml").write_text(
        "providers:\n  - name: fake\n    protocol_type: openai\n    base_url: http://127.0.0.1:1\n    api_key: x\n    is_active: true\n")
    monkeypatch.setattr(chat_cli, "build_gateway", lambda config, root: gateway)
    events: list[dict] = []
    lock = threading.Lock()

    class Out:
        buf = ""

        def write(self, text: str) -> int:
            with lock:
                self.buf += text
                while "\n" in self.buf:
                    line, self.buf = self.buf.split("\n", 1)
                    if line.strip():
                        events.append(json.loads(line))
            return len(text)

        def flush(self) -> None:
            pass

        def isatty(self) -> bool:
            return False

    stdin = _In()
    monkeypatch.setattr(sys, "stdin", stdin)
    monkeypatch.setattr(sys, "stdout", Out())
    thread = threading.Thread(
        target=lambda: main(["chat", "--events", "--root", str(tmp_path), "--mode", "direct", "--model", "m", "--tools", "native"]),
        daemon=True)
    thread.start()
    for cmd in commands:
        stdin.push(**cmd)
    # every command ends in a turn_finished, then the input closes
    import time

    end = time.monotonic() + 15
    while time.monotonic() < end and sum(e["type"] == "turn_finished" for e in events) < len(commands):
        time.sleep(0.02)
    stdin.close()
    thread.join(timeout=15)
    return events


class _Gateway:
    def __init__(self, *turns: ChatResponse | ProviderError):
        self.turns = list(turns)
        self.requests: list[ChatRequest] = []

    def chat(self, provider, request, timeout_s=60.0):
        self.requests.append(request)
        turn = self.turns.pop(0)
        if isinstance(turn, ProviderError):
            raise turn
        return turn

    def available_models(self, provider):
        return ["m"]


def _answer(text: str = "seen") -> ChatResponse:
    return ChatResponse(text=text, model="m", prompt_tokens=50, completion_tokens=3)


def test_send_with_attachments_saves_them_and_the_model_gets_picture_text_and_notes(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(_answer())
    events = _run(tmp_path, monkeypatch, gw, [{"cmd": "send", "text": "check these", "attachments": [
        _item("shot.png", PNG, "image/png"), _item("todo.md", b"- ship it\n", "text/markdown"), _item("a.zip", b"PK\x03\x04\0\0", "application/zip")]}])
    started = next(e for e in events if e["type"] == "turn_started")
    assert started["text"] == "check these" and [a["kind"] for a in started["attachments"]] == ["image", "text", "binary"]
    assert all("data" not in a for a in started["attachments"])
    user = gw.requests[0].messages[1]
    assert user.images and user.images[0].mime == "image/png"
    assert "check these" in user.content and "- ship it" in user.content and "a.zip" in user.content and "binary" in user.content
    chat_dir = next((tmp_path / ".harness" / "uploads").iterdir())
    assert sorted(p.name for p in chat_dir.iterdir()) == ["a.zip", "shot.png", "todo.md"]
    assert next(e for e in events if e["type"] == "turn_finished")["status"] == "ok"


def test_send_without_attachments_is_the_old_command(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(_answer())
    events = _run(tmp_path, monkeypatch, gw, [{"cmd": "send", "text": "hi"}])
    assert "attachments" not in next(e for e in events if e["type"] == "turn_started")
    assert gw.requests[0].messages[1].images == [] and not (tmp_path / ".harness" / "uploads").exists()


def test_attachments_alone_make_a_message_and_over_the_limit_nothing_is_sent(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(_answer())
    events = _run(tmp_path, monkeypatch, gw, [
        {"cmd": "send", "text": "", "attachments": [_item(f"f{i}", b"x") for i in range(11)]},
        {"cmd": "send", "text": "", "attachments": [_item("only.txt", b"just a file")]},
    ])
    finished = [e for e in events if e["type"] == "turn_finished"]
    assert finished[0]["status"] == "error" and "message not sent: too many attachments: 11" in finished[0]["error"]
    # the refused message never reached the model and saved nothing, the second one did
    assert len(gw.requests) == 1 and "just a file" in gw.requests[0].messages[1].content
    names = [p.name for p in (tmp_path / ".harness" / "uploads").rglob("*") if p.is_file()]
    assert names == ["only.txt"]


def test_a_model_without_vision_gives_the_person_a_clear_error_event(tmp_path: Path, monkeypatch) -> None:
    gw = _Gateway(ProviderError("fake", "http 400: image_url is not supported by this model", 400))
    events = _run(tmp_path, monkeypatch, gw, [{"cmd": "send", "text": "look", "attachments": [_item("a.png", PNG, "image/png")]}])
    done = next(e for e in events if e["type"] == "turn_finished")
    assert done["status"] == "error" and "does not accept images" in done["error"] and "pick a model that sees them" in done["error"]
