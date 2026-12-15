"""preflight: every failure scenario a fresh machine can produce, driven without a real network."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from email.utils import formatdate
from pathlib import Path

import pytest

from harness import preflight
from harness.cli import main
from harness.preflight import Probe, run_preflight, summarize, verify_assets


def _repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for argv in (["init", "-b", "main"], ["config", "user.email", "t@t.t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *argv], cwd=path, check=True, capture_output=True)
    (path / "README.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=path, check=True, capture_output=True)
    return path


def _online(url: str, timeout_s: float) -> Probe:
    return Probe(url, 200, "", formatdate(usegmt=True), 12)


def _offline(url: str, timeout_s: float) -> Probe:
    return Probe(url, None, "ConnectError: no route to host", "", 3)


def _by_id(rows) -> dict:
    return {r.id: r for r in rows}


def _fake_assets(tmp_path: Path, wasm: bytes = b"wasm") -> Path:
    # a complete-looking asset tree with a correct manifest; python.wasm is checked against the pinned digest, so it fails
    root = tmp_path / "assets"
    (root / "usr" / "local" / "lib").mkdir(parents=True)
    (root / "site").mkdir()
    (root / "python.wasm").write_bytes(wasm)
    (root / "site" / "mod.py").write_text("x = 1\n")
    import hashlib

    files = {rel: hashlib.sha256((root / rel).read_bytes()).hexdigest() for rel in ("python.wasm", "site/mod.py")}
    (root / "manifest.json").write_text(json.dumps({"files": files}))
    return root


def test_healthy_machine_has_no_blocking_failure(tmp_path: Path):
    rows = run_preflight(_repo(tmp_path / "p"), probe=_online)
    report = summarize(rows)
    ids = _by_id(rows)
    assert report["ok"] and report["blocking"] == []
    assert ids["git"].status == "ok" and ids["project"].status == "ok" and ids["internet"].status == "ok"
    assert ids["cloud"].status == "ok"  # the built-in service address is probed when the config has none


def test_missing_git_blocks(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    rows = run_preflight(tmp_path, offline=True)
    git = _by_id(rows)["git"]
    assert git.status == "fail" and git.blocking and "git-scm.com" in git.hint
    assert "git" in summarize(rows)["blocking"]


def test_old_git_blocks(tmp_path: Path, monkeypatch):
    class Done:
        stdout = "git version 2.3.0"
        returncode = 0

    real_run = subprocess.run
    monkeypatch.setattr(preflight.subprocess, "run", lambda argv, **kw: Done() if argv[1:] == ["--version"] else real_run(argv, **kw))
    assert _by_id(run_preflight(tmp_path, offline=True))["git"].blocking


def test_missing_git_identity_is_a_warning(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)
    row = _by_id(run_preflight(tmp_path, offline=True)).get("git_identity")
    assert row is not None and row.status == "warn" and not row.blocking


def test_project_without_repo_or_commit_warns(tmp_path: Path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _by_id(run_preflight(plain, offline=True))["project"].status == "warn"
    empty = tmp_path / "empty"
    empty.mkdir()
    subprocess.run(["git", "init", "-b", "main"], cwd=empty, check=True, capture_output=True)
    row = _by_id(run_preflight(empty, offline=True))["project"]
    assert row.status == "warn" and "коммит" in row.detail


@pytest.mark.parametrize(
    ("free_mb", "status", "blocking"),
    [(50, "fail", True), (500, "fail", True), (700, "warn", False), (5000, "ok", False)],
)
def test_disk_thresholds(tmp_path: Path, monkeypatch, free_mb, status, blocking):
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(preflight.shutil, "disk_usage", lambda p: usage(10**12, 0, free_mb * 1024 * 1024))
    row = _by_id(run_preflight(tmp_path, offline=True))["disk"]
    if free_mb == 500:  # between the two limits: warning, not failure
        assert row.status == "warn"
        return
    assert (row.status, row.blocking) == (status, blocking)


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs a posix user who cannot write")
def test_read_only_project_blocks(tmp_path: Path):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        row = _by_id(run_preflight(locked, offline=True))["writable"]
    finally:
        locked.chmod(0o700)
    assert row.status == "fail" and row.blocking


def test_corrupted_python_wasm_is_caught_by_the_pinned_digest(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HARNESS_WASI_DIR", str(_fake_assets(tmp_path)))
    monkeypatch.setattr(preflight, "detect_runtime", lambda: "")
    row = _by_id(run_preflight(tmp_path, offline=True))["integrity"]
    assert row.status == "fail" and row.blocking and "python.wasm" in row.detail


def test_corruption_is_not_blocking_when_docker_can_take_over(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HARNESS_WASI_DIR", str(_fake_assets(tmp_path)))
    monkeypatch.setattr(preflight, "detect_runtime", lambda: "docker")
    row = _by_id(run_preflight(tmp_path, offline=True))["integrity"]
    assert row.status == "fail" and not row.blocking


def test_manifest_detects_changed_and_missing_files(tmp_path: Path):
    assets = _fake_assets(tmp_path)
    (assets / "site" / "mod.py").write_text("x = 2\n")
    checked, problems = verify_assets(assets)
    assert any("mod.py" in p and "не совпала" in p for p in problems)
    (assets / "site" / "mod.py").unlink()
    assert any("mod.py" in p and "отсутствует" in p for p in verify_assets(assets)[1])
    (assets / "manifest.json").write_text("{broken")
    assert "manifest.json повреждён" in verify_assets(assets)[1]


def test_real_assets_pass_when_present():
    assets = preflight.find_assets()
    if assets is None:
        pytest.skip("sandbox assets not fetched")
    checked, problems = verify_assets(assets)
    assert problems == [] and checked > 100


def test_no_isolation_at_all_blocks(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("harness.sandbox.runner.detect_runtime", lambda: "")
    monkeypatch.setattr("harness.sandbox.wasi.wasi_available", lambda: False)
    row = _by_id(run_preflight(tmp_path, offline=True))["sandbox"]
    assert row.status == "fail" and row.blocking


def test_no_internet_warns_and_never_blocks(tmp_path: Path):
    rows = run_preflight(_repo(tmp_path / "p"), probe=_offline)
    internet = _by_id(rows)["internet"]
    assert internet.status == "warn" and "ConnectError" in internet.detail and "прокси" in internet.hint
    assert summarize(rows)["ok"]


def test_offline_flag_skips_every_probe(tmp_path: Path):
    def boom(url, timeout_s):
        raise AssertionError("network must not be touched")

    ids = _by_id(run_preflight(tmp_path, offline=True, probe=boom))
    assert "internet" not in ids and "clock" not in ids


def test_clock_skew_is_reported(tmp_path: Path):
    late = lambda url, t: Probe(url, 200, "", formatdate(time.time() - 3600, usegmt=True), 5)
    row = _by_id(run_preflight(tmp_path, probe=late))["clock"]
    assert row.status == "warn" and "TLS" in row.hint


def test_provider_reachability_uses_http_answers_not_just_200(tmp_path: Path):
    (tmp_path / "config.yaml").write_text(
        "providers:\n"
        "  - {name: up, base_url: 'https://up.example', protocol_type: openai, api_key: k}\n"
        "  - {name: down, base_url: 'https://down.example', protocol_type: openai, api_key: k}\n"
        "cloud: {url: 'https://cloud.example'}\n"
    )

    def probe(url, t):
        if "down" in url:
            return Probe(url, None, "ConnectTimeout", "", 4000)
        return Probe(url, 401 if "up" in url else 200, "", formatdate(usegmt=True), 20)

    ids = _by_id(run_preflight(tmp_path, probe=probe))
    assert ids["provider:up"].status == "ok"  # 401 on an api root still proves the host is there
    assert ids["provider:down"].status == "warn"
    assert ids["cloud"].status == "ok" and ids["cloud"].data["url"] == "https://cloud.example"


def test_server_errors_do_not_count_as_reachable():
    assert not Probe("u", 503).reachable and Probe("u", 404).reachable and not Probe("u", None, "x").reachable


def test_broken_config_is_reported_not_raised(tmp_path: Path):
    (tmp_path / "config.yaml").write_text("providers: [this is not valid")
    row = _by_id(run_preflight(tmp_path, offline=True))["config"]
    assert row.status == "fail" and not row.blocking


def test_cli_json_report_and_exit_code(tmp_path: Path, capsys, monkeypatch):
    repo = _repo(tmp_path / "p")
    assert main(["preflight", "--root", str(repo), "--offline", "--json"]) == 0
    report = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert report["ok"] is True and {"blocking", "failures", "warnings", "checks"} <= set(report)
    assert all({"id", "title", "status", "detail", "hint", "blocking"} <= set(c) for c in report["checks"])

    monkeypatch.setattr(preflight.shutil, "which", lambda name: None)
    assert main(["preflight", "--root", str(repo), "--offline", "--json"]) == 1
    blocked = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert blocked["ok"] is False and "git" in blocked["blocking"]


def test_system_scope_ignores_the_project_folder(tmp_path: Path):
    # before a project exists the cwd of a packaged app is meaningless, those rows must not appear
    ids = _by_id(run_preflight(tmp_path / "does-not-exist", offline=True, scope="system"))
    assert {"platform", "git", "disk", "integrity", "sandbox"} <= set(ids)
    assert not ({"project", "writable", "config"} & set(ids))
    assert ids["disk"].status in ("ok", "warn", "fail")
