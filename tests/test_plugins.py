"""plugins and marketplaces: local git repos stand in for GitHub, nothing touches the network."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from harness import plugins
from harness.cli import main
from harness.plugins import PluginError
from harness.skills import SkillManager, standard_roots
from harness.tools.inputs import expand_input
from harness.tools.registry import ToolContext
from harness.tools.store import OutputStore


def _git(path: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=path, check=True, capture_output=True, text=True).stdout.strip()


def _commit_all(path: Path, message: str = "c") -> str:
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", message)
    return _git(path, "rev-parse", "HEAD")


def _repo(path: Path, files: dict[str, str]) -> Path:
    # a real git repo with a repo-local identity, the way the other tests make one
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q", "-b", "main")
    _git(path, "config", "user.email", "t@t.t")
    _git(path, "config", "user.name", "t")
    _git(path, "config", "commit.gpgsign", "false")
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text, encoding="utf-8")
    _commit_all(path, "init")
    return path


def _url(path: Path) -> str:
    return path.resolve().as_uri()


def _plugin_files(name: str = "demo", version: str = "1.0.0", skill: str = "hello") -> dict[str, str]:
    return {
        ".claude-plugin/plugin.json": json.dumps({"name": name, "version": version, "description": f"{name} plugin", "author": {"name": "me"}}),
        f"skills/{skill}/SKILL.md": f"---\nname: {skill}\ndescription: say hello from {name}\n---\nhello body, dir ${{CLAUDE_PLUGIN_ROOT}}",
        "commands/greet.md": "---\ndescription: greet someone\n---\ngreet $ARGUMENTS from ${CLAUDE_PLUGIN_ROOT}",
        ".mcp.json": json.dumps({"mcpServers": {"tools": {"command": "${CLAUDE_PLUGIN_ROOT}/bin/run", "args": ["--root", "${PLUGIN_ROOT}"],
                                                         "env": {"HOME_DIR": "${CLAUDE_PLUGIN_ROOT}/data", "KEEP": "${SECRET}"}}}}),
        "hooks/hooks.json": "{}",
        "agents/helper.md": "---\nname: helper\n---\nagent",
    }


def _marketplace(path: Path, plugins_list: list[dict[str, Any]], layout: str = ".claude-plugin/marketplace.json",
                 name: str = "shop", files: dict[str, str] | None = None) -> Path:
    body = {"name": name, "owner": {"name": "o"}, "plugins": plugins_list}
    return _repo(path, {layout: json.dumps(body), **(files or {})})


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch) -> Path:
    h = tmp_path / "home"
    monkeypatch.setenv("HARNESS_HOME", str(h))
    return h


@pytest.fixture()
def shop(tmp_path: Path) -> Path:
    # one marketplace: a relative plugin, three git-sourced entries and an npm one
    ext = _repo(tmp_path / "ext", _plugin_files("external", "2.0.0", "ext-skill"))
    sha = _git(ext, "rev-parse", "HEAD")
    files = {f"plugins/demo/{k}": v for k, v in _plugin_files().items()}
    return _marketplace(tmp_path / "shop", [
        {"name": "demo", "source": "./plugins/demo", "description": "the demo"},
        {"name": "external", "source": {"source": "url", "url": _url(ext), "sha": sha}},
        {"name": "viaref", "source": {"source": "git", "url": _url(ext), "ref": "main"}},
        {"name": "subdir", "source": {"source": "git-subdir", "url": _url(tmp_path / "shop"), "path": "plugins/demo"}},
        {"name": "npmthing", "source": {"source": "npm", "package": "x"}},
    ], files=files)


def _run(argv: list[str], capsys) -> tuple[int, dict[str, Any]]:
    code = main([*argv, "--json"])
    out = capsys.readouterr().out
    return code, json.loads(out)


# marketplaces

def test_marketplace_add_from_a_git_url_in_the_claude_layout(shop: Path, home: Path, capsys) -> None:
    code, out = _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    assert code == 0 and out["marketplace"]["name"] == "shop" and out["marketplace"]["plugins"] == 5
    assert (home / "plugins" / "marketplaces" / "shop" / ".claude-plugin" / "marketplace.json").is_file()
    known = json.loads((home / "plugins" / "known_marketplaces.json").read_text())
    assert known["shop"]["source"] == {"source": "git", "url": _url(shop)} and known["shop"]["commit"]
    code, out = _run(["plugin", "marketplace", "list"], capsys)
    assert [m["name"] for m in out["marketplaces"]] == ["shop"]


def test_marketplace_add_reads_the_codex_agents_layout(tmp_path: Path, capsys) -> None:
    repo = _marketplace(tmp_path / "codexshop", [{"name": "p", "source": "./p"}], layout=".agents/plugins/marketplace.json",
                        name="codexshop", files={"p/.codex-plugin/plugin.json": json.dumps({"name": "p", "version": "0.3"}),
                                                 "p/skills/s/SKILL.md": "---\ndescription: d\n---\nb"})
    assert _run(["plugin", "marketplace", "add", _url(repo)], capsys)[0] == 0
    code, out = _run(["plugin", "install", "p@codexshop"], capsys)
    assert code == 0 and out["plugin"]["version"] == "0.3" and out["plugin"]["skills"] == ["p:s"]


def test_marketplace_add_a_local_folder_is_registered_in_place_and_never_deleted(tmp_path: Path, capsys) -> None:
    repo = _marketplace(tmp_path / "local", [], name="localshop")
    code, out = _run(["plugin", "marketplace", "add", str(repo)], capsys)
    assert code == 0 and out["marketplace"]["kind"] == "directory" and out["marketplace"]["path"] == str(repo.resolve())
    assert _run(["plugin", "marketplace", "update"], capsys)[1]["marketplaces"][0]["status"] == "local"
    assert _run(["plugin", "marketplace", "remove", "localshop"], capsys)[0] == 0
    assert repo.is_dir()


def test_marketplace_update_fetches_new_commits_and_remove_deletes_the_clone(shop: Path, home: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    manifest = json.loads((shop / ".claude-plugin" / "marketplace.json").read_text())
    manifest["plugins"].append({"name": "late", "source": "./plugins/demo"})
    (shop / ".claude-plugin" / "marketplace.json").write_text(json.dumps(manifest))
    _commit_all(shop, "more")
    code, out = _run(["plugin", "marketplace", "update", "shop"], capsys)
    assert code == 0 and out["marketplaces"][0]["status"] == "updated"
    assert "late@shop" in {p["plugin"] for p in _run(["plugin", "list", "--available"], capsys)[1]["plugins"]}
    assert _run(["plugin", "marketplace", "update"], capsys)[1]["marketplaces"][0]["status"] == "unchanged"
    code, _ = _run(["plugin", "marketplace", "remove", "shop"], capsys)
    assert code == 0 and not (home / "plugins" / "marketplaces" / "shop").exists()
    code, out = _run(["plugin", "marketplace", "update", "shop"], capsys)
    assert code == 2 and out["ok"] is False


def test_marketplace_errors_are_reported_not_raised(tmp_path: Path, capsys) -> None:
    broken = _repo(tmp_path / "broken", {"README": "no manifest"})
    code, out = _run(["plugin", "marketplace", "add", _url(broken)], capsys)
    assert code == 2 and "no marketplace manifest" in out["error"]
    code, out = _run(["plugin", "marketplace", "add", "not a source"], capsys)
    assert code == 2 and out["ok"] is False
    code, out = _run(["plugin", "marketplace", "add", _url(tmp_path / "missing")], capsys)
    assert code == 2 and "git clone failed" in out["error"]


def test_same_marketplace_name_from_another_source_is_refused(shop: Path, tmp_path: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    twin = _marketplace(tmp_path / "twin", [], name="shop")
    code, out = _run(["plugin", "marketplace", "add", _url(twin)], capsys)
    assert code == 2 and "already registered" in out["error"]


# install and the plugin life cycle

def test_install_is_disabled_by_default_and_enable_switches_it_on(shop: Path, home: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    code, out = _run(["plugin", "install", "demo@shop"], capsys)
    row = out["plugin"]
    assert code == 0 and row["enabled"] is False and row["version"] == "1.0.0"
    assert Path(row["path"]) == home / "plugins" / "cache" / "shop" / "demo" / "1.0.0"
    assert (Path(row["path"]) / "skills" / "hello" / "SKILL.md").is_file() and not (Path(row["path"]) / ".git").exists()
    assert plugins.plugin_skill_roots() == [] and plugins.plugin_mcp_servers() == {} and plugins.plugin_commands() == {}
    assert _run(["plugin", "enable", "demo@shop"], capsys)[1]["plugin"]["enabled"] is True
    assert plugins.plugin_mcp_servers()
    assert _run(["plugin", "disable", "demo@shop"], capsys)[1]["plugin"]["enabled"] is False
    assert plugins.plugin_mcp_servers() == {}
    state = json.loads((home / "plugins" / "installed_plugins.json").read_text())["plugins"]["demo@shop"]
    assert state["enabled"] is False and state["version"] == "1.0.0" and state["marketplace"] == "shop"


def test_install_with_enable_and_uninstall_clean_the_cache(shop: Path, home: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    code, out = _run(["plugin", "install", "demo@shop", "--enable"], capsys)
    assert code == 0 and out["plugin"]["enabled"] is True
    assert _run(["plugin", "list"], capsys)[1]["plugins"][0]["plugin"] == "demo@shop"
    code, _ = _run(["plugin", "uninstall", "demo@shop"], capsys)
    assert code == 0 and not (home / "plugins" / "cache" / "shop").exists()
    assert _run(["plugin", "list"], capsys)[1]["plugins"] == []
    code, out = _run(["plugin", "uninstall", "demo@shop"], capsys)
    assert code == 2 and "not installed" in out["error"]


def test_git_sources_url_with_sha_ref_and_subdir_install(shop: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    code, out = _run(["plugin", "install", "external@shop"], capsys)
    ext = out["plugin"]
    assert code == 0 and ext["version"] == "2.0.0" and len(ext["commit"]) == 40 and ext["skills"] == ["external:ext-skill"]
    assert _run(["plugin", "install", "viaref@shop"], capsys)[0] == 0
    code, out = _run(["plugin", "install", "subdir@shop"], capsys)
    assert code == 0 and out["plugin"]["skills"] == ["subdir:hello"]


def test_unsupported_sources_are_reported_not_crashing(shop: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    rows = {p["name"]: p for p in _run(["plugin", "list", "--available"], capsys)[1]["plugins"]}
    assert rows["npmthing"]["supported"] is False and "npm" in rows["npmthing"]["reason"] and rows["demo"]["supported"] is True
    code, out = _run(["plugin", "install", "npmthing@shop"], capsys)
    assert code == 2 and "unsupported" in out["error"]
    assert _run(["plugin", "install", "nope@shop"], capsys)[0] == 2
    assert _run(["plugin", "install", "demo@nowhere"], capsys)[0] == 2
    assert _run(["plugin", "install", "demo"], capsys)[0] == 2


def test_path_escapes_are_refused(tmp_path: Path, home: Path, capsys) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    files = {f"p/{k}": v for k, v in _plugin_files("linky").items()}
    repo = _marketplace(tmp_path / "evil", [
        {"name": "dotdot", "source": "./../outside"},
        {"name": "abs", "source": {"source": "local", "path": "/etc"}},
        {"name": "linky", "source": "./p"},
        {"name": "subdir", "source": {"source": "git-subdir", "url": _url(tmp_path / "evil"), "path": "../.."}},
    ], name="evil", files=files)
    os.symlink(outside / "secret.txt", repo / "p" / "skills" / "leak.txt")
    _commit_all(repo, "link")
    _run(["plugin", "marketplace", "add", _url(repo)], capsys)
    for name in ("dotdot", "abs", "linky", "subdir"):
        code, out = _run(["plugin", "install", f"{name}@evil"], capsys)
        assert code == 2 and ("escapes" in out["error"] or "not a relative" in out["error"]), (name, out)
    assert _run(["plugin", "list"], capsys)[1]["plugins"] == []
    cache = home / "plugins" / "cache"
    assert not cache.exists() or [p for p in cache.rglob("*") if p.name in ("secret.txt", "leak.txt")] == []


def test_manifest_paths_outside_the_plugin_are_ignored_with_a_warning(tmp_path: Path, capsys) -> None:
    manifest = {"name": "sneaky", "skills": ["../other/skills", "./extra"], "commands": "../other", "mcpServers": "/etc/passwd"}
    repo = _marketplace(tmp_path / "m", [{"name": "sneaky", "source": "./sneaky"}], name="m", files={
        "sneaky/.claude-plugin/plugin.json": json.dumps(manifest), "sneaky/extra/y/SKILL.md": "---\ndescription: d\n---\nb"})
    _run(["plugin", "marketplace", "add", _url(repo)], capsys)
    code, out = _run(["plugin", "install", "sneaky@m"], capsys)
    row = out["plugin"]
    assert code == 0 and row["skills"] == ["sneaky:y"] and len(row["warnings"]) == 3
    assert all("escapes" in w or "relative" in w for w in row["warnings"])


@pytest.mark.skipif(sys.platform == "win32", reason="hook scripts are posix shell")
def test_clone_runs_no_git_hooks(shop: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    templates = tmp_path / "tpl"
    (templates / "hooks").mkdir(parents=True)
    marker = tmp_path / "hook-ran"
    hook = templates / "hooks" / "post-checkout"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(templates))
    # control: without the hook guard the template hook really fires on a plain clone
    subprocess.run(["git", "clone", "-q", _url(shop), str(tmp_path / "control")], check=True, capture_output=True)
    assert marker.exists()
    marker.unlink()
    assert _run(["plugin", "marketplace", "add", _url(shop)], capsys)[0] == 0
    assert _run(["plugin", "install", "external@shop"], capsys)[0] == 0
    assert not marker.exists()


def test_show_lists_hooks_and_agents_as_not_supported_and_the_mcp_command(shop: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    code, out = _run(["plugin", "show", "demo@shop"], capsys)
    assert code == 0 and out["plugin"]["installed"] is False and out["plugin"]["supported"] is True
    _run(["plugin", "install", "demo@shop"], capsys)
    assert main(["plugin", "show", "demo@shop"]) == 0
    text = capsys.readouterr().out
    assert "hooks: not supported yet" in text and "agents (1): not supported yet" in text
    assert "mcp server tools" in text and "demo:hello" in text and "demo:greet" in text
    out = _run(["plugin", "show", "demo@shop"], capsys)[1]["plugin"]
    assert out["unsupported"] == {"hooks": True, "agents": 1} and out["commands"] == ["demo:greet"]


# what an enabled plugin gives the harness

def test_plugin_skills_are_namespaced_and_load_through_skill_and_slash_skill(shop: Path, tmp_path: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    _run(["plugin", "install", "demo@shop", "--enable"], capsys)
    manager = SkillManager(tmp_path / "u", None, tmp_path / "state.json", standard_roots(tmp_path / "home", None, plugins.plugin_skill_roots()))
    skill = manager.get("demo:hello")
    assert skill.plugin == "demo" and skill.source == "plugin" and skill.root == "plugins" and skill.status == "on"
    assert "- demo:hello: say hello from demo" in manager.block()
    text = manager.load("demo:hello")
    assert "hello body" in text and "${CLAUDE_PLUGIN_ROOT}" not in text and "cache" in text
    ctx = ToolContext(root=tmp_path, store=OutputStore())
    expanded, notes = expand_input("/skill:demo:hello now", ctx, manager)
    assert "hello body" in expanded and expanded.endswith("request: now") and notes == ["skill demo:hello loaded"]


def test_plugin_skills_follow_the_plugins_root_switch_and_show_in_skill_list(shop: Path, tmp_path: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    _run(["plugin", "install", "demo@shop", "--enable"], capsys)
    proj = tmp_path / "proj"
    proj.mkdir()
    code, out = _run(["skill", "list", "--root", str(proj)], capsys)
    row = next(s for s in out["skills"] if s["name"] == "demo:hello")
    assert code == 0 and row["plugin"] == "demo" and row["root"] == "plugins" and row["source"] == "plugin"
    assert _run(["skill", "roots", "off", "plugins", "--root", str(proj)], capsys)[0] == 0
    assert _run(["skill", "list", "--root", str(proj)], capsys)[1]["skills"] == []


def test_plugin_commands_are_visible_to_the_slash_command_mechanism(shop: Path, tmp_path: Path, capsys) -> None:
    _run(["plugin", "marketplace", "add", _url(shop)], capsys)
    _run(["plugin", "install", "demo@shop", "--enable"], capsys)
    commands = plugins.plugin_commands()
    assert list(commands) == ["demo:greet"] and commands["demo:greet"][0] == "greet someone"
    ctx = ToolContext(root=tmp_path, store=OutputStore())
    text, notes = expand_input("/demo:greet Ann", ctx, None, commands)
    assert text.startswith("greet Ann from ") and "cache" in text and notes == ["command /demo:greet"]


def test_plugin_mcp_servers_expand_the_plugin_root_and_get_valid_names(tmp_path: Path, home: Path, capsys) -> None:
    files = {
        "p/.claude-plugin/plugin.json": json.dumps({"name": "My.Plugin", "mcpServers": {"inline one": {"command": "node", "args": ["${PLUGIN_ROOT}/a.js"]}}}),
        "p/.mcp.json": json.dumps({"flat": {"command": "py", "args": ["${CLAUDE_PLUGIN_ROOT}/s.py", "x${CLAUDE_PLUGIN_ROOT}y"], "cwd": "${CLAUDE_PLUGIN_ROOT}",
                                            "env": {"A": "${CLAUDE_PLUGIN_ROOT}/d", "TOKEN": "${TOKEN}"}}, "x" * 80: {"command": "long"}}),
    }
    repo = _marketplace(tmp_path / "mm", [{"name": "My.Plugin", "source": "./p"}], name="mm", files=files)
    _run(["plugin", "marketplace", "add", _url(repo)], capsys)
    # no version anywhere: the directory is named after the marketplace commit
    row = _run(["plugin", "install", "My.Plugin@mm", "--enable"], capsys)[1]["plugin"]
    servers = plugins.plugin_mcp_servers()
    root = row["path"]
    assert Path(root).parent == home / "plugins" / "cache" / "mm" / "My.Plugin" and Path(root).name == row["commit"][:12]
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{1,40}", n) for n in servers), list(servers)
    assert len(servers) == 3 and "My-Plugin-flat" in servers
    flat = servers["My-Plugin-flat"]
    assert flat["command"] == "py" and flat["args"] == [f"{root}/s.py", f"x{root}y"] and flat["cwd"] == root
    assert flat["env"] == {"A": f"{root}/d", "TOKEN": "${TOKEN}"}
    assert servers["My-Plugin-inline-one"]["args"] == [f"{root}/a.js"]



def test_enabled_plugin_servers_reach_chat_and_doctor_specs_disabled_ones_do_not(shop: Path, home: Path, tmp_path: Path, capsys) -> None:
    # load_all_specs is what chat and doctor use: user file plus trusted project plus enabled plugins
    from harness.mcp.servers import load_all_specs

    files = {"p/.claude-plugin/plugin.json": json.dumps({"name": "srv"}),
             "p/.mcp.json": json.dumps({"mcpServers": {"tool": {"command": "node", "args": ["${CLAUDE_PLUGIN_ROOT}/x.js"]}}})}
    repo = _marketplace(tmp_path / "ms", [{"name": "srv", "source": "./p", "version": "1.0.0"}], name="ms", files=files)
    _run(["plugin", "marketplace", "add", _url(repo)], capsys)
    _run(["plugin", "install", "srv@ms"], capsys)
    specs, _ = load_all_specs(project_root=tmp_path)
    assert "srv-tool" not in specs
    _run(["plugin", "enable", "srv@ms"], capsys)
    specs, warnings = load_all_specs(project_root=tmp_path)
    assert specs["srv-tool"].source == "plugin" and specs["srv-tool"].command[0] == "node", warnings


# import from Claude Code

def _claude_home(tmp_path: Path, monkeypatch, shop: Path, plugins_state: dict[str, bool]) -> Path:
    base = tmp_path / "claude_home"
    (base / "plugins").mkdir(parents=True)
    (base / "plugins" / "known_marketplaces.json").write_text(json.dumps({
        "shop": {"source": {"source": "git", "url": _url(shop)}, "installLocation": "/nonexistent/claude/marketplaces/shop"},
        "odd": {"source": {"source": "settings"}, "installLocation": "/x"},
    }))
    (base / "plugins" / "installed_plugins.json").write_text(json.dumps({"version": 2, "plugins": {
        f"{k}@shop": [{"scope": "user", "installPath": "/nonexistent"}] for k in plugins_state}}))
    (base / "settings.json").write_text(json.dumps({"enabledPlugins": {f"{k}@shop": v for k, v in plugins_state.items()}}))
    monkeypatch.setenv("HARNESS_CLAUDE_HOME", str(base))
    return base


def test_import_claude_dry_run_changes_nothing(shop: Path, tmp_path: Path, monkeypatch, home: Path, capsys) -> None:
    _claude_home(tmp_path, monkeypatch, shop, {"demo": True})
    code, out = _run(["plugin", "import", "claude", "--with-plugins", "--dry-run"], capsys)
    assert code == 0 and out["dry_run"] is True
    assert {m["marketplace"]: m["status"] for m in out["marketplaces"]} == {"shop": "would_add", "odd": "skipped"}
    assert [(p["plugin"], p["status"]) for p in out["plugins"]] == [("demo@shop", "would_install")]
    assert not (home / "plugins").exists()


def test_import_claude_registers_marketplaces_and_installs_only_enabled_plugins_disabled(shop: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    claude = _claude_home(tmp_path, monkeypatch, shop, {"demo": True, "external": False})
    code, out = _run(["plugin", "import", "claude"], capsys)
    assert code == 0 and out["plugins"] == [] and _run(["plugin", "list"], capsys)[1]["plugins"] == []
    code, out = _run(["plugin", "import", "claude", "--with-plugins"], capsys)
    statuses = {p["plugin"]: p["status"] for p in out["plugins"]}
    assert code == 0 and statuses == {"demo@shop": "installed", "external@shop": "skipped"}
    assert {m["marketplace"]: m["status"] for m in out["marketplaces"]} == {"shop": "exists", "odd": "skipped"}
    (row,) = _run(["plugin", "list"], capsys)[1]["plugins"]
    assert row["plugin"] == "demo@shop" and row["enabled"] is False
    # nothing was written into the Claude Code folder
    assert sorted(p.name for p in (claude / "plugins").iterdir()) == ["installed_plugins.json", "known_marketplaces.json"]
    _run(["plugin", "uninstall", "demo@shop"], capsys)
    assert _run(["plugin", "import", "claude", "--with-plugins", "--enable"], capsys)[0] == 0
    assert _run(["plugin", "list"], capsys)[1]["plugins"][0]["enabled"] is True


def test_import_without_claude_code_is_an_error(capsys) -> None:
    code, out = _run(["plugin", "import", "claude"], capsys)
    assert code == 2 and "no Claude Code marketplaces" in out["error"]


# parser conventions and secrets

def test_unknown_flags_do_not_echo_their_values(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["plugin", "install", "a@b", "--token", "sk-secret-123"])
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert "sk-secret-123" not in captured.err + captured.out


def test_git_error_messages_do_not_leak_credentials() -> None:
    with pytest.raises(PluginError) as exc:
        plugins._git(["clone", "-q", "--", "https://user:hunter2@127.0.0.1:9/x.git", "/nonexistent/dest/never"])
    assert "hunter2" not in str(exc.value)