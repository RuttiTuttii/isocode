"""config engine, yaml + env + pydantic validation in one place."""

from __future__ import annotations

import os
import math
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator

# {env:FOO} in yaml means "grab FOO from the environment"
_ENV_PATTERN = re.compile(r"\{env:([A-Za-z_][A-Za-z0-9_]*)\}")


SECRETS_FILE = ".harness/secrets.env"


def secrets_path(root: str | Path) -> Path:
    # keys the desktop app saved live here, next to the db, gitignored with the rest of .harness/
    return Path(root) / SECRETS_FILE


def read_secrets(root: str | Path) -> dict[str, str]:
    # plain KEY=value lines, comments and blanks ignored, a missing file is just "no secrets"
    path = secrets_path(root)
    found: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return found
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip()
    return found


def write_secret(root: str | Path, name: str, value: str) -> Path:
    # owner-only file, replaces an existing entry of the same name
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise ValueError(f"bad secret name: {name!r}")
    if "\n" in value or "\r" in value:
        raise ValueError("secret must be a single line")
    path = secrets_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    entries = read_secrets(root)
    entries[name] = value
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("# written by harness, owner-only, never commit\n")
        for key, val in entries.items():
            handle.write(f"{key}={val}\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return path


def _expand_env(value: str, extra: dict[str, str] | None = None) -> str:
    # real environment wins over the secrets file; unknown vars become "" so we fail loudly later, not here
    def _repl(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in os.environ:
            return os.environ[name]
        return (extra or {}).get(name, "")

    return _ENV_PATTERN.sub(_repl, value)


def _expand_env_in_obj(obj: object, extra: dict[str, str] | None = None) -> object:
    # walk the whole parsed yaml tree and expand strings only
    if isinstance(obj, str):
        return _expand_env(obj, extra)
    if isinstance(obj, list):
        return [_expand_env_in_obj(item, extra) for item in obj]
    if isinstance(obj, dict):
        return {key: _expand_env_in_obj(val, extra) for key, val in obj.items()}
    return obj


class ProviderConfig(BaseModel):
    # one provider is one backend, keep credentials out of git
    name: str = Field(min_length=1)
    base_url: str = Field(min_length=4)
    # chatgpt: responses adapter with the token of the chatgpt sign-in, no api_key is stored
    protocol_type: Literal["openai", "anthropic", "ollama", "openai-responses", "chatgpt"]
    api_key: str = ""
    max_concurrency: int = Field(default=3, gt=0, le=32)
    is_active: bool = True
    # model used when a command is run with the placeholder --model default
    default_model: str = ""
    # name of the provider that takes over when this one is down, out of quota or unreachable; empty means no fallback
    fallback: str = ""
    # tokens the model can read at once, 0 means unknown and the chat falls back to 128000; --context-window overrides it
    context_window: int = Field(default=0, ge=0)
    # optional local cost coefficients per model ("deepseek-v4.1-flash": 0.19) for local token accounting
    model_multipliers: dict[str, float] = Field(default_factory=dict)

    @field_validator("base_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        # trailing slashes cause double // in urls, just drop them
        return value.rstrip("/")

    @field_validator("model_multipliers")
    @classmethod
    def _check_multipliers(cls, value: dict[str, float]) -> dict[str, float]:
        # keep only finite positive weights within reasonable bounds
        cleaned: dict[str, float] = {}
        for name, weight in value.items():
            key = name.strip()
            if not key or isinstance(weight, bool) or not math.isfinite(weight) or not (0 < weight <= 100):
                raise ValueError(f"bad model multiplier for {name!r}: {weight!r}")
            cleaned[key] = float(weight)
        return cleaned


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
    backend: Literal["auto", "docker", "wasi", "local", "vm"] = "auto"
    image: str = "isocode/sandbox:0.1"
    # where `harness sandbox image pull` fetches manifest.json from; empty means build or load the image yourself
    image_url: str = ""
    # optional trust anchor: pin the tarball digest instead of trusting the manifest host
    image_sha256: str = ""
    network: str = "none"
    worktrees_dir: str = ".harness/worktrees"
    # resource caps of one sandbox. cpus: docker --cpus, vm vcpus (rounded up); the built-in sandbox is one thread.
    # memory_mb: docker --memory without extra swap, vm guest ram, built-in sandbox heap. pids: docker --pids-limit
    cpus: float = Field(default=2.0, gt=0, le=64)
    memory_mb: int = Field(default=1024, ge=128, le=262144)
    pids: int = Field(default=256, ge=16, le=65536)
    # pip install in the built-in sandbox: the host fetches pure-python wheels from PyPI, the sandbox stays offline
    wasi_pip: bool = True


class CloudConfig(BaseModel):
    # the IsoCode service for guest quota and accounts; empty means "not configured", self-hosted needs none of it
    url: str = ""


class McpConfig(BaseModel):
    # sidecar commands, empty means builtin only with graceful fallback
    graphify_command: list[str] = Field(default_factory=list)
    gost_command: list[str] = Field(default_factory=list)
    ida_command: list[str] = Field(default_factory=list)


class AgentsConfig(BaseModel):
    # sub-agents of one chat that run at once, the rest wait in a queue (harness chat --max-agents overrides)
    max_parallel: int = Field(default=3, ge=1, le=16)


class ChatConfig(BaseModel):
    # code mode: the model writes one python script per step instead of one tool call (harness chat --code-mode overrides)
    code_mode: bool = False
    # wall-clock limit of one script, the process is killed after it
    code_mode_timeout_s: float = Field(default=120.0, gt=0, le=3600)
    # tool calls one script may make, the next ones fail inside the script
    code_mode_max_calls: int = Field(default=200, ge=1, le=10_000)


class HarnessConfig(BaseModel):
    # this is the whole validated config, pass me around, not dicts
    project: ProjectConfig = ProjectConfig()
    providers: list[ProviderConfig] = Field(default_factory=list)
    concurrency: ConcurrencyConfig = ConcurrencyConfig()
    agents: AgentsConfig = AgentsConfig()
    chat: ChatConfig = ChatConfig()
    database: DatabaseConfig = DatabaseConfig()
    sandbox: SandboxConfig = SandboxConfig()
    mcp: McpConfig = McpConfig()
    cloud: CloudConfig = CloudConfig()

    def active_providers(self) -> list[ProviderConfig]:
        # only talk to providers the user switched on
        return [p for p in self.providers if p.is_active]


def resolve_model(config: HarnessConfig, provider_name: str, requested: str = "default") -> str:
    # an explicit --model wins; the placeholder falls back to the provider's saved default model
    if requested and requested != "default":
        return requested
    for provider in config.providers:
        if provider.name == provider_name and provider.default_model:
            return provider.default_model
    return requested or "default"


def resolve_multiplier(multipliers: dict[str, float], model: str, fallback: float = 1.0) -> float:
    # exact model id first, then "<model>-" prefix match, otherwise fallback
    if model in multipliers:
        return multipliers[model]
    for prefix in sorted(multipliers):
        if model.startswith(prefix + "-"):
            return multipliers[prefix]
    return fallback


def load_config(path: str | Path) -> HarnessConfig:
    # read yaml, expand env placeholders, then validate strictly
    raw = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(raw) or {}
    # config.yaml sits in the project root, the secrets file in its .harness/
    data = _expand_env_in_obj(data, read_secrets(Path(path).resolve().parent))
    return HarnessConfig.model_validate(data)


def default_config_path(root: str | Path = ".") -> Path:
    # conventional location, easy to find in docs and cli
    return Path(root) / "config.yaml"
