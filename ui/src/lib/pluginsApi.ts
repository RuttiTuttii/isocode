// calls of `harness plugin ...` for the plugins section of the settings (docs/PLUGINS.md, docs/API_CONTRACT.md). parsing lives in coreWire.ts.
// git clone behind add, update, install and import takes seconds, so the browser preview waits longer for them and the screen shows its progress

import { exec } from "./chatApi";
import { args, parseMarketplaceOne, parseMarketplaceUpdate, parseMarketplaces, parsePluginImport, parsePluginList, parsePluginOne, type Failed, type Result } from "./coreWire";

const SLOW = 1100;
const done = (wire: { ok: boolean; [k: string]: unknown }): Result<object> =>
  wire.ok === true ? { ok: true } : { ok: false, error: String(wire["error"] ?? "Ядро не ответило"), reason: String(wire["reason"] ?? wire["code"] ?? "core_error") };

export const marketplaceList = async () => parseMarketplaces(await exec(args.pluginMarketList()));
export const marketplaceAdd = async (source: string) => parseMarketplaceOne(await exec(args.pluginMarketAdd(source), SLOW));
export const marketplaceUpdate = async (name: string | null) => parseMarketplaceUpdate(await exec(args.pluginMarketUpdate(name), SLOW));
export const marketplaceRemove = async (name: string) => done(await exec(args.pluginMarketRemove(name)));
export const pluginsInstalled = async () => parsePluginList(await exec(args.pluginList(false)));
export const pluginsAvailable = async () => parsePluginList(await exec(args.pluginList(true)));
export const pluginShow = async (plugin: string) => parsePluginOne(await exec(args.pluginShow(plugin)));
export const pluginInstall = async (plugin: string, enable = false) => parsePluginOne(await exec(args.pluginInstall(plugin, enable), SLOW));
export const pluginSwitch = async (plugin: string, on: boolean) => parsePluginOne(await exec(args.pluginSwitch(plugin, on)));
export const pluginUninstall = async (plugin: string) => done(await exec(args.pluginUninstall(plugin)));
export const pluginImport = async (withPlugins: boolean, dryRun: boolean) => parsePluginImport(await exec(args.pluginImport(withPlugins, dryRun), dryRun ? 500 : SLOW));

export type { Failed, Result };
