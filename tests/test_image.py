"""sandbox image distribution: manifest selection, verified download, docker load, cli wiring."""

from __future__ import annotations

import gzip
import hashlib
import json
import stat
import sys
from pathlib import Path

import httpx
import pytest

from harness import cli
from harness.sandbox import image
from harness.sandbox.image import ImageError, pick_entry

PAYLOAD = gzip.compress(b"not a real docker archive, the fake runtime does not care")
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
MANIFEST = {
    "name": "isocode/sandbox",
    "tag": "0.1",
    "images": [
        {"arch": "arm64", "file": "sandbox-arm64.tar.gz", "sha256": DIGEST, "size": len(PAYLOAD)},
        {"arch": "amd64", "file": "https://cdn.example/sandbox-amd64.tar.gz", "sha256": "0" * 64},
    ],
}


posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fake runtime is a #!/bin/sh script")


def _fake_runtime(tmp_path: Path, exit_code: int = 0) -> str:
    # stands in for docker: records its argv, answers `image inspect` and `load`
    script = tmp_path / "fakedocker"
    log = tmp_path / "calls.log"
    script.write_text(f'#!/bin/sh\necho "$@" >> {log}\nexit {exit_code}\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return str(script)


def _serve(monkeypatch, files: dict[str, bytes]):
    # httpx.get for the manifest, httpx.stream for the tarball, both answered from a dict
    def respond(url: str):
        if url not in files:
            return httpx.Response(404, request=httpx.Request("GET", url))
        return httpx.Response(200, content=files[url], request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", lambda url, **kw: respond(url))

    class _Stream:
        def __init__(self, url):
            self.resp = respond(url)

        def __enter__(self):
            self.resp.raise_for_status()
            return self.resp

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(httpx, "stream", lambda method, url, **kw: _Stream(url))


def test_pick_entry_by_arch():
    assert pick_entry(MANIFEST, "arm64")["file"] == "sandbox-arm64.tar.gz"
    with pytest.raises(ImageError, match="riscv64"):
        pick_entry(MANIFEST, "riscv64")
    with pytest.raises(ImageError):
        pick_entry({}, "arm64")


@posix_only
def test_pull_verifies_then_loads(tmp_path: Path, monkeypatch):
    base = "https://host.example/isocode/sandbox"
    _serve(monkeypatch, {f"{base}/manifest.json": json.dumps(MANIFEST).encode(), f"{base}/sandbox-arm64.tar.gz": PAYLOAD})
    runtime = _fake_runtime(tmp_path)
    info = image.pull_image(f"{base}/manifest.json", runtime, arch="arm64")
    assert info["sha256"] == DIGEST and info["bytes"] == len(PAYLOAD)
    assert (tmp_path / "calls.log").read_text().startswith("load -i ")


@posix_only
def test_pull_rejects_tampered_tarball_before_docker(tmp_path: Path, monkeypatch):
    base = "https://host.example/x"
    _serve(monkeypatch, {f"{base}/manifest.json": json.dumps(MANIFEST).encode(), f"{base}/sandbox-arm64.tar.gz": PAYLOAD + b"!"})
    with pytest.raises(ImageError, match="sha256 mismatch"):
        image.pull_image(f"{base}/manifest.json", _fake_runtime(tmp_path), arch="arm64")
    assert not (tmp_path / "calls.log").exists(), "docker must never see an unverified file"


def test_pinned_digest_beats_manifest(tmp_path: Path, monkeypatch):
    base = "https://host.example/x"
    _serve(monkeypatch, {f"{base}/manifest.json": json.dumps(MANIFEST).encode(), f"{base}/sandbox-arm64.tar.gz": PAYLOAD})
    with pytest.raises(ImageError, match="sha256 mismatch"):
        image.pull_image(f"{base}/manifest.json", _fake_runtime(tmp_path), pinned_sha256="f" * 64, arch="arm64")


def test_manifest_404_is_a_clean_error(tmp_path: Path, monkeypatch):
    _serve(monkeypatch, {})
    with pytest.raises(ImageError, match="cannot read manifest"):
        image.pull_image("https://host.example/missing.json", _fake_runtime(tmp_path), arch="arm64")


@posix_only
def test_image_present_follows_exit_code(tmp_path: Path):
    assert image.image_present(_fake_runtime(tmp_path, 0), "isocode/sandbox:0.1") is True
    assert image.image_present(_fake_runtime(tmp_path, 1), "isocode/sandbox:0.1") is False
    assert image.image_present("/nonexistent/docker", "x") is False


def test_cli_status_and_pull_without_runtime(tmp_path: Path, capsys, monkeypatch):
    monkeypatch.setattr(cli, "detect_runtime", lambda: "")
    assert cli.main(["sandbox", "image", "status", "--root", str(tmp_path), "--json"]) == 1
    status = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert status["ok"] is True and status["present"] is None and status["image"] == "isocode/sandbox:0.1"
    assert cli.main(["sandbox", "image", "pull", "--root", str(tmp_path), "--json"]) == 2
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["ok"] is False


@posix_only
def test_docker_sandbox_hints_when_own_image_missing(tmp_path: Path):
    from harness.sandbox.runner import DockerSandbox

    box = DockerSandbox(tmp_path, runtime=_fake_runtime(tmp_path, 1))
    with pytest.raises(RuntimeError, match="harness sandbox image pull"):
        box.start()
