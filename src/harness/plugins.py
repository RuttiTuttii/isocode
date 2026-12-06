"""plugins and marketplaces in the Claude Code and Codex layouts: install copies files, it never runs them.

The manifest locations and marketplace source kinds follow openai/codex codex-rs/core-plugins
(Apache-2.0, see THIRD_PARTY_NOTICES.md); no code was copied.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness.skills import SkillRoot, claude_home

# names end up in paths and in mcp server names, so they stay boring
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REPO = re.compile(r"^[A-Za-z0-9][\w.-]*/[\w.-]+$")
_URL = re.compile(r"^(?:https?|ssh|git|file)://|^git@")
_URL_USERINFO = re.compile(r"(://)[^/@\s]+@")
_ROOT_VAR = re.compile(r"\$\{(?:CLAUDE_PLUGIN_ROOT|PLUGIN_ROOT)\}")
MARKETPLACE_FILES = (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json")
PLUGIN_FILES = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json")
GIT_TIMEOUT_S = 300
MAX_MANIFEST_BYTES = 2_000_000
MCP_NAME_MAX = 40


class PluginError(ValueError):
    pass


# paths and state

def plugins_dir() -> Path:
    from harness.gitprovision import harness_home

    return harness_home() / "plugins"


def _marketplaces_dir() -> Path:
    return plugins_dir() / "marketplaces"


def _cache_dir() -> Path:
    return plugins_dir() / "cache"


def _known_path() -> Path:
    return plugins_dir() / "known_marketplaces.json"


def _installed_path() -> Path:
    return plugins_dir() / "installed_plugins.json"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, data: Any) -> None:
    # write next to the target and rename, so a crash never leaves half a file
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _known() -> dict[str, dict[str, Any]]:
    data = _read_json(_known_path(), {})
    return data if isinstance(data, dict) else {}


def _installed() -> dict[str, dict[str, Any]]:
    data = _read_json(_installed_path(), {})
    plugins = data.get("plugins") if isinstance(data, dict) else None
    return plugins if isinstance(plugins, dict) else {}


def _save_installed(plugins: dict[str, dict[str, Any]]) -> None:
    _write_json(_installed_path(), {"version": 1, "plugins": plugins})


def _check_name(value: str, what: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value) or value in (".", ".."):
        raise PluginError(f"bad {what} {str(value)[:80]!r}: letters, digits, dot, dash and underscore, at most 64")
    return value


def _rmtree(path: Path) -> None:
    # read-only files in .git objects block removal on Windows
    def _fix(func, target, _exc) -> None:
        os.chmod(target, stat.S_IWRITE)
        func(target)

    if path.is_symlink():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path, onerror=_fix)


def _under(root: Path, path: Path) -> bool:
    root_r, path_r = root.resolve(), path.resolve()
    return root_r == path_r or root_r in path_r.parents


def resolve_inside(root: Path, rel: str) -> Path:
    # a path from a manifest must stay inside the plugin folder, links included
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or "\0" in rel:
        raise PluginError(f"path {str(rel)[:80]!r} is not a relative path")
    target = root / rel
    if not _under(root, target):
        raise PluginError(f"path {rel!r} escapes the plugin folder")
    return target


def check_tree(root: Path) -> None:
    # every symlink must resolve inside the tree: a plugin must not point at the person's files
    root_r = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            if p.is_symlink() and not _under(root_r, p):
                raise PluginError(f"symlink escapes the plugin folder: {p.relative_to(root).as_posix()}")


def _copy_tree(src: Path, dst: Path) -> None:
    check_tree(src)
    shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns(".git"))


# git, with hooks off and no prompts

def _scrub(text: str) -> str:
    return _URL_USERINFO.sub(r"\1", text)


def _git(args: list[str], cwd: Path | None = None) -> str:
    cmd = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "protocol.ext.allow=never", "-c", "core.fsmonitor=false", *args]
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": "file:git:http:https:ssh"}
    try:
        out = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=GIT_TIMEOUT_S, check=False)
    except FileNotFoundError as exc:
        raise PluginError("git is not installed") from exc
    except subprocess.TimeoutExpired as exc:
        raise PluginError(f"git {args[0]} timed out after {GIT_TIMEOUT_S}s") from exc
    if out.returncode != 0:
        tail = _scrub((out.stderr or out.stdout).strip().splitlines()[-1] if (out.stderr or out.stdout).strip() else "")
        raise PluginError(f"git {args[0]} failed: {tail}")
    return out.stdout.strip()


def _clone(url: str, dest: Path, ref: str = "", sha: str = "") -> str:
    # shallow clone of a branch or tag, or of one commit; returns the commit that was checked out
    if url.startswith("-") or ref.startswith("-") or sha.startswith("-"):
        raise PluginError("refusing an argument that looks like a git option")
    if sha:
        dest.mkdir(parents=True)
        _git(["init", "-q", str(dest)])
        try:
            _git(["-C", str(dest), "fetch", "-q", "--depth", "1", "--", url, sha])
            _git(["-C", str(dest), "checkout", "-q", "FETCH_HEAD"])
        except PluginError:
            # a server that does not serve a bare sha: take the history and check the commit out
            _rmtree(dest)
            _git(["clone", "-q", "--no-checkout", "--", url, str(dest)])
            _git(["-C", str(dest), "checkout", "-q", sha])
        head = _git(["-C", str(dest), "rev-parse", "HEAD"])
        if not head.startswith(sha.lower()):
            raise PluginError(f"checked out {head[:12]}, expected {sha[:12]}")
        return head
    args = ["clone", "-q", "--depth", "1"] + (["--branch", ref] if ref else []) + ["--", url, str(dest)]
    _git(args)
    return _git(["-C", str(dest), "rev-parse", "HEAD"])


def _head(path: Path) -> str:
    if not (path / ".git").exists():
        return ""
    try:
        return _git(["-C", str(path), "rev-parse", "HEAD"])
    except PluginError:
        return ""


# marketplace sources and manifests

def parse_marketplace_source(text: str) -> dict[str, str]:
    # owner/repo, a git url (optionally url#ref) or a local folder
    text = text.strip()
    if not text:
        raise PluginError("empty marketplace source")
    path = Path(text).expanduser()
    if text.startswith(("./", "../", "/", "~")) or path.exists():
        if not path.is_dir():
            raise PluginError(f"{text}: not a folder")
        return {"source": "directory", "path": str(path.resolve())}
    base, _, ref = text.partition("#")
    if _URL.match(base):
        return {"source": "git", "url": base, **({"ref": ref} if ref else {})}
    if _REPO.match(base):
        return {"source": "github", "repo": base, **({"ref": ref} if ref else {})}
    raise PluginError(f"cannot read {text!r} as owner/repo, a git url or a folder")


def _source_url(source: dict[str, Any]) -> str:
    if source.get("source") == "github":
        repo = str(source.get("repo", ""))
        if not _REPO.match(repo):
            raise PluginError(f"bad github repo {repo[:80]!r}")
        return f"https://github.com/{repo}.git"
    url = str(source.get("url", ""))
    if not _URL.match(url):
        raise PluginError("bad git url: only https, ssh, git, file and scp-style urls are accepted")
    return url


def _source_label(source: dict[str, Any]) -> str:
    kind = source.get("source")
    label = source.get("repo") if kind == "github" else source.get("path") if kind == "directory" else _scrub(str(source.get("url", "")))
    return f"{label}#{source['ref']}" if source.get("ref") else str(label)


def _read_manifest_file(root: Path, candidates: tuple[str, ...]) -> tuple[dict[str, Any], str] | None:
    for rel in candidates:
        path = root / rel
        if not path.is_file():
            continue
        if not _under(root, path):
            raise PluginError(f"{rel} points outside {root.name}")
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            raise PluginError(f"{rel} is over {MAX_MANIFEST_BYTES} bytes")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise PluginError(f"{rel} is not valid json: {exc}") from exc
        if not isinstance(data, dict):
            raise PluginError(f"{rel} must be a json object")
        return data, rel
    return None


def read_marketplace(location: Path) -> dict[str, Any]:
    found = _read_manifest_file(location, MARKETPLACE_FILES)
    if found is None:
        raise PluginError(f"no marketplace manifest in {location.name}: expected {' or '.join(MARKETPLACE_FILES)}")
    data, rel = found
    name = _check_name(data.get("name", ""), "marketplace name")
    plugins = [p for p in data.get("plugins", []) if isinstance(p, dict) and isinstance(p.get("name"), str)
               and _NAME.match(p["name"])] if isinstance(data.get("plugins"), list) else []
    return {"name": name, "description": str(data.get("description", "")), "file": rel, "plugins": plugins}


def classify_plugin_source(source: Any) -> dict[str, Any]:
    # what an entry of the marketplace points at, and whether this version can install it
    if isinstance(source, str):
        if source == "." or source.startswith("./"):
            return {"kind": "path", "supported": True, "path": source}
        return {"kind": "unknown", "supported": False, "reason": f"unsupported source {source[:60]!r}"}
    if not isinstance(source, dict):
        return {"kind": "unknown", "supported": False, "reason": "unsupported source shape"}
    kind = str(source.get("source", ""))
    if kind == "local" and isinstance(source.get("path"), str):
        return {"kind": "path", "supported": True, "path": source["path"]}
    if kind == "github" and isinstance(source.get("repo"), str):
        return {"kind": "github", "supported": True}
    if kind in ("url", "git") and isinstance(source.get("url"), str):
        return {"kind": "git", "supported": True}
    if kind == "git-subdir" and isinstance(source.get("url"), str) and isinstance(source.get("path"), str):
        return {"kind": "git-subdir", "supported": True}
    return {"kind": kind or "unknown", "supported": False, "reason": f"unsupported source type {kind or 'unknown'!r} (npm and others are not installed)"}


def marketplace_add(text: str) -> dict[str, Any]:
    source = parse_marketplace_source(text)
    return _register_marketplace(source)


def _fetch_marketplace(source: dict[str, Any], tmp: Path) -> str:
    return _clone(_source_url(source), tmp, str(source.get("ref", "")))


def _register_marketplace(source: dict[str, Any]) -> dict[str, Any]:
    known = _known()
    if source["source"] == "directory":
        location = Path(source["path"])
        manifest = read_marketplace(location)
        commit = _head(location)
    else:
        mdir = _marketplaces_dir()
        mdir.mkdir(parents=True, exist_ok=True)
        tmp = mdir / f".tmp-{uuid.uuid4().hex[:8]}"
        try:
            commit = _fetch_marketplace(source, tmp)
            manifest = read_marketplace(tmp)
            name = manifest["name"]
            if name in known and known[name].get("source") != source:
                raise PluginError(f"marketplace {name} is already registered from {_source_label(known[name].get('source', {}))}, remove it first")
            location = mdir / name
            _rmtree(location)
            os.replace(tmp, location)
        finally:
            _rmtree(tmp)
    name = manifest["name"]
    if source["source"] == "directory" and name in known and known[name].get("source") != source:
        raise PluginError(f"marketplace {name} is already registered from {_source_label(known[name].get('source', {}))}, remove it first")
    known[name] = {"source": source, "installLocation": str(location), "lastUpdated": _now(), "commit": commit}
    _write_json(_known_path(), known)
    return _marketplace_row(name, known[name])


def _marketplace_row(name: str, entry: dict[str, Any]) -> dict[str, Any]:
    row: dict[str, Any] = {"name": name, "source": _source_label(entry.get("source", {})), "kind": entry.get("source", {}).get("source", ""),
                           "path": entry.get("installLocation", ""), "updated": entry.get("lastUpdated", ""),
                           "commit": entry.get("commit", ""), "plugins": 0, "error": ""}
    try:
        manifest = read_marketplace(Path(entry["installLocation"]))
        row["plugins"], row["description"] = len(manifest["plugins"]), manifest["description"]
    except (PluginError, KeyError, OSError) as exc:
        row["error"] = str(exc)
    return row


def marketplace_list() -> list[dict[str, Any]]:
    return [_marketplace_row(n, e) for n, e in sorted(_known().items()) if isinstance(e, dict)]


def marketplace_update(name: str | None = None) -> list[dict[str, Any]]:
    known = _known()
    if name is not None and name not in known:
        raise PluginError(f"unknown marketplace {name}, known: {', '.join(sorted(known)) or 'none'}")
    rows: list[dict[str, Any]] = []
    for mname in [name] if name else sorted(known):
        entry = known[mname]
        source = entry.get("source", {})
        row = {"name": mname, "status": "updated", "error": "", "commit": entry.get("commit", "")}
        if source.get("source") == "directory":
            row["status"] = "local"
        else:
            try:
                before = entry.get("commit", "")
                new = _register_marketplace(source)
                row["commit"] = new["commit"]
                row["status"] = "unchanged" if new["commit"] == before and before else "updated"
            except PluginError as exc:
                row["status"], row["error"] = "error", str(exc)
        rows.append(row)
    return rows


def marketplace_remove(name: str) -> dict[str, Any]:
    known = _known()
    if name not in known:
        raise PluginError(f"unknown marketplace {name}, known: {', '.join(sorted(known)) or 'none'}")
    location = Path(known[name].get("installLocation", ""))
    # only our own clone is deleted, a registered local folder is never touched
    if known[name].get("source", {}).get("source") != "directory" and _marketplaces_dir().resolve() in location.resolve().parents:
        _rmtree(location)
    del known[name]
    _write_json(_known_path(), known)
    kept = [k for k in _installed() if k.endswith(f"@{name}")]
    return {"name": name, "installed_plugins": kept}


# plugin manifests and their parts

@dataclass
class PluginInfo:
    name: str
    root: Path
    version: str = ""
    description: str = ""
    author: str = ""
    skill_dirs: list[Path] = field(default_factory=list)
    command_files: list[Path] = field(default_factory=list)
    mcp_servers: dict[str, dict[str, Any]] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def read_plugin_manifest(root: Path) -> dict[str, Any]:
    found = _read_manifest_file(root, PLUGIN_FILES)
    return found[0] if found else {}


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def expand_plugin_root(value: Any, root: Path) -> Any:
    # the two spellings of the plugin folder variable, in every string of an entry
    if isinstance(value, str):
        return _ROOT_VAR.sub(lambda _m: str(root), value)
    if isinstance(value, list):
        return [expand_plugin_root(v, root) for v in value]
    if isinstance(value, dict):
        return {k: expand_plugin_root(v, root) for k, v in value.items()}
    return value


def _mcp_entries(data: Any) -> dict[str, dict[str, Any]]:
    # both shapes exist: {"mcpServers": {...}} and the flat {"name": {...}}
    if not isinstance(data, dict):
        return {}
    inner = data.get("mcpServers")
    servers = inner if isinstance(inner, dict) else data
    return {k: v for k, v in servers.items() if isinstance(k, str) and isinstance(v, dict)}


def inspect_plugin(root: Path, name: str) -> PluginInfo:
    manifest = read_plugin_manifest(root)
    author = manifest.get("author")
    info = PluginInfo(
        name=name, root=root, version=str(manifest.get("version", "") or ""), description=str(manifest.get("description", "") or ""),
        author=str(author.get("name", "")) if isinstance(author, dict) else str(author or ""))

    def inside(rel: str) -> Path | None:
        try:
            return resolve_inside(root, rel)
        except PluginError as exc:
            info.warnings.append(str(exc))
            return None

    # skills: the default folder plus custom paths from the manifest
    for rel in ["skills", *_as_list(manifest.get("skills"))]:
        path = inside(rel)
        if path is not None and path.is_dir() and path not in info.skill_dirs:
            info.skill_dirs.append(path)
    # commands: markdown files in commands/ or the listed folders and files
    for rel in ["commands", *_as_list(manifest.get("commands"))]:
        path = inside(rel)
        if path is None:
            continue
        files = sorted(path.glob("*.md")) if path.is_dir() else [path] if path.is_file() and path.suffix == ".md" else []
        info.command_files += [p for p in files if p not in info.command_files and _under(root, p)]
    # mcp servers: .mcp.json at the root and the manifest field (a path or inline entries)
    sources: list[Any] = []
    if (root / ".mcp.json").is_file() and _under(root, root / ".mcp.json"):
        sources.append(_read_json(root / ".mcp.json", {}))
    field_value = manifest.get("mcpServers")
    for item in field_value if isinstance(field_value, list) else [field_value]:
        if isinstance(item, str):
            path = inside(item)
            if path is not None and path.is_file():
                sources.append(_read_json(path, {}))
        elif isinstance(item, dict):
            sources.append(item)
    for data in sources:
        info.mcp_servers.update(_mcp_entries(data))
    # parts this version does not use
    agents = sorted((root / "agents").glob("*.md")) if (root / "agents").is_dir() else []
    has_hooks = bool(manifest.get("hooks")) or (root / "hooks").is_dir()
    info.unsupported = {"hooks": has_hooks, "agents": len(agents)}
    return info


# marketplace entries and installation

def _find_entry(marketplace: str, plugin: str) -> tuple[dict[str, Any], Path, dict[str, Any]]:
    known = _known()
    if marketplace not in known:
        raise PluginError(f"unknown marketplace {marketplace}, known: {', '.join(sorted(known)) or 'none'}")
    location = Path(known[marketplace]["installLocation"])
    manifest = read_marketplace(location)
    for entry in manifest["plugins"]:
        if entry["name"] == plugin:
            return entry, location, known[marketplace]
    raise PluginError(f"marketplace {marketplace} has no plugin {plugin}")


def _stage(entry: dict[str, Any], location: Path, tmp: Path) -> str:
    # copy or clone the plugin into tmp, return the commit when there is one; nothing runs
    info = classify_plugin_source(entry.get("source"))
    if not info["supported"]:
        raise PluginError(info["reason"])
    source = entry["source"]
    if info["kind"] == "path":
        src = resolve_inside(location, info["path"]) if info["path"] != "." else location
        if not src.is_dir():
            raise PluginError(f"plugin folder {info['path']} does not exist in the marketplace")
        _copy_tree(src, tmp)
        return _head(location)
    url = _source_url({"source": "github", "repo": source["repo"]} if info["kind"] == "github" else source)
    clone = tmp.with_name(tmp.name + "-clone")
    try:
        commit = _clone(url, clone, str(source.get("ref", "")), str(source.get("sha", "")))
        src = clone
        if info["kind"] == "git-subdir":
            src = resolve_inside(clone, source["path"])
            if not src.is_dir():
                raise PluginError(f"folder {source['path']} does not exist in the plugin repository")
        _copy_tree(src, tmp)
    finally:
        _rmtree(clone)
    return commit


def _dir_name(value: str) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "_", value)[:64].strip(".") or "0"
    return name


def _components(info: PluginInfo) -> dict[str, Any]:
    from harness.skills import discover

    names = [s.name for s in discover([SkillRoot(d, "plugin", "plugins", plugin=_namespace(info.name)) for d in info.skill_dirs], set())]
    return {"skills": names, "commands": [f"{_namespace(info.name)}:{_cmd_name(p)}" for p in info.command_files],
            "mcp_servers": sorted(info.mcp_servers), "unsupported": info.unsupported}


def install_plugin(spec: str, enable: bool = False) -> dict[str, Any]:
    plugin, sep, marketplace = spec.partition("@")
    if not sep:
        raise PluginError("expected PLUGIN@MARKETPLACE")
    _check_name(plugin, "plugin name")
    _check_name(marketplace, "marketplace name")
    entry, location, _ = _find_entry(marketplace, plugin)
    cache = _cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    tmp = cache / f".tmp-{uuid.uuid4().hex[:8]}"
    try:
        commit = _stage(entry, location, tmp)
        manifest = read_plugin_manifest(tmp)
        version = str(manifest.get("version") or entry.get("version") or commit[:12] or "local")
        dest = cache / marketplace / plugin / _dir_name(version)
        parent = dest.parent
        parent.mkdir(parents=True, exist_ok=True)
        if not _under(cache, dest):
            raise PluginError("install path escapes the cache folder")
        # replace every older copy: the one installed version is the one in installed_plugins.json
        for old in parent.iterdir():
            _rmtree(old)
        os.replace(tmp, dest)
    finally:
        _rmtree(tmp)
    plugins = _installed()
    key = f"{plugin}@{marketplace}"
    was_enabled = bool(plugins.get(key, {}).get("enabled"))
    plugins[key] = {"name": plugin, "marketplace": marketplace, "version": version, "commit": commit, "installPath": str(dest),
                    "installedAt": _now(), "enabled": enable or was_enabled}
    _save_installed(plugins)
    return plugin_row(key)


def _installed_entry(spec: str) -> dict[str, Any]:
    plugins = _installed()
    if spec not in plugins:
        raise PluginError(f"plugin {spec} is not installed, installed: {', '.join(sorted(plugins)) or 'none'}")
    return plugins[spec]


def uninstall_plugin(spec: str) -> dict[str, Any]:
    entry = _installed_entry(spec)
    path = Path(entry.get("installPath", ""))
    # only folders inside our cache are deleted
    if _cache_dir().resolve() in path.resolve().parents:
        _rmtree(path)
        # drop the empty plugin and marketplace folders left behind
        for parent in (path.parent, path.parent.parent):
            try:
                parent.rmdir()
            except OSError:
                break
    plugins = _installed()
    del plugins[spec]
    _save_installed(plugins)
    return {"plugin": spec}


def set_plugin_enabled(spec: str, enabled: bool) -> dict[str, Any]:
    _installed_entry(spec)
    plugins = _installed()
    plugins[spec]["enabled"] = enabled
    _save_installed(plugins)
    return plugin_row(spec)


def plugin_row(spec: str) -> dict[str, Any]:
    entry = _installed_entry(spec)
    root = Path(entry.get("installPath", ""))
    row: dict[str, Any] = {"plugin": spec, "name": entry.get("name", ""), "marketplace": entry.get("marketplace", ""),
                           "version": entry.get("version", ""), "commit": entry.get("commit", ""), "enabled": bool(entry.get("enabled")),
                           "path": str(root), "installed": True, "missing": not root.is_dir()}
    if not row["missing"]:
        info = inspect_plugin(root, row["name"])
        row.update(description=info.description, author=info.author, warnings=info.warnings, **_components(info))
    return row


def list_installed() -> list[dict[str, Any]]:
    return [plugin_row(k) for k in sorted(_installed())]


def list_available() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    installed = _installed()
    for mname, entry in sorted(_known().items()):
        try:
            manifest = read_marketplace(Path(entry["installLocation"]))
        except (PluginError, KeyError, OSError):
            continue
        for p in manifest["plugins"]:
            info = classify_plugin_source(p.get("source"))
            rows.append({"plugin": f"{p['name']}@{mname}", "name": p["name"], "marketplace": mname,
                         "description": str(p.get("description", "")), "version": str(p.get("version", "") or ""),
                         "source": info["kind"], "supported": info["supported"], "reason": info.get("reason", ""),
                         "installed": f"{p['name']}@{mname}" in installed})
    return rows


def show_plugin(spec: str) -> dict[str, Any]:
    if spec in _installed():
        row = plugin_row(spec)
        row["mcp_commands"] = {}
        if not row["missing"]:
            info = inspect_plugin(Path(row["path"]), row["name"])
            row["mcp_commands"] = {n: " ".join([str(e.get("command", e.get("url", "")))] + [str(a) for a in e.get("args", []) if isinstance(e.get("args"), list)])
                                   for n, e in info.mcp_servers.items()}
        return row
    plugin, sep, marketplace = spec.partition("@")
    if not sep:
        raise PluginError("expected PLUGIN@MARKETPLACE")
    entry, _, _ = _find_entry(marketplace, plugin)
    info = classify_plugin_source(entry.get("source"))
    return {"plugin": spec, "name": plugin, "marketplace": marketplace, "installed": False, "enabled": False,
            "description": str(entry.get("description", "")), "version": str(entry.get("version", "") or ""),
            "source": info["kind"], "supported": info["supported"], "reason": info.get("reason", "")}


# what enabled plugins give the rest of the harness

def _namespace(name: str) -> str:
    ns = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return ns if ns and ns[0].isalpha() else f"p{ns}"


def _cmd_name(path: Path) -> str:
    return re.sub(r"[^a-z0-9_-]+", "-", path.stem.lower()).strip("-")


def enabled_plugins() -> list[PluginInfo]:
    infos: list[PluginInfo] = []
    for key, entry in sorted(_installed().items()):
        root = Path(entry.get("installPath", ""))
        if not entry.get("enabled") or not root.is_dir() or _cache_dir().resolve() not in root.resolve().parents:
            continue
        try:
            infos.append(inspect_plugin(root, str(entry.get("name") or key.partition("@")[0])))
        except PluginError:
            continue
    return infos


def plugin_skill_roots() -> list[SkillRoot]:
    # skills of enabled plugins, named "plugin:skill"
    return [SkillRoot(d, "plugin", "plugins", plugin=_namespace(i.name), plugin_dir=i.root) for i in enabled_plugins() for d in i.skill_dirs]


def plugin_commands() -> dict[str, tuple[str, str]]:
    # slash commands of enabled plugins as {"plugin:command": (description, body)}
    from harness.tools.inputs import parse_command_file

    commands: dict[str, tuple[str, str]] = {}
    for info in enabled_plugins():
        for path in info.command_files:
            name = _cmd_name(path)
            try:
                description, body = parse_command_file(path)
            except OSError:
                continue
            if name:
                commands[f"{_namespace(info.name)}:{name}"] = (description, expand_plugin_root(body, info.root))
    return commands


def plugin_mcp_servers() -> dict[str, dict[str, Any]]:
    # entries in the Claude Code mcp.json shape, plugin folder variables expanded, names valid for the mcp config
    servers: dict[str, dict[str, Any]] = {}
    for info in enabled_plugins():
        for server, entry in info.mcp_servers.items():
            base = re.sub(r"[^A-Za-z0-9_-]", "-", f"{info.name}-{server}")[:MCP_NAME_MAX]
            name, n = base, 1
            while name in servers:
                n += 1
                suffix = f"-{n}"
                name = base[: MCP_NAME_MAX - len(suffix)] + suffix
            servers[name] = expand_plugin_root(entry, info.root)
    return servers


# import from Claude Code

def _claude_source_text(source: Any) -> str | None:
    if not isinstance(source, dict):
        return None
    kind, ref = source.get("source"), source.get("ref")
    suffix = f"#{ref}" if isinstance(ref, str) and ref else ""
    if kind == "github" and isinstance(source.get("repo"), str):
        return source["repo"] + suffix
    if kind in ("git", "url") and isinstance(source.get("url"), str):
        return source["url"] + suffix
    if kind == "directory" and isinstance(source.get("path"), str):
        return source["path"]
    return None


def import_claude(with_plugins: bool = False, dry_run: bool = False, enable: bool = False) -> dict[str, Any]:
    base = claude_home()
    known = _read_json(base / "plugins" / "known_marketplaces.json", None)
    if not isinstance(known, dict):
        raise PluginError(f"no Claude Code marketplaces found in {base / 'plugins' / 'known_marketplaces.json'}")
    ours = _known()
    market_rows: list[dict[str, Any]] = []
    failed: set[str] = set()
    for name, entry in sorted(known.items()):
        text = _claude_source_text(entry.get("source") if isinstance(entry, dict) else None)
        row = {"marketplace": name, "source": _scrub(text or ""), "status": "", "reason": ""}
        market_rows.append(row)
        if text is None:
            row.update(status="skipped", reason="source kind is not supported")
            failed.add(name)
        elif name in ours:
            row["status"] = "exists"
        elif dry_run:
            row["status"] = "would_add"
        else:
            try:
                _register_marketplace(parse_marketplace_source(text))
                row["status"] = "added"
            except PluginError as exc:
                row.update(status="error", reason=str(exc))
                failed.add(name)
    plugin_rows: list[dict[str, Any]] = []
    if with_plugins:
        installed = _read_json(base / "plugins" / "installed_plugins.json", {})
        keys = list(installed.get("plugins", installed)) if isinstance(installed, dict) else []
        settings = _read_json(base / "settings.json", {})
        flags = settings.get("enabledPlugins") if isinstance(settings, dict) else None
        for key in sorted(k for k in keys if isinstance(k, str) and "@" in k):
            row = {"plugin": key, "status": "", "reason": ""}
            plugin_rows.append(row)
            # only what Claude Code has switched on; without a settings list, everything it installed
            if isinstance(flags, dict) and flags.get(key) is not True:
                row.update(status="skipped", reason="disabled in Claude Code")
            elif key.partition("@")[2] in failed or (key.partition("@")[2] not in known):
                row.update(status="skipped", reason="its marketplace was not imported")
            elif key in _installed():
                row["status"] = "exists"
            elif dry_run:
                row["status"] = "would_install"
            else:
                try:
                    install_plugin(key, enable)
                    row["status"] = "installed"
                except PluginError as exc:
                    row.update(status="error", reason=str(exc))
    return {"marketplaces": market_rows, "plugins": plugin_rows, "dry_run": dry_run}
