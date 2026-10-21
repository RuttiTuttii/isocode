"""portable git: install from a local fake gateway, failure modes leave nothing behind, identity set and show."""

from __future__ import annotations

import hashlib
import io
import json
import os
import subprocess
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from harness import gitident, gitprovision, preflight
from harness.cli import main
from harness.gitprovision import GitProvisionError
from harness.preflight import Probe, run_preflight


def make_zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


GOOD = make_zip({"cmd/git.exe": b"MZ fake", "mingw64/bin/git.exe": b"MZ fake2", "etc/gitconfig": b"[core]\n"})


class Gateway:
    """A tiny http server: /v1/assets/git/windows-x86_64 describes the zip served at /git.zip."""

    def __init__(self, blob: bytes, *, sha: str | None = None, size: int | None = None, cut: bool = False, published: bool = True):
        self.blob, self.published, self.cut = blob, published, cut
        self.info = {"version": "2.45.1", "sha256": sha or hashlib.sha256(blob).hexdigest(), "size": size if size is not None else len(blob), "url": "/git.zip"}
        gw = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == "/v1/assets/git/windows-x86_64":
                    if not gw.published:
                        self.send_response(404)
                        self.end_headers()
                        return
                    body = json.dumps(gw.info).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/git.zip":
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(gw.blob)))
                    self.end_headers()
                    data = gw.blob[: len(gw.blob) // 2] if gw.cut else gw.blob
                    self.wfile.write(data)
                    if gw.cut:
                        self.wfile.flush()
                        self.connection.close()
                else:
                    self.send_response(404)
                    self.end_headers()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / "home" / ".harness"
    monkeypatch.setenv("HARNESS_HOME", str(h))
    monkeypatch.setattr(gitprovision, "is_supported", lambda: True)
    return h


@pytest.fixture
def gateway():
    made: list[Gateway] = []

    def make(*a, **kw):
        gw = Gateway(*a, **kw)
        made.append(gw)
        return gw

    yield make
    for gw in made:
        gw.close()


def leftovers(h: Path) -> list[str]:
    return sorted(p.name for p in h.iterdir()) if h.exists() else []


def test_install_ok_reports_progress_and_finds_it(home, gateway):
    gw = gateway(GOOD)
    seen: list[tuple[int, int, str]] = []
    exe = gitprovision.install(gw.url, lambda d, t, s: seen.append((d, t, s)))
    assert exe == home / "git" / "cmd" / "git.exe" and exe.read_bytes() == b"MZ fake"
    assert (home / "git" / "mingw64" / "bin" / "git.exe").is_file()
    assert leftovers(home) == ["git"]
    downloads = [s for s in seen if s[2] == "download"]
    assert downloads[-1][:2] == (len(GOOD), len(GOOD)) and {s[2] for s in seen} == {"download", "verify", "unpack"}
    assert gitprovision.portable_exe() == exe


def test_install_replaces_an_older_copy(home, gateway):
    old = home / "git" / "cmd"
    old.mkdir(parents=True)
    (old / "git.exe").write_bytes(b"old")
    (home / "git" / "stale.txt").write_text("x")
    gitprovision.install(gateway(GOOD).url)
    assert (home / "git" / "cmd" / "git.exe").read_bytes() == b"MZ fake"
    assert not (home / "git" / "stale.txt").exists() and leftovers(home) == ["git"]


def test_wrong_sha256_leaves_nothing(home, gateway):
    with pytest.raises(GitProvisionError, match="сумма"):
        gitprovision.install(gateway(GOOD, sha="0" * 64).url)
    assert leftovers(home) == []


def test_wrong_size_leaves_nothing(home, gateway):
    with pytest.raises(GitProvisionError):
        gitprovision.install(gateway(GOOD, size=len(GOOD) + 5).url)
    assert leftovers(home) == []
    with pytest.raises(GitProvisionError, match="больше"):
        gitprovision.install(gateway(GOOD, size=len(GOOD) - 5).url)
    assert leftovers(home) == []


def test_connection_cut_midway_leaves_nothing_and_keeps_old(home, gateway):
    keep = home / "git" / "cmd"
    keep.mkdir(parents=True)
    (keep / "git.exe").write_bytes(b"old")
    with pytest.raises(GitProvisionError):
        gitprovision.install(gateway(GOOD, cut=True).url)
    assert leftovers(home) == ["git"] and (keep / "git.exe").read_bytes() == b"old"


@pytest.mark.parametrize("evil", ["../evil.txt", "cmd/../../evil.txt", "/abs/evil.txt", "C:/evil.txt", "..\\evil.txt"])
def test_zip_slip_is_refused(home, gateway, tmp_path, evil):
    blob = make_zip({"cmd/git.exe": b"x", evil: b"pwn"})
    with pytest.raises(GitProvisionError, match="путь|пределы"):
        gitprovision.install(gateway(blob).url)
    assert leftovers(home) == [] and not (tmp_path / "evil.txt").exists() and not (home.parent / "evil.txt").exists()


def test_symlink_member_is_refused(home, gateway):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("cmd/git.exe", b"x")
        info = zipfile.ZipInfo("link")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    with pytest.raises(GitProvisionError, match="ссылка"):
        gitprovision.install(gateway(buf.getvalue()).url)
    assert leftovers(home) == []


def test_archive_without_git_exe_is_refused(home, gateway):
    with pytest.raises(GitProvisionError, match="git.exe"):
        gitprovision.install(gateway(make_zip({"readme.txt": b"hi"})).url)
    assert leftovers(home) == []


def test_not_published_and_unreachable(home, gateway):
    with pytest.raises(GitProvisionError, match="не опубликован"):
        gitprovision.install(gateway(GOOD, published=False).url)
    gw = gateway(GOOD)
    gw.close()
    with pytest.raises(GitProvisionError, match="недоступен"):
        gitprovision.install(gw.url)
    assert leftovers(home) == []


def test_unsupported_platform_says_package_manager(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "h"))
    monkeypatch.setattr(gitprovision, "is_supported", lambda: False)
    with pytest.raises(GitProvisionError, match="менеджер"):
        gitprovision.install("http://127.0.0.1:1")


