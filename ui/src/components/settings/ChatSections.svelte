<script lang="ts">
  // the five settings sections of the chat: memory, skills, mcp, context, chats. the panels only draw; this component holds
  // their data and talks to the core (lib/chatApi.ts), every action saves at once
  import { onMount } from "svelte";
  import {
    chatsList, chatsRemove, chatsSearch, chatsShow, mcpAdd, mcpAddCatalog, mcpAddHttp, mcpCatalog, mcpImport, mcpRemove, mcpServers, mcpToggle, memoryAdd, memoryEdit, memoryList,
    memoryRemove, memoryToggle, skillCheck, skillList, skillShow, skillToggle,
  } from "../../lib/chatApi";
  import { chatPrefs } from "../../lib/chatPrefs.svelte";
  import { modelStore } from "../../lib/models.svelte";
  import { projects } from "../../lib/projectStore.svelte";
  import type {
    ChatHit, ChatSummary, Failure, McpCatalogRow, McpImportOutcome, McpServerRow, McpServerSpecInput, MemoryEntry, MemoryScope, SkillRow,
  } from "../../lib/uiTypes";
  import ChatsPanel from "./panels/ChatsPanel.svelte";
  import ContextPanel from "./panels/ContextPanel.svelte";
  import McpPanel from "./panels/McpPanel.svelte";
  import MemoryPanel from "./panels/MemoryPanel.svelte";
  import SkillsPanel from "./panels/SkillsPanel.svelte";
  import Plugins from "./Plugins.svelte";

  interface Props {
    // a failed save is reported to the contents list of the settings screen
    onerror?: (text: string | null) => void;
  }
  let { onerror }: Props = $props();

  const root = $derived(projects.current?.path ?? ".");
  const fail = (e: { error: string; reason: string }): Failure => ({ message: e.error, reason: e.reason });

  // ---- memory
  let entries = $state<MemoryEntry[]>([]);
  let memLoading = $state(true);
  let memError = $state<Failure | null>(null);
  let memSaveError = $state<string | null>(null);
  let memScope = $state<MemoryScope>("project");

  async function loadMemory() {
    memLoading = true;
    const r = await memoryList(root);
    memLoading = false;
    if (r.ok) (entries = r.entries, (memError = null));
    else memError = fail(r);
  }
  // a refusal of the core stays in the sheet; true closes it
  async function saved(r: { ok: boolean; error?: string }): Promise<boolean> {
    memSaveError = r.ok ? null : (r.error ?? null);
    onerror?.(memSaveError);
    if (r.ok) await loadMemory();
    return r.ok;
  }
  const memAdd = async (scope: MemoryScope, text: string) => saved(await memoryAdd(root, scope, text));
  const memEdit = async (id: string, text: string) => saved(await memoryEdit(root, id, text));
  const memToggle = async (id: string, on: boolean) => void (await saved(await memoryToggle(root, id, on)));
  const memRemove = async (id: string) => void (await saved(await memoryRemove(root, id)));
  function openSource(entry: MemoryEntry) {
    if (entry.chat) location.hash = `#/settings/chats?open=${encodeURIComponent(entry.chat)}&from=${Math.max(1, entry.message_id + 1)}`;
  }

  // ---- skills
  let skills = $state<SkillRow[]>([]);
  let skLoading = $state(true);
  let skError = $state<Failure | null>(null);
  let skChecking = $state(false);
  let skDetail = $state<string | null>(null);

  async function loadSkills(check = false) {
    if (check) skChecking = true;
    else skLoading = true;
    const r = check ? await skillCheck(root) : await skillList(root);
    skLoading = skChecking = false;
    if (r.ok) (skills = r.skills, (skError = null));
    else skError = fail(r);
  }
  async function skToggle(name: string, on: boolean) {
    const r = await skillToggle(root, name, on);
    if (r.ok) await loadSkills();
    else skError = fail(r);
  }
  async function skOpen(name: string) {
    const r = await skillShow(root, name);
    if (r.ok) skDetail = r.text;
    else skError = fail(r);
  }

  // ---- mcp
  let servers = $state<McpServerRow[]>([]);
  let mcpLoading = $state(true);
  let mcpError = $state<Failure | null>(null);
  let mcpChecking = $state<string | null>(null);
  let mcpSaveError = $state<string | null>(null);

  async function loadMcp(probe = false, name: string | null = null) {
    if (probe) mcpChecking = name ?? "*";
    else mcpLoading = true;
    const r = await mcpServers(probe);
    mcpLoading = false;
    mcpChecking = null;
    if (r.ok) (servers = r.servers, (mcpError = null));
    else mcpError = fail(r);
  }
  async function mcpSaved(r: { ok: boolean; error?: string }): Promise<boolean> {
    mcpSaveError = r.ok ? null : (r.error ?? null);
    onerror?.(mcpSaveError);
    if (r.ok) await loadMcp();
    return r.ok;
  }
  const mcpOnAdd = async (s: McpServerSpecInput) =>
    mcpSaved(s.transport === "http" ? await mcpAddHttp(s.name, s.url, s.headers, s.timeout) : await mcpAdd(s.name, s.command, s.args, s.env, s.timeout));

  // ready-made servers: the core knows what the machine has, so the list is asked again after every change
  let catalog = $state<McpCatalogRow[]>([]);
  let catalogLoading = $state(true);
  let catalogError = $state<string | null>(null);
  let catalogAdding = $state<string | null>(null);
  async function loadCatalog() {
    const r = await mcpCatalog();
    catalogLoading = false;
    if (r.ok) (catalog = r.catalog, (catalogError = null));
    else catalogError = r.error;
  }
  async function mcpOnCatalogAdd(id: string) {
    catalogAdding = id;
    const r = await mcpAddCatalog(id);
    catalogAdding = null;
    catalogError = r.ok ? null : r.error;
    onerror?.(catalogError);
    if (r.ok) await Promise.all([loadMcp(), loadCatalog()]);
  }
  // the import: the sheet asks for the dry run first, the confirm is the same call without it
  async function mcpOnImport(source: "claude" | "codex", dryRun: boolean): Promise<McpImportOutcome> {
    const r = await mcpImport(source, dryRun);
    if (!r.ok) return { ok: false, error: r.error };
    if (!dryRun) await Promise.all([loadMcp(), loadCatalog()]);
    return { ok: true, result: r.result };
  }
  const mcpOnToggle = async (name: string, on: boolean) => void (await mcpSaved(await mcpToggle(name, on)));
  const mcpOnRemove = async (name: string) => void (await mcpSaved(await mcpRemove(name)));

  // ---- plugins: enabling or disabling one changes the skills and the mcp servers, so both lists are read again
  const pluginsChanged = () => void Promise.all([loadSkills(), loadMcp()]);

  // ---- chats
  let chats = $state<ChatSummary[]>([]);
  let hits = $state<ChatHit[]>([]);
  let query = $state("");
  let lines = $state<string[] | null>(null);
  let opened = $state<string | null>(null);
  let chLoading = $state(true);
  let chError = $state<Failure | null>(null);

  async function loadChats() {
    chLoading = true;
    const r = await chatsList(root);
    chLoading = false;
    if (r.ok) (chats = r.chats, (chError = null));
    else chError = fail(r);
  }
  async function search(q: string) {
    if (!q.trim()) return void (hits = []);
    const r = await chatsSearch(root, q);
    if (r.ok) hits = r.hits;
    else chError = fail(r);
  }
  async function open(id: string, from = 1) {
    const r = await chatsShow(root, id, from, from + 399);
    if (r.ok) (lines = r.lines, (opened = id));
    else chError = fail(r);
  }
  async function removeChat(id: string) {
    const r = await chatsRemove(root, id);
    if (r.ok) {
      if (opened === id) (opened = null, (lines = null));
      await loadChats();
    } else chError = fail(r);
  }

  // ---- context
  const modelNames = $derived(modelStore.providers.flatMap((p) => p.models.map((m) => `${p.name}/${m.id}`)));
  const contextValue = $derived({
    window: chatPrefs.value.window, autoCompact: chatPrefs.value.autoCompact, compactModel: chatPrefs.compactModel, saveChats: chatPrefs.value.history,
    maxAgents: chatPrefs.value.maxAgents, codeMode: chatPrefs.value.codeMode,
  });
  async function contextChange(next: typeof contextValue) {
    chatPrefs.set({ window: next.window, autoCompact: next.autoCompact, history: next.saveChats, maxAgents: next.maxAgents, codeMode: next.codeMode });
    if (next.compactModel !== chatPrefs.compactModel) onerror?.(await chatPrefs.setCompactModel(next.compactModel));
  }

  onMount(() => {
    void Promise.all([loadMemory(), loadSkills(), loadMcp(), loadCatalog(), loadChats(), chatPrefs.loadCompactModel()]);
    void modelStore.ensure();
    // an entry of memory sends here with ?open=<chat>&from=<line>
    const m = /[?&]open=([^&]+)(?:&from=(\d+))?/.exec(location.hash);
    if (m) void open(decodeURIComponent(m[1]!), Number(m[2] ?? 1));
  });
