"""config engine, yaml + env + pydantic validation in one place."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

# {env:FOO} in yaml means "grab FOO from the environment"
_ENV_PATTERN = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


def _expand_env(value: str) -> str:
    # unknown vars become empty string so we fail loudly later, not here
    def _repl(match: re.Match[str]) -> str:
        return os.environ.get(match.group(1), "")

    return _ENV_PATTERN.sub(_repl, value)


def _expand_env_in_obj(obj: object) -> object:
    # walk the whole parsed yaml tree and expand strings only
    if isinstance(obj, str):
        return _expand_env(obj)
    if isinstance(obj, list):
        return [_expand_env_in_obj(item) for item in obj]
    if isinstance(obj, dict):
        return {key: _expand_env_in_obj(val) for key, val in obj.items()}
    return obj


class ProviderConfig(BaseModel):
    # one provider is one backend, keep credentials out of git
    name: str = Field(min_length=1)
    base_url: str = Field(min_length=4)
    protocol_type: Literal["openai", "anthropic", "ollama"]
    api_key: str = ""
    max_concurrency: int = Field(default=3, gt=0, le=32)
    is_active: bool = True

    @field_validator("base_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        # trailing slashes cause double // in urls, just drop them
        return value.rstrip("/")


class ProjectConfig(BaseModel):
    # minimal project identity for now, more fields later
    name: str = "demo"
    root_path: str = "."
    default_branch: str = "main"


class ConcurrencyConfig(BaseModel):
    # global cap so we do not drown the api in parallel calls
    default_limit: int = Field(default=3, gt=0, le=32)


class DatabaseConfig(BaseModel):
    # sqlite path is relative to project root by default
    path: str = ".harness/harness.db"


class SandboxConfig(BaseModel):
    # auto requires Docker/Podman; local is an explicit development-only choice
    backend: Literal["auto", "docker", "local", "vm"] = "auto"
    image: str = "python:3.12-slim"
    network: str = "none"
    worktrees_dir: str = ".harness/worktrees"


class McpConfig(BaseModel):
    # sidecar commands, empty means builtin only with graceful fallback
    graphify_command: list[str] = Field(default_factory=list)
    gost_command: list[str] = Field(default_factory=list)
    ida_command: list[str] = Field(default_factory=list)


class HarnessConfig(BaseModel):
    # this is the whole validated config, pass me around, not dicts
    project: ProjectConfig = ProjectConfig()
    providers: list[ProviderConfig] = Field(default_factory=list)
    concurrency: ConcurrencyConfig = ConcurrencyConfig()
    database: DatabaseConfig = DatabaseConfig()
    sandbox: SandboxConfig = SandboxConfig()
    mcp: McpConfig = McpConfig()

    def active_providers(self) -> list[ProviderConfig]:
        # only talk to providers the user switched on
        return [p for p in self.providers if p.is_active]


def load_config(path: str | Path) -> HarnessConfig:
    # read yaml, expand env placeholders, then validate strictly
    raw = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(raw) or {}
    data = _expand_env_in_obj(data)
    return HarnessConfig.model_validate(data)


def default_config_path(root: str | Path = ".") -> Path:
    # conventional location, easy to find in docs and cli
    return Path(root) / "config.yaml"