def test_find_and_activate_portable(home, monkeypatch):
    monkeypatch.setattr(gitprovision.shutil, "which", lambda name: None)
    assert gitprovision.find_git() is None and gitprovision.activate_portable() is None
    (home / "git" / "cmd").mkdir(parents=True)
    (home / "git" / "cmd" / "git.exe").write_bytes(b"x")
    found = gitprovision.find_git()
    assert found and found.source == "portable"
    monkeypatch.setenv("PATH", "/usr/bin")
    folder = gitprovision.activate_portable()
    assert folder and os.environ["PATH"].startswith(folder)


def test_cli_install_emits_ndjson_then_envelope(home, gateway, capsys, monkeypatch):
    monkeypatch.setattr(gitprovision, "git_version", lambda p: "git version 2.45.1.windows.1")
    assert main(["git", "install", "--url", gateway(GOOD).url, "--json"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.strip().splitlines()]
    events = [x for x in lines if x.get("event") == "progress"]
    assert events and events[-1]["stage"] == "unpack" and {"done", "total"} <= set(events[0])
    assert lines[-1]["ok"] is True and lines[-1]["path"].endswith("git.exe")


def test_cli_install_failure_envelope(home, gateway, capsys):
    assert main(["git", "install", "--url", gateway(GOOD, sha="1" * 64).url, "--json"]) == 1
    last = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert last["ok"] is False and "сумма" in last["error"]


def test_cli_status(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "h"))
    assert main(["git", "status", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["found"] and out["source"] == "path" and "git version" in out["version"]


# ---- preflight ------------------------------------------------------------------------------------------


def _probe_for(status):
    return lambda url, t: Probe(url, status if "/v1/assets/git/" in url else 200, "", "", 5)


def test_preflight_missing_git_is_installable_when_gateway_has_it(home, monkeypatch, tmp_path):
    monkeypatch.setattr(gitprovision.shutil, "which", lambda name: None)
    row = {r.id: r for r in run_preflight(tmp_path, scope="system", probe=_probe_for(200))}["git"]
    assert row.status == "fail" and row.blocking and row.data["installable"] is True and "Скачать Git" in row.hint
    row = {r.id: r for r in run_preflight(tmp_path, scope="system", probe=_probe_for(404))}["git"]
    assert row.blocking and row.data["installable"] is False
    row = {r.id: r for r in run_preflight(tmp_path, scope="system", offline=True)}["git"]
    assert row.data["installable"] is False


def test_preflight_not_installable_off_windows(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "h"))
    monkeypatch.setattr(gitprovision, "is_supported", lambda: False)
    monkeypatch.setattr(gitprovision.shutil, "which", lambda name: None)
    row = {r.id: r for r in run_preflight(tmp_path, scope="system", probe=_probe_for(200))}["git"]
    assert row.blocking and row.data["installable"] is False


def test_preflight_identity_row_carries_values(tmp_path, monkeypatch):
    real = subprocess.run

    def fake(cmd, *a, **kw):
        if cmd[1:3] == ["config", "--get"]:
            out = "Ann\n" if cmd[3] == "user.name" else ""
            return subprocess.CompletedProcess(cmd, 0 if out else 1, out, "")
        return real(cmd, *a, **kw)

    monkeypatch.setattr(preflight.subprocess, "run", fake)
    row = {r.id: r for r in run_preflight(tmp_path, scope="system", offline=True)}["git_identity"]
    assert row.status == "warn" and row.data == {"name": "Ann", "email": ""}


# ---- identity -------------------------------------------------------------------------------------------


def _repo(path: Path) -> Path:
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    return path


@pytest.fixture
def clean_global(tmp_path, monkeypatch):
    # an empty global config, so the real one of the developer is never read or written
    cfg = tmp_path / "gitconfig"
    cfg.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(cfg))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return cfg


