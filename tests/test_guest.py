"""harness guest login/status against the real gateway code running locally."""

from __future__ import annotations

import json
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import isocode_cloud as cloud  # noqa: E402

from harness import guest  # noqa: E402
from harness.cli import main  # noqa: E402
from harness.config import load_config, read_secrets  # noqa: E402


@pytest.fixture()
def service(tmp_path):
    settings = cloud.Settings(db_path=str(tmp_path / "c.db"), models=("m-one", "m-two"), open_signup=True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), cloud.make_handler(cloud.Gateway(settings, cloud.Store(settings.db_path))))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


@pytest.fixture()
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))
    root = tmp_path / "proj"
    root.mkdir()
    assert main(["init", "--root", str(root)]) == 0
    return root


def test_device_id_is_stable_and_valid(tmp_path):
    first = guest.device_id(tmp_path)
    assert first == guest.device_id(tmp_path) and 16 <= len(first) <= 64


def test_login_saves_token_provider_and_is_repeatable(service, project, capsys):
    assert main(["guest", "login", "--root", str(project), "--url", service, "--json"]) == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["ok"] is True and out["model"] == "m-one" and out["quota"]["state"] == "ok"
    token = read_secrets(project)[guest.TOKEN_ENV]
    assert token.startswith("isc_")
    config = load_config(project / "config.yaml")
    mine = [p for p in config.providers if p.name == "isocode"][0]
    assert mine.is_active and mine.api_key == token and mine.default_model == "m-one"
    assert all(not p.is_active for p in config.providers if p.name != "isocode")
    assert token not in (project / "config.yaml").read_text()  # the yaml keeps the placeholder, never the token
    assert main(["guest", "login", "--root", str(project), "--url", service]) == 0
    assert read_secrets(project)[guest.TOKEN_ENV] == token  # same machine, same token


def test_login_with_fallback_keeps_the_other_provider_active(service, project):
    assert main(["provider", "add", "--root", str(project), "--name", "own", "--base-url", "http://own.test", "--model", "x"]) == 0
    assert main(["guest", "login", "--root", str(project), "--url", service, "--fallback", "own"]) == 0
    providers = {p.name: p for p in load_config(project / "config.yaml").providers}
    assert providers["isocode"].fallback == "own" and providers["own"].is_active


def test_status_reports_quota(service, project, capsys):
    main(["guest", "login", "--root", str(project), "--url", service])
    capsys.readouterr()
    assert main(["guest", "status", "--root", str(project), "--url", service, "--json"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["quota"]["state"] == "ok"


def test_unreachable_service_fails_cleanly(project, capsys):
    assert main(["guest", "login", "--root", str(project), "--url", "http://127.0.0.1:9", "--json"]) == 1
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["reason"] == "unreachable"


def test_blank_cloud_url_in_config_falls_back_to_default(project, capsys, monkeypatch):
    # a config written without cloud.url must not switch the guest off
    config = project / "config.yaml"
    config.write_text(config.read_text().replace('url: "https://moscow.fragmentzal.store/isocode/api"', 'url: ""'))
    monkeypatch.setattr("harness.gitprovision.DEFAULT_SERVICE_URL", "http://127.0.0.1:9")
    assert main(["guest", "login", "--root", str(project), "--json"]) == 1
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["reason"] == "unreachable"


def test_first_run_without_config_uses_default_service_url(tmp_path, monkeypatch, capsys):
    # fresh user_root has no config.yaml yet; guest login must not fail with no_service before hitting the gateway
    monkeypatch.setenv("HARNESS_HOME", str(tmp_path / "home"))
    empty_root = tmp_path / "user"
    empty_root.mkdir()
    monkeypatch.setattr("harness.gitprovision.DEFAULT_SERVICE_URL", "http://127.0.0.1:9")
    assert main(["guest", "login", "--root", str(empty_root), "--json"]) == 1
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["reason"] == "unreachable"
