<script lang="ts">
  // settings > MCP: a card per server with its state dot, tool count and what its schemas would cost, the error of a
  // fallen server, check, switch and delete. "Добавить сервер" opens a sheet (stdio or http) with a live "будет запущено" line.
  // below the list: ready-made servers (McpCatalog) and the import from Claude Code and Codex (McpImport)
  import type { Failure, McpCatalogRow, McpImportOutcome, McpServerRow, McpServerSpecInput } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Confirm from "../../kit/Confirm.svelte";
  import CopyButton from "../../kit/CopyButton.svelte";
  import EmptyState from "../../kit/EmptyState.svelte";
  import Field from "../../kit/Field.svelte";
  import IconButton from "../../kit/IconButton.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Sheet from "../../kit/Sheet.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtInt, fmtK, plural } from "../../kit/format";
  import { enter, fold } from "../../kit/motion";
  import Segmented from "../../kit/Segmented.svelte";
  import McpCatalog from "./McpCatalog.svelte";
  import McpImport from "./McpImport.svelte";
  import Section from "./Section.svelte";
  import { joinArgs, splitArgs } from "./shell";

  type Result = boolean | void | Promise<boolean | void>;
  interface Props {
    servers: McpServerRow[];
    loading?: boolean;
    error?: Failure | null;
    checking?: string | null; // a server name, "*" for all, null when idle
    saveError?: string | null; // the core's refusal of the last add, word for word
    ontoggle: (name: string, enabled: boolean) => void;
    oncheck: (name: string | null) => void;
    onremove: (name: string) => void;
    onadd: (spec: McpServerSpecInput) => Result; // false keeps the sheet open
    catalog?: McpCatalogRow[];
    catalogLoading?: boolean;
    catalogError?: string | null;
    catalogAdding?: string | null;
    oncatalogadd?: (id: string) => void;
    onimport?: (source: "claude" | "codex", dryRun: boolean) => Promise<McpImportOutcome>;
  }
  let {
    servers, loading = false, error = null, checking = null, saveError = null, ontoggle, oncheck, onremove, onadd,
    catalog = [], catalogLoading = false, catalogError = null, catalogAdding = null, oncatalogadd = () => {}, onimport,
  }: Props = $props();

  // source of a server: "user" is this app's mcp.json, the rest comes from outside and is edited there
  const sourceLabel = (s: string) => (s === "user" ? "свой" : s === "project" ? "проект" : s.startsWith("plugin:") ? `плагин ${s.slice(7)}` : s);
  let importing = $state<"claude" | "codex" | null>(null);
  const STATE: Record<McpServerRow["state"], string> = { ok: "работает", down: "упал", idle: "не запущен", off: "выключен" };

  // the deferred schemas of all servers set the scale for the mini bars
  const maxSchema = $derived(Math.max(1, ...servers.map((s) => s.schema_tokens ?? 0)));

  // delete confirmation, one at a time
  let confirmFor = $state<string | null>(null);
  let trash: Record<string, HTMLButtonElement | null> = $state({});

  // ---- the add sheet
  let adding = $state(false);
  let name = $state("");
  let command = $state("");
  let transport = $state<"stdio" | "http">("stdio");
  let url = $state("");
  let headers = $state<{ key: string; value: string; id: number }[]>([]);
  let argLine = $state("");
  let env = $state<{ key: string; value: string; id: number }[]>([]);
  let timeout = $state("30");
  let saving = $state(false);
  let tried = $state(false);
  let envId = 0;

  const NAME_RE = /^[A-Za-z0-9_-]{1,40}$/;
  const args = $derived(splitArgs(argLine));
  const nameError = $derived(
    !tried && !name ? null : !name ? "Нужно имя" : !NAME_RE.test(name) ? "Только латиница, цифры, _ и -, до 40 символов" : servers.some((s) => s.name === name) ? "Сервер с таким именем уже есть" : null
  );
  const cmdError = $derived(tried && transport === "stdio" && !command.trim() ? "Нужна команда запуска" : null);
  const urlError = $derived(tried && transport === "http" && !/^https?:\/\/[^/\s]+/.test(url.trim()) ? "Адрес должен начинаться с http:// или https://" : null);
  const timeoutN = $derived(Number(timeout));
  const timeoutError = $derived(!Number.isInteger(timeoutN) || timeoutN < 1 || timeoutN > 600 ? "От 1 до 600 секунд" : null);
  const preview = $derived(transport === "http" ? url.trim() || "…" : joinArgs([command.trim() || "…", ...args]));

  function openAdd() {
    name = command = argLine = url = "";
    transport = "stdio";
    env = [];
    headers = [];
    timeout = "30";
    tried = false;
    adding = true;
  }
  async function submit() {
    tried = true;
    if (nameError || cmdError || urlError || timeoutError || !name) return;
    if (transport === "http" && !url.trim()) return;
    saving = true;
    const ok = await onadd({
      name,
      transport,
      command: transport === "stdio" ? command.trim() : "",
      args: transport === "stdio" ? args : [],
      env: transport === "stdio" ? env.filter((e) => e.key.trim()).map((e) => ({ key: e.key.trim(), value: e.value })) : [],
      url: transport === "http" ? url.trim() : "",
      headers: transport === "http" ? headers.filter((h) => h.key.trim()).map((h) => ({ key: h.key.trim(), value: h.value })) : [],
      timeout: timeoutN
    });
    saving = false;
    if (ok !== false) adding = false;
  }
