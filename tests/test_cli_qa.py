"""cli fixes from the qa pass of 2026-12-10: broken configs, provider re-add, timeouts, backends, protected names."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from harness.cli import main
from harness.sandbox.runner import resolve_backend
from harness.sandbox.worker import _is_protected_path


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))


def _json(capsys) -> dict:
    return json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_a_broken_config_is_an_envelope_not_a_traceback(tmp_path: Path, capsys) -> None:
    (tmp_path / "config.yaml").write_text("providers: [\n  - name: x\n", encoding="utf-8")
    assert main(["provider", "list", "--root", str(tmp_path), "--json"]) == 2
    out = _json(capsys)
    assert out["ok"] is False and out["reason"] == "bad_config" and "line" in out["error"]


def test_adding_a_provider_again_without_a_key_keeps_the_key(tmp_path: Path, capsys, monkeypatch) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO("sk-test-0000\n"))
    base = ["provider", "add", "--root", str(tmp_path), "--name", "p", "--protocol", "openai", "--model", "m", "--json"]
    assert main([*base, "--base-url", "https://a.example/v1", "--key-stdin"]) == 0
    capsys.readouterr()
    assert main([*base, "--base-url", "https://b.example/v1"]) == 0
    text = (tmp_path / "config.yaml").read_text(encoding="utf-8")
    assert "{env:P_API_KEY}" in text and "https://b.example/v1" in text


def test_provider_add_refuses_a_non_http_address(tmp_path: Path, capsys) -> None:
    code = main(["provider", "add", "--root", str(tmp_path), "--name", "f", "--protocol", "openai",
                 "--model", "m", "--base-url", "ftp://x", "--json"])
    assert code == 2 and _json(capsys)["reason"] == "bad_url"


def test_preflight_timeout_must_be_a_number(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["preflight", "--timeout", "abc", "--json"])
    assert exc.value.code == 2


def test_an_unknown_sandbox_backend_is_refused_by_name() -> None:
    with pytest.raises(RuntimeError, match="unknown sandbox backend 'qemu9'"):
        resolve_backend("qemu9")


def test_auto_takes_the_wasm_sandbox_when_the_docker_image_is_missing(tmp_path: Path, monkeypatch) -> None:
    from harness.sandbox import runner

    monkeypatch.setattr(runner, "detect_runtime", lambda: "docker")
    monkeypatch.setattr(runner, "_image_present", lambda rt, ref: False)
    monkeypatch.setattr("harness.sandbox.wasi.wasi_available", lambda: True)
    box = runner.build_runner("auto", tmp_path)
    assert box.name == "wasi" and "not pulled" in box.note
    # asked for by name, docker stays docker and fails later with the pull hint
    assert isinstance(runner.build_runner("docker", tmp_path), runner.DockerSandbox)


def test_a_broken_mcp_json_is_reported_on_list(tmp_path: Path, capsys) -> None:
    home = tmp_path / "home"
    home.mkdir()
    (home / "mcp.json").write_text("{not json", encoding="utf-8")
    assert main(["mcp", "list", "--json"]) == 2
    assert "not valid json" in _json(capsys)["error"]


@pytest.mark.parametrize("name", ["credentials.json", "certs/server.pem", "id_rsa", "a/id_ed25519", "x.p12"])
def test_common_credential_files_are_protected(name: str) -> None:
    assert _is_protected_path(name)
