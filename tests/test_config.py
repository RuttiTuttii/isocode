"""config tests, no network, just yaml + env expansion."""

import os
from pathlib import Path

from harness.config import HarnessConfig, load_config


def test_load_example(tmp_path: Path):
    # copy the shipped example so the test tracks real defaults
    example = Path("config.example.yaml")
    assert example.is_file()
    config = load_config(example)
    assert config.concurrency.default_limit >= 1
    assert any(p.protocol_type == "ollama" for p in config.providers)


def test_env_expansion(tmp_path: Path):
    # {env:FOO} should resolve from the process env
    os.environ["HARNESS_TEST_KEY"] = "sekret-123"
    cfg_file = tmp_path / "c.yaml"
    cfg_file.write_text(
        'providers:\n- {name: x, base_url: http://localhost:1, protocol_type: openai, api_key: "{env:HARNESS_TEST_KEY}"}\n',
        encoding="utf-8",
    )
    config = load_config(cfg_file)
    assert config.providers[0].api_key == "sekret-123"


def test_active_filter():
    # inactive providers are skipped by the gateway
    config = HarnessConfig.model_validate(
        {
            "providers": [
                {"name": "a", "base_url": "http://x", "protocol_type": "openai", "is_active": True},
                {"name": "b", "base_url": "http://x", "protocol_type": "openai", "is_active": False},
            ]
        }
    )
    assert [p.name for p in config.active_providers()] == ["a"]


def test_provider_add_keeps_key_out_of_yaml_and_argv(tmp_path, monkeypatch, capsys):
    # the key rides stdin into an owner-only file; config.yaml only holds the {env:} placeholder
    import io
    import json
    import os
    import stat

    from harness.cli import main
    from harness.config import load_config

    monkeypatch.delenv("DEMO_API_KEY", raising=False)
    monkeypatch.setattr("sys.stdin", io.StringIO("sk-test-123456\n"))
    code = main(["provider", "add", "--root", str(tmp_path), "--name", "demo", "--base-url", "https://h.example",
                 "--model", "m-1", "--key-stdin", "--json"])
    assert code == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["ok"] is True and out["key_saved"] is True and "sk-test" not in json.dumps(out)
    yaml_text = (tmp_path / "config.yaml").read_text()
    assert "sk-test" not in yaml_text and "{env:DEMO_API_KEY}" in yaml_text
    secrets = tmp_path / ".harness" / "secrets.env"
    if os.name != "nt":  # windows has no posix modes, the file inherits the user profile's ACL
        assert stat.S_IMODE(os.stat(secrets).st_mode) == 0o600
    config = load_config(tmp_path / "config.yaml")
    assert config.providers[0].api_key == "sk-test-123456"
    assert config.providers[0].default_model == "m-1"

    # listing reports that a key exists, never the key
    assert main(["provider", "list", "--root", str(tmp_path), "--json"]) == 0
    listed = capsys.readouterr().out
    assert "sk-test" not in listed and json.loads(listed.strip().splitlines()[-1])["providers"][0]["has_key"] is True


def test_real_env_beats_secrets_file_and_model_default(tmp_path, monkeypatch):
    from harness.config import load_config, resolve_model, write_secret

    (tmp_path / "config.yaml").write_text(
        "providers:\n  - {name: p, base_url: 'https://h.example', protocol_type: openai, api_key: '{env:P_KEY}', default_model: dm}\n"
    )
    write_secret(tmp_path, "P_KEY", "from-file")
    assert load_config(tmp_path / "config.yaml").providers[0].api_key == "from-file"
    monkeypatch.setenv("P_KEY", "from-env")
    config = load_config(tmp_path / "config.yaml")
    assert config.providers[0].api_key == "from-env"
    assert resolve_model(config, "p", "default") == "dm"
    assert resolve_model(config, "p", "explicit") == "explicit"
    assert resolve_model(config, "other", "default") == "default"


def test_write_default_config_sets_default_cloud_url(tmp_path):
    from harness import gitprovision
    from harness.cli import write_default_config
    from harness.config import load_config

    path = write_default_config(tmp_path / "config.yaml")
    assert load_config(path).cloud.url == gitprovision.DEFAULT_SERVICE_URL
