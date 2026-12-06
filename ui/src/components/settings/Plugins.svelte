<script lang="ts">
  // settings > Плагины: holds the data and talks to the core (lib/pluginsApi.ts), the panel only draws. every action goes through one queue,
  // because the core keeps its state in two files and two git clones at once would race on them; the screen itself is never blocked,
  // each row shows its own progress. what changes the skills or the mcp servers (enable, disable, uninstall) tells the parent, which reloads those sections
  import { onMount } from "svelte";
  import {
    marketplaceAdd, marketplaceList, marketplaceRemove, marketplaceUpdate, pluginImport, pluginInstall, pluginShow, pluginSwitch, pluginUninstall,
    pluginsAvailable, pluginsInstalled,
  } from "../../lib/pluginsApi";
  import type { Failure, MarketplaceRow, PluginImport, PluginRow } from "../../lib/uiTypes";
  import PluginsPanel from "./panels/PluginsPanel.svelte";

  interface Props {
    // a failed action is reported to the contents list of the settings screen
    onerror?: (text: string | null) => void;
    // enable, disable or uninstall changed what the skills and mcp sections show
    onchanged?: () => void;
  }
  let { onerror, onchanged }: Props = $props();

  const fail = (e: { error: string; reason: string }): Failure => ({ message: e.error, reason: e.reason });

  let markets = $state<MarketplaceRow[]>([]);
  let installed = $state<PluginRow[]>([]);
  let available = $state<PluginRow[]>([]);
  let loading = $state(true);
  let error = $state<Failure | null>(null);
  // key -> what the core is doing now: a plugin id, "market:NAME", "market:add", "market:*"
  let busy = $state<Record<string, string>>({});
  let opError = $state<string | null>(null);
  let detail = $state<PluginRow | null>(null);
  let detailLoading = $state(false);
  let importResult = $state<PluginImport | null>(null);
  let importBusy = $state<"preview" | "run" | null>(null);
  let importError = $state<string | null>(null);

  async function load() {
    const [m, i, a] = await Promise.all([marketplaceList(), pluginsInstalled(), pluginsAvailable()]);
    if (m.ok) markets = m.marketplaces;
    if (i.ok) installed = i.plugins;
    if (a.ok) available = a.plugins;
    const bad = [m, i, a].find((x) => !x.ok);
    error = bad && !bad.ok ? fail(bad) : null;
  }

  // one core call at a time
  let chain: Promise<unknown> = Promise.resolve();
  const queued = <T,>(job: () => Promise<T>): Promise<T> => {
    const next = chain.then(job, job);
    chain = next.catch(() => undefined);
    return next;
  };

  function setBusy(key: string, label: string | null) {
    const { [key]: _gone, ...rest } = busy;
    busy = label ? { ...rest, [key]: label } : rest;
  }
  function report(text: string | null) {
    opError = text;
    onerror?.(text);
  }

  // runs one action: the row shows the label meanwhile, the lists reload after it. returns the core's refusal or null
  async function act(key: string, label: string, job: () => Promise<{ ok: boolean; error?: string }>, changed = false, show = true): Promise<string | null> {
    setBusy(key, label);
    if (show) report(null);
    const r = await queued(job);
    const text = r.ok ? null : (r.error ?? "Ядро не ответило");
    if (text && show) report(text);
    await load();
    setBusy(key, null);
    if (r.ok && changed) onchanged?.();
    return text;
  }

  const addMarket = (source: string) => act("market:add", "Клонирую маркетплейс…", () => marketplaceAdd(source), false, false);
  const removeMarket = (name: string) => void act(`market:${name}`, "Удаляю…", () => marketplaceRemove(name));
  async function updateMarkets(name: string | null) {
    const key = `market:${name ?? "*"}`;
    setBusy(key, "Обновляю…");
    report(null);
    const r = await queued(() => marketplaceUpdate(name));
    if (!r.ok) report(r.error);
    else {
      // a marketplace that could not be fetched stays in the list with its error, the notice names it
      const bad = r.rows.filter((x) => x.status === "error");
      if (bad.length) report(bad.map((x) => `${x.name}: ${x.error}`).join("; "));
    }
    await load();
    setBusy(key, null);
  }

  const install = (plugin: string) => void act(plugin, "Ставлю…", () => pluginInstall(plugin));
  const toggle = (plugin: string, on: boolean) => void act(plugin, on ? "Включаю…" : "Выключаю…", () => pluginSwitch(plugin, on), true);
  const uninstall = (plugin: string) => void act(plugin, "Удаляю…", () => pluginUninstall(plugin), true);

  // the list row shows at once, the answer of "plugin show" adds what the plugin brings and the command of each mcp server
  async function openDetail(plugin: string) {
    const row = installed.find((p) => p.plugin === plugin) ?? available.find((p) => p.plugin === plugin) ?? null;
    detail = row;
    detailLoading = true;
    const r = await pluginShow(plugin);
    if (detail?.plugin === plugin) {
      if (r.ok) detail = { ...r.plugin, description: r.plugin.description || (row?.description ?? "") };
      else report(r.error);
      detailLoading = false;
    }
  }

  async function importPreview(withPlugins: boolean) {
    importBusy = "preview";
    importError = null;
    importResult = null;
    const r = await queued(() => pluginImport(withPlugins, true));
    importBusy = null;
    if (r.ok) importResult = r.result;
    else importError = r.error;
  }
  async function importRun(withPlugins: boolean) {
    importBusy = "run";
    importError = null;
    const r = await queued(() => pluginImport(withPlugins, false));
    importBusy = null;
    if (r.ok) {
      importResult = r.result;
      await load();
    } else importError = r.error;
  }
  const importReset = () => ((importResult = null), (importError = null), (importBusy = null));

  onMount(async () => {
    await load();
    loading = false;
  });
</script>

<PluginsPanel
  {markets}
  {installed}
  {available}
  {loading}
  {error}
  {busy}
  {opError}
  {detail}
  {detailLoading}
  {importResult}
  {importBusy}
  {importError}
  onaddmarket={addMarket}
  onupdate={updateMarkets}
  onremovemarket={removeMarket}
  oninstall={install}
  onswitch={toggle}
  onuninstall={uninstall}
  onopen={openDetail}
  onclosedetail={() => (detail = null)}
  onimportpreview={importPreview}
  onimportrun={importRun}
  onimportreset={importReset}
/>
