"""harness plugin: marketplaces and plugins in the Claude Code and Codex layouts (docs/PLUGINS.md)."""

from __future__ import annotations

import argparse
from typing import Any

from harness.jsonout import emit_ok, fail, is_json, tell
from harness.plugins import (
    PluginError,
    import_claude,
    install_plugin,
    list_available,
    list_installed,
    marketplace_add,
    marketplace_list,
    marketplace_remove,
    marketplace_update,
    set_plugin_enabled,
    show_plugin,
    uninstall_plugin,
)


def _print_marketplaces(args: argparse.Namespace, rows: list[dict[str, Any]]) -> None:
    for r in rows:
        extra = f" - {r['error']}" if r["error"] else ""
        tell(args, f"{r['name']}: {r['plugins']} plugins, {r['source']}{extra}")
    if not rows:
        tell(args, "no marketplaces, add one with: harness plugin marketplace add OWNER/REPO")


def _cmd_marketplace(args: argparse.Namespace) -> int:
    try:
        if args.market_cmd == "add":
            row = marketplace_add(args.source)
            if is_json(args):
                emit_ok({"marketplace": row})
            else:
                _print_marketplaces(args, [row])
        elif args.market_cmd == "list":
            rows = marketplace_list()
            if is_json(args):
                emit_ok({"marketplaces": rows})
            else:
                _print_marketplaces(args, rows)
        elif args.market_cmd == "update":
            rows = marketplace_update(args.name)
            bad = [r for r in rows if r["status"] == "error"]
            if is_json(args):
                emit_ok({"marketplaces": rows})
            else:
                for r in rows:
                    tell(args, f"{r['name']}: {r['status']}{' - ' + r['error'] if r['error'] else ''}")
            return 1 if bad else 0
        else:
            result = marketplace_remove(args.name)
            if is_json(args):
                emit_ok(result)
            else:
                tell(args, f"removed {args.name}")
                if result["installed_plugins"]:
                    tell(args, f"still installed from it: {', '.join(result['installed_plugins'])}")
    except PluginError as exc:
        return fail(args, str(exc), 2)
    return 0


def _print_plugin(args: argparse.Namespace, row: dict[str, Any]) -> None:
    state = "enabled" if row.get("enabled") else "disabled" if row.get("installed") else "not installed"
    tell(args, f"{row['plugin']} [{state}] {row.get('version', '')}".rstrip())
    if row.get("description"):
        tell(args, f"  {row['description']}")
    for key in ("skills", "commands"):
        if row.get(key):
            tell(args, f"  {key}: {', '.join(row[key])}")
    for name, cmd in (row.get("mcp_commands") or {}).items():
        tell(args, f"  mcp server {name}: {cmd} (starts a program when the plugin is enabled)")
    un = row.get("unsupported") or {}
    if un.get("hooks"):
        tell(args, "  hooks: not supported yet")
    if un.get("agents"):
        tell(args, f"  agents ({un['agents']}): not supported yet")
    if row.get("supported") is False:
        tell(args, f"  cannot install: {row.get('reason')}")


def cmd_plugin(args: argparse.Namespace) -> int:
    cmd = args.plugin_cmd
    try:
        if cmd == "list":
            rows = list_available() if args.available else list_installed()
            if is_json(args):
                emit_ok({"plugins": rows})
            else:
                for r in rows:
                    if args.available:
                        mark = "installed" if r["installed"] else "ok" if r["supported"] else "unsupported"
                        tell(args, f"{r['plugin']} [{mark}] {r['description'][:80]}")
                    else:
                        _print_plugin(args, r)
                if not rows:
                    tell(args, "nothing here yet" if args.available else "no plugins installed, see: harness plugin list --available")
            return 0
        if cmd == "import":
            if args.source != "claude":
                return fail(args, "only 'claude' can be imported", 2)
            result = import_claude(args.with_plugins, args.dry_run, args.enable)
            if is_json(args):
                emit_ok(result)
            else:
                for r in result["marketplaces"]:
                    tell(args, f"marketplace {r['marketplace']}: {r['status']}{' - ' + r['reason'] if r['reason'] else ''}")
                for r in result["plugins"]:
                    tell(args, f"plugin {r['plugin']}: {r['status']}{' - ' + r['reason'] if r['reason'] else ''}")
            return 1 if any(r["status"] == "error" for r in result["marketplaces"] + result["plugins"]) else 0
        if cmd == "install":
            row = install_plugin(args.plugin, args.enable)
        elif cmd == "uninstall":
            result = uninstall_plugin(args.plugin)
            if is_json(args):
                emit_ok(result)
            else:
                tell(args, f"uninstalled {args.plugin}")
            return 0
        elif cmd in ("enable", "disable"):
            row = set_plugin_enabled(args.plugin, cmd == "enable")
        else:
            row = show_plugin(args.plugin)
    except PluginError as exc:
        return fail(args, str(exc), 2)
    if is_json(args):
        emit_ok({"plugin": row})
    else:
        _print_plugin(args, row)
        if cmd == "install" and not row["enabled"]:
            tell(args, f"installed but disabled, switch it on with: harness plugin enable {args.plugin}")
    return 0


def register_plugin_commands(sub, json_parent=None) -> None:
    parents = [json_parent] if json_parent is not None else []
    plugin_p = sub.add_parser("plugin", help="plugins and marketplaces (Claude Code and Codex layouts)")
    plugin_sub = plugin_p.add_subparsers(dest="plugin_cmd", required=True)

    market_p = plugin_sub.add_parser("marketplace", help="marketplaces: add, list, update, remove")
    market_sub = market_p.add_subparsers(dest="market_cmd", required=True)
    add_p = market_sub.add_parser("add", help="register a marketplace: OWNER/REPO, a git url or a local folder", parents=parents)
    add_p.add_argument("source")
    market_sub.add_parser("list", help="registered marketplaces", parents=parents)
    upd_p = market_sub.add_parser("update", help="fetch a marketplace again (all when no name)", parents=parents)
    upd_p.add_argument("name", nargs="?")
    rm_p = market_sub.add_parser("remove", help="forget a marketplace and delete its clone", parents=parents)
    rm_p.add_argument("name")
    for p in (add_p, upd_p, rm_p, market_sub.choices["list"]):
        p.set_defaults(func=_cmd_marketplace)

    list_p = plugin_sub.add_parser("list", help="installed plugins, or --available from the marketplaces", parents=parents)
    list_p.add_argument("--available", action="store_true", help="plugins the marketplaces offer")
    install_p = plugin_sub.add_parser("install", help="install PLUGIN@MARKETPLACE, disabled unless --enable", parents=parents)
    install_p.add_argument("plugin")
    install_p.add_argument("--enable", action="store_true", help="switch it on right away")
    for name, text in (("uninstall", "remove an installed plugin"), ("enable", "switch an installed plugin on"),
                       ("disable", "switch an installed plugin off"), ("show", "what a plugin contains")):
        p = plugin_sub.add_parser(name, help=text, parents=parents)
        p.add_argument("plugin")
        p.set_defaults(func=cmd_plugin)
    import_p = plugin_sub.add_parser("import", help="take marketplaces (and plugins) over from Claude Code", parents=parents)
    import_p.add_argument("source", choices=["claude"])
    import_p.add_argument("--with-plugins", action="store_true", help="also install the plugins Claude Code has enabled")
    import_p.add_argument("--enable", action="store_true", help="switch the imported plugins on")
    import_p.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    for p in (list_p, install_p, import_p):
        p.set_defaults(func=cmd_plugin)