</script>

<Section title="MCP" subtitle="Внешние серверы инструментов. Схемы не лежат в контексте, агент ищет их по запросу">
  {#snippet actions()}
    <Button icon="plus" disabled={!onimport} onclick={() => (importing = "claude")}>Из Claude Code</Button>
    <Button icon="plus" disabled={!onimport} onclick={() => (importing = "codex")}>Из Codex</Button>
    <Button icon="refresh" loading={checking === "*"} disabled={servers.length === 0} onclick={() => oncheck(null)}>Проверить все</Button>
    <Button variant="primary" icon="plus" onclick={openAdd}>Добавить сервер</Button>
  {/snippet}

  {#if error}<Notice tone="danger" title="Список серверов не загрузился.">{error.message}</Notice>{/if}

  {#if loading}
    {#each [0, 1] as i (i)}
      <div class="card sk"><Skeleton width="120px" height="14px" /><Skeleton width="60%" height="10px" /><Skeleton width="40%" height="10px" /></div>
    {/each}
  {:else if servers.length === 0}
    <div class="card">
      <EmptyState compact icon="plug" title="Серверов нет" text="Подключи сервер, и агент найдёт его инструменты через tool_search.">
        {#snippet action()}<Button icon="plus" onclick={openAdd}>Добавить сервер</Button>{/snippet}
      </EmptyState>
    </div>
  {:else}
    {#each servers as s, i (s.name)}
      <div class="k-fold" in:enter={{ y: 12, delay: Math.min(i, 7) }} out:fold>
        <div>
          <article class="card srv" class:off={!s.enabled}>
            <header class="top">
              <span class="dot ms-{s.state}" class:m-live={s.state === "ok"} title={STATE[s.state]}></span>
              <div class="id">
                <h3 class="name">{s.name}{#if s.source === "plugin"} <Chip size="sm">плагин</Chip>{/if}</h3>
                <p class="cmd" title={s.command}>{s.command}</p>
              </div>
              <span class="tags"><Chip mono>{s.transport}</Chip><Chip tone={s.source === "user" ? "neutral" : "info"} title="Откуда сервер">{sourceLabel(s.source)}</Chip></span>
              <span class="st ms-{s.state}">{STATE[s.state]}</span>
            </header>
            <div class="nums">
              <span>{s.tools === null ? "инструменты появятся после первого запуска" : `${fmtInt(s.tools)} ${plural(s.tools, "инструмент", "инструмента", "инструментов")}`}</span>
              {#if s.schema_tokens !== null}
                <span class="ctx">в контексте 0 · отложено {fmtK(s.schema_tokens)}</span>
                <span class="mini" title="Сколько стоили бы все схемы сервера в контексте"><span class="x-fill" style:transform="scaleX({s.schema_tokens / maxSchema})"></span></span>
              {/if}
            </div>
            {#if s.state === "down" && s.error}
              <div class="x-err">
                <pre>{s.error}</pre>
                <CopyButton text={s.error} />
              </div>
            {/if}
            <footer class="acts">
              <Button size="sm" icon="refresh" loading={checking === s.name} disabled={!s.enabled} onclick={() => oncheck(s.name)}>Проверить</Button>
              {#if s.source === "user"}
                <span class="sw"><Toggle label="Сервер {s.name}" checked={s.enabled} onchange={(v) => ontoggle(s.name, v)} /><span>{s.enabled ? "включён" : "выключен"}</span></span>
                <span class="sp"></span>
                <IconButton bind:el={trash[s.name]} icon="trash" label="Удалить сервер" tone="danger" aria-expanded={confirmFor === s.name} onclick={() => (confirmFor = confirmFor === s.name ? null : s.name)} />
              {:else if s.source === "plugin"}
                <span class="sp"></span>
                <span class="ext">Включается вместе с плагином, раздел «Плагины»</span>
              {:else}
                <span class="sp"></span>
                <span class="ext">Правится в источнике, здесь только проверка</span>
              {/if}
            </footer>
          </article>
        </div>
      </div>
    {/each}
  {/if}

  <McpCatalog {catalog} loading={catalogLoading} error={catalogError} adding={catalogAdding} onadd={oncatalogadd} />
</Section>

{#if onimport}<McpImport source={importing} run={onimport} onclose={() => (importing = null)} />{/if}

<Confirm
  open={confirmFor !== null}
  anchor={confirmFor ? trash[confirmFor] : null}
  text="Запись сервера пропадёт из mcp.json. Сам пакет останется на диске."
  action="Удалить"
  onconfirm={() => confirmFor && onremove(confirmFor)}
  onclose={() => (confirmFor = null)}
/>

<Sheet open={adding} title="Новый сервер" subtitle={transport === "stdio" ? "Приложение запустит команду и будет говорить с ней по MCP" : "Приложение подключится по адресу, секреты берутся из оболочки"} width={600} onclose={() => (adding = false)}>
  <Segmented label="Тип сервера" options={[{ value: "stdio", label: "Команда (stdio)" }, { value: "http", label: "Адрес (http)" }]} bind:value={transport} />
  <div class="two">
    <Field label="Имя" mono placeholder="rea" bind:value={name} error={nameError} autofocus />
    <Field label="Таймаут, с" mono type="number" bind:value={timeout} error={tried ? timeoutError : null} />
  </div>
  {#if transport === "http"}
    <Field label="Адрес" mono placeholder="https://example.com/mcp" bind:value={url} error={urlError} />
    <div class="env">
      <div class="envhead">
        <span class="x-lbl">Заголовки</span>
        <Button size="sm" variant="ghost" icon="plus" onclick={() => (headers = [...headers, { key: "", value: "", id: ++envId }])}>Добавить</Button>
      </div>
      {#each headers as h, i (h.id)}
        <div class="x-kv k-fold" in:fold out:fold>
          <div class="kvin">
            <input class="k" placeholder="Authorization" aria-label="Имя заголовка {i + 1}" bind:value={h.key} />
            <input class="v" placeholder={"Bearer ${TOKEN}"} aria-label="Значение заголовка {i + 1}" bind:value={h.value} />
            <IconButton icon="x" label="Убрать заголовок" tip="none" onclick={() => (headers = headers.filter((x) => x.id !== h.id))} />
          </div>
        </div>
      {/each}
      <p class="x-hint">Секрет пиши как <code>{"Bearer ${VAR}"}</code>: значение придёт из оболочки. Ключ прямо в значении ядро не примет.</p>
    </div>
  {:else}
  <Field label="Команда" mono placeholder="npx" bind:value={command} error={cmdError} />
  <Field label="Аргументы" mono placeholder="-y rea-agents@6.5.0 mcp" hint="Одной строкой, пробелы разделяют, кавычки группируют" bind:value={argLine} />
  <div class="env">
    <div class="envhead">
      <span class="x-lbl">Переменные окружения</span>
      <Button size="sm" variant="ghost" icon="plus" onclick={() => (env = [...env, { key: "", value: "", id: ++envId }])}>Добавить</Button>
    </div>
    {#each env as e, i (e.id)}
      <div class="x-kv k-fold" in:fold out:fold>
        <div class="kvin">
          <input class="k" placeholder="KEY" aria-label="Имя переменной {i + 1}" bind:value={e.key} />
          <input class="v" placeholder={"${KEY}"} aria-label="Значение переменной {i + 1}" bind:value={e.value} />
          <IconButton icon="x" label="Убрать переменную" tip="none" onclick={() => (env = env.filter((x) => x.id !== e.id))} />
        </div>
      </div>
    {/each}
    <p class="x-hint">Пиши <code>{"${VAR}"}</code>: значение подставится из оболочки, секрет останется там, а не в файле.</p>
  </div>
  {/if}
  <div class="x-preview" aria-live="polite">
    <span class="x-lbl">{transport === "http" ? "будет подключено:" : "будет запущено:"}</span>
    <code>{preview}</code>
  </div>
  {#if saveError}<Notice tone="danger">{saveError}</Notice>{/if}
  {#snippet actions()}
    <Button variant="ghost" onclick={() => (adding = false)}>Отмена</Button>
    <Button variant="primary" loading={saving} onclick={submit}>Добавить сервер</Button>
  {/snippet}
</Sheet>

<style>
  .card { padding: var(--space-4) var(--space-5); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); min-width: 0; }
  .sk { display: flex; flex-direction: column; gap: var(--space-2); }
  .srv { display: flex; flex-direction: column; gap: var(--space-3); transition: opacity var(--dur-base) var(--ease-standard); }
  .srv.off .top, .srv.off .nums { opacity: 0.6; }
  .top { display: flex; align-items: flex-start; gap: var(--space-3); }
  .dot { flex: none; width: 9px; height: 9px; margin-top: 6px; border-radius: 50%; color: var(--success); background: var(--success); }
  .dot.ms-down { color: var(--danger); background: var(--danger); }
  .dot.ms-idle { color: var(--text-faint); background: var(--text-faint); }
  .dot.ms-off { background: transparent; border: 1.5px dashed var(--text-faint); }
  /* the ok pulse stays soft: m-live at a third of its strength */
  .dot.m-live::before, .dot.m-live::after { opacity: 0.35; }
  .id { flex: 1; min-width: 0; }
  .name { margin: 0; font: 600 14px / 1.4 var(--font-sans); }
  .cmd { margin: 2px 0 0; color: var(--text-muted); font: 400 var(--fs-xs) / 1.4 var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tags { flex: none; display: inline-flex; gap: var(--space-1); }
  .ext { color: var(--text-muted); font-size: var(--fs-xs); }
  .st { flex: none; font-size: var(--fs-xs); color: var(--text-muted); }
  .st.ms-ok { color: var(--success); }
  .st.ms-down { color: var(--danger); }
  .nums { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; padding-left: 21px; color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .ctx { color: var(--text-muted); }
  .mini { width: 120px; height: 3px; border-radius: 2px; background: var(--surface-sunken); overflow: hidden; transform-origin: left center; animation: m-draw var(--dur-slower) var(--ease-out) both; }
  .x-fill { display: block; height: 100%; background: var(--mark-warn); transform-origin: left center; transition: transform var(--dur-slow) var(--ease-out); }
  .x-err { display: flex; align-items: flex-start; gap: var(--space-2); margin-left: 21px; padding: var(--space-2) var(--space-1) var(--space-2) var(--space-3); border-radius: var(--radius-sm); background: var(--danger-soft); }
  .x-err pre { flex: 1; min-width: 0; margin: 0; max-height: 160px; overflow: auto; color: var(--danger); font: 400 var(--fs-xs) / 1.55 var(--font-mono); white-space: pre-wrap; overflow-wrap: anywhere; }
  .acts { display: flex; align-items: center; gap: var(--space-3); padding-left: 21px; }
  .sw { display: inline-flex; align-items: center; gap: var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  .sp { flex: 1; }
  .two { display: grid; grid-template-columns: 1fr 140px; gap: var(--space-3); }
  .env { display: flex; flex-direction: column; gap: 6px; }
  .envhead { display: flex; align-items: center; justify-content: space-between; }
  .x-lbl { font: 500 var(--fs-xs) / 1.3 var(--font-sans); }
  .kvin { display: grid; grid-template-columns: 180px 1fr 28px; gap: 6px; align-items: center; padding: 1px; }
  .kvin input {
    height: 30px;
    min-width: 0;
    padding: 0 var(--space-2);
    border: 1px solid var(--border-strong);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    color: var(--text);
    font: 400 var(--fs-xs) / 1 var(--font-mono);
    outline: none;
  }
  .kvin input:focus { border-color: var(--focus); box-shadow: var(--ring); }
  .x-hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  code { font-family: var(--font-mono); font-size: 0.95em; }
  .x-preview { display: flex; gap: var(--space-2); align-items: baseline; padding: var(--space-2) var(--space-3); border-radius: var(--radius-sm); background: var(--surface-sunken); min-width: 0; }
  .x-preview .x-lbl { flex: none; color: var(--text-muted); font-weight: 400; }
  .x-preview code { min-width: 0; overflow-wrap: anywhere; font-size: var(--fs-xs); }
</style>