</script>

<div id="memory" class="part"><MemoryPanel {entries} loading={memLoading} error={memError} saveError={memSaveError} bind:scope={memScope} onadd={memAdd} onedit={memEdit} ontoggle={memToggle} onremove={memRemove} onopensource={openSource} /></div>
<div id="skills" class="part"><SkillsPanel {skills} loading={skLoading} error={skError} detail={skDetail} checking={skChecking} ontoggle={skToggle} onopen={skOpen} onclose={() => (skDetail = null)} oncheck={() => loadSkills(true)} /></div>
<div id="mcp" class="part"><McpPanel {servers} loading={mcpLoading} error={mcpError} checking={mcpChecking} saveError={mcpSaveError} ontoggle={mcpOnToggle} oncheck={(name) => loadMcp(true, name)} onremove={mcpOnRemove} onadd={mcpOnAdd} {catalog} {catalogLoading} {catalogError} {catalogAdding} oncatalogadd={mcpOnCatalogAdd} onimport={mcpOnImport} /></div>
<div id="plugins" class="part"><Plugins {onerror} onchanged={pluginsChanged} /></div>
<div id="context" class="part"><ContextPanel value={contextValue} models={modelNames} onchange={contextChange} /></div>
<div id="chats" class="part"><ChatsPanel {chats} {hits} bind:query {lines} {opened} loading={chLoading} error={chError} saving={chatPrefs.value.history} onsearch={search} onopen={open} onremove={removeChat} /></div>

<style>
  .part { min-width: 0; }
</style>
