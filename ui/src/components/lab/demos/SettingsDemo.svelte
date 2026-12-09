<script lang="ts">
  // settings sections in an 880px frame; the callbacks change the fixtures so add, edit, toggle and remove animate
  import { untrack } from "svelte";
  import type { ContextSettings, McpServerRow, MemoryEntry, SkillRow } from "../../../lib/uiTypes";
  import Segmented from "../../kit/Segmented.svelte";
  import ContextPanel from "../../settings/panels/ContextPanel.svelte";
  import McpPanel from "../../settings/panels/McpPanel.svelte";
  import MemoryPanel from "../../settings/panels/MemoryPanel.svelte";
  import SkillsPanel from "../../settings/panels/SkillsPanel.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";
  import { panelFromQuery } from "./panel";

  let { st }: { st: F.DemoState } = $props();
  const s0 = untrack(() => st);

  let panel = $state(panelFromQuery(["memory", "skills", "mcp", "context"], "memory"));
  $effect(() => {
    const q = new URLSearchParams(location.hash.split("?")[1] ?? "");
    q.set("p", panel);
    history.replaceState(null, "", `#/lab?${q.toString()}`);
  });

  const loading = s0 === "loading";
  const failure = s0 === "error" ? { message: "Ядро не отвечает. Проверь, что приложение запущено, и повтори", reason: "unreachable" } : null;

  let memory = $state<MemoryEntry[]>(s0 === "empty" ? [] : F.MEMORY);
  let memError = $state<string | null>(null);
  let nextId = 100;

  let skills = $state<SkillRow[]>(s0 === "empty" ? [] : s0 === "long" ? F.SKILLS_100 : F.SKILLS);
  let detail = $state<string | null>(null);
  let checking = $state(false);

  let servers = $state<McpServerRow[]>(s0 === "empty" ? [] : F.MCP);
  let mcpChecking = $state<string | null>(null);
  let mcpError = $state<string | null>(null);

  let ctx = $state<ContextSettings>(s0 === "other" ? { window: 0, autoCompact: false, compactModel: "retired/old-model", saveChats: false, maxAgents: 1, codeMode: false } : F.CTX_SETTINGS);

  const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
</script>

<div class="top">
  <Segmented
    label="Раздел"
    bind:value={panel}
    options={[
      { value: "memory", label: "Память" },
      { value: "skills", label: "Скиллы" },
      { value: "mcp", label: "MCP" },
      { value: "context", label: "Контекст" }
    ]}
  />
</div>

{#key panel}
  <Frame title="Раздел настроек" note={s0 === "error" ? "текст «запрещено» в записи памяти даёт ошибку ядра" : "колбэки меняют фикстуры"} kind="settings">
    {#snippet children(log)}
      {#if panel === "memory"}
        <MemoryPanel
          entries={memory}
          {loading}
          error={failure}
          saveError={memError}
          onadd={async (scope, text) => {
            log("onadd", scope, text);
            await wait(400);
            if (text.includes("запрещено")) { memError = "remember: в тексте похоже на секрет (пароль или ключ), запись не сохранена"; return false; }
            memError = null;
            memory = [{ id: `n${nextId++}`, scope, text, source: "user_said", quote: text, chat: "", message_id: -1, created_at: Date.now() / 1000, enabled: true }, ...memory];
            return true;
          }}
          onedit={async (id, text) => {
            log("onedit", id, text);
            await wait(300);
            if (text.includes("запрещено")) { memError = "remember: запись длиннее 500 символов"; return false; }
            memError = null;
            memory = memory.map((m) => (m.id === id ? { ...m, text } : m));
          }}
          ontoggle={(id, en) => { log("ontoggle", id, en); memory = memory.map((m) => (m.id === id ? { ...m, enabled: en } : m)); }}
          onremove={(id) => { log("onremove", id); memory = memory.filter((m) => m.id !== id); }}
          onopensource={(e) => log("onopensource", e.id, e.chat, e.message_id)}
        />
      {:else if panel === "skills"}
        <SkillsPanel
          {skills}
          {loading}
          error={failure}
          {detail}
          {checking}
          ontoggle={(name, en) => { log("ontoggle", name, en); skills = skills.map((s) => (s.name === name && s.status !== "shadowed" ? { ...s, status: en ? "on" : "off" } : s)); }}
          onopen={(name) => { log("onopen", name); detail = name === "pdf-tools" ? F.SKILL_TEXT : `---\nname: ${name}\n---\n# ${name}\n\n${"Текст скилла. ".repeat(80)}`; }}
          onclose={() => { log("onclose"); detail = null; }}
          oncheck={async () => { log("oncheck"); checking = true; await wait(1200); checking = false; }}
        />
      {:else if panel === "mcp"}
        <McpPanel
          {servers}
          {loading}
          error={failure}
          checking={mcpChecking}
          saveError={mcpError}
          ontoggle={(name, en) => { log("ontoggle", name, en); servers = servers.map((s) => (s.name === name ? { ...s, enabled: en, state: en ? "idle" : "off" } : s)); }}
          oncheck={async (name) => { log("oncheck", name); mcpChecking = name ?? "*"; await wait(1200); mcpChecking = null; }}
          onremove={(name) => { log("onremove", name); servers = servers.filter((s) => s.name !== name); }}
          onadd={async (spec) => {
            log("onadd", spec);
            await wait(500);
            if (spec.command === "fail") { mcpError = "mcp.json: файл занят другим процессом, повтори через секунду"; return false; }
            mcpError = null;
            if (spec.transport === "http" && spec.headers.some((h) => /auth|token|key/i.test(h.key) && !h.value.includes("${"))) {
              mcpError = `header ${spec.headers[0]!.key} looks like a secret, write \${VAR} (for example Bearer \${TOKEN}) and keep the value in your shell`;
              return false;
            }
            const http = spec.transport === "http";
            servers = [...servers, { name: spec.name, enabled: true, state: "idle", tools: null, schema_tokens: null, error: "", command: http ? spec.url : [spec.command, ...spec.args].join(" "), transport: spec.transport, url: spec.url, source: "user" }];
          }}
          catalog={F.MCP_CATALOG}
          oncatalogadd={(id) => log("oncatalogadd", id)}
          onimport={async (source, dryRun) => {
            log("onimport", source, dryRun);
            await wait(500);
            return { ok: true, result: { source, dry_run: dryRun, imported: ["linear", "sentry"], replaced: [], skipped: [{ name: "rea", reason: "already in mcp.json, use --replace" }], secrets: [{ server: "linear", field: "header Authorization", var: "MCP_LINEAR_AUTHORIZATION" }], warnings: [] } };
          }}
        />
      {:else}
        <ContextPanel value={ctx} models={F.MODELS} onchange={(next) => { log("onchange", next); ctx = next; }} />
      {/if}
    {/snippet}
  </Frame>
{/key}

<style>
  .top { margin-bottom: var(--space-5); }
</style>