def test_identity_repo_scope_roundtrip(tmp_path, clean_global):
    repo = _repo(tmp_path / "r")
    assert gitident.show(repo)["set"] is False
    out = gitident.set_identity("  Анна Иванова ", "anna@example.com", "repo", repo)
    assert out["name"] == "Анна Иванова" and out["email"] == "anna@example.com" and out["set"]
    assert gitident.show(None)["global"] == {"name": "", "email": ""}


def test_identity_global_and_shell_chars_are_literal(tmp_path, clean_global, monkeypatch):
    monkeypatch.chdir(tmp_path)
    gitident.set_identity("Ann $(touch pwned); `x`", "a.b@ex.org", "global")
    assert gitident.show(None)["name"] == "Ann $(touch pwned); `x`" and not (tmp_path / "pwned").exists()


@pytest.mark.parametrize("name,email", [("", "a@b.co"), ("   ", "a@b.co"), ("Ann", "nope"), ("Ann", "a@b"), ("Ann", "a b@c.de"), ("Ann", "")])
def test_identity_validation(name, email, tmp_path, clean_global):
    with pytest.raises(gitident.IdentityError):
        gitident.set_identity(name, email, "global")
    assert gitident.show(None)["set"] is False


def test_identity_repo_scope_needs_a_repo(tmp_path, clean_global):
    with pytest.raises(gitident.IdentityError):
        gitident.set_identity("Ann", "a@b.co", "repo", None)
    with pytest.raises(gitident.IdentityError):
        gitident.set_identity("Ann", "a@b.co", "repo", tmp_path)


def test_cli_identity(tmp_path, clean_global, capsys):
    repo = _repo(tmp_path / "r")
    assert main(["git", "identity", "set", "--name", "Ann", "--email", "ann@example.com", "--scope", "repo", "--root", str(repo), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["name"] == "Ann"
    assert main(["git", "identity", "show", "--root", str(repo), "--json"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["ok"] and shown["email"] == "ann@example.com" and shown["global"]["name"] == ""
    assert main(["git", "identity", "set", "--name", "", "--email", "x", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False
