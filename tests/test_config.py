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
