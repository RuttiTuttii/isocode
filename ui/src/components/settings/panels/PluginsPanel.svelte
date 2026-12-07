<script lang="ts">
  // settings > Плагины: marketplaces on top, then the plugins (installed or on offer) with a filter, a drawer with what a plugin brings,
  // and a sheet that takes marketplaces over from Claude Code. a plugin with mcp servers says that they start programs on this computer,
  // in its row and in a confirmation before it is switched on. progress and errors come from the data holder (settings/Plugins.svelte)
  import { shortError } from "../../../lib/coreWire";
  import type { Failure, ImportRow, MarketplaceRow, PluginImport, PluginRow } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Confirm from "../../kit/Confirm.svelte";
  import Drawer from "../../kit/Drawer.svelte";
  import EmptyState from "../../kit/EmptyState.svelte";
  import Field from "../../kit/Field.svelte";
  import Icon from "../../kit/Icon.svelte";
  import IconButton from "../../kit/IconButton.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Segmented from "../../kit/Segmented.svelte";
  import Sheet from "../../kit/Sheet.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import Spinner from "../../kit/Spinner.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtInt, plural } from "../../kit/format";
  import Card from "./Card.svelte";
  import Section from "./Section.svelte";

  interface Props {
    markets: MarketplaceRow[];
    installed: PluginRow[];
    available: PluginRow[];
    loading?: boolean;
    error?: Failure | null;
    busy: Record<string, string>; // key -> what is going on, keys are plugin ids and "market:NAME"
    opError?: string | null; // the core's refusal of the last action, word for word
    detail: PluginRow | null;
    detailLoading?: boolean;
    importResult: PluginImport | null;
    importBusy: "preview" | "run" | null;
    importError: string | null;
    onaddmarket: (source: string) => Promise<string | null>; // the refusal or null
    onupdate: (name: string | null) => void;
    onremovemarket: (name: string) => void;
    oninstall: (plugin: string) => void;
    onswitch: (plugin: string, on: boolean) => void;
    onuninstall: (plugin: string) => void;
    onopen: (plugin: string) => void;
    onclosedetail: () => void;
    onimportpreview: (withPlugins: boolean) => void;
    onimportrun: (withPlugins: boolean) => void;
    onimportreset: () => void;
  }
  let {
    markets, installed, available, loading = false, error = null, busy, opError = null, detail, detailLoading = false, importResult, importBusy, importError,
    onaddmarket, onupdate, onremovemarket, oninstall, onswitch, onuninstall, onopen, onclosedetail, onimportpreview, onimportrun, onimportreset,
  }: Props = $props();

  const KIND = { github: "GitHub", git: "git", directory: "папка" } as const;
  const PAGE = 40;
  const TRUST = "MCP-серверы плагина запускают программы на этом компьютере";

  // ---- the list: tab, marketplace filter, search
  let tab = $state<"installed" | "available">("installed");
  let market = $state("");
  let query = $state("");
  let shown = $state(PAGE);

  const matches = (p: PluginRow) => (!market || p.marketplace === market) && (!query.trim() || `${p.name} ${p.description}`.toLowerCase().includes(query.trim().toLowerCase()));
  const rowsInstalled = $derived(installed.filter(matches));
  const rowsAvailable = $derived(available.filter(matches));
  const rows = $derived(tab === "installed" ? rowsInstalled : rowsAvailable);
  const marketOptions = $derived([{ value: "", label: "Все маркетплейсы" }, ...markets.map((m) => ({ value: m.name, label: m.name }))]);
  $effect(() => {
    void [tab, market, query];
    shown = PAGE;
  });

  const stamp = (iso: string) => iso.slice(0, 10);
  const mcpCount = (p: PluginRow) => p.mcp_servers.length;
  const busyAny = $derived(Object.keys(busy).length > 0);
  const marketBusy = $derived(busy["market:*"] ?? null);

  // ---- confirmations: delete a marketplace, delete a plugin, switch on a plugin with mcp servers
  let confirmMarket = $state<string | null>(null);
  let confirmPlugin = $state<string | null>(null);
  let confirmOn = $state<string | null>(null);
  let anchors: Record<string, HTMLElement | null> = $state({});
  let btns: Record<string, HTMLButtonElement | null> = $state({});
  // a cancelled switch must not stay on: the toggle is drawn again
  let flips = $state<Record<string, number>>({});

  // Confirm calls onclose and then onconfirm from one click, so the id is kept apart and a cancel is judged one microtask later
  let asked: string | null = null;
  let confirmed: string | null = null;
  function wantSwitch(p: PluginRow, on: boolean) {
    if (on && mcpCount(p) > 0) confirmOn = asked = p.plugin;
    else onswitch(p.plugin, on);
  }
  function cancelSwitch() {
    const id = asked;
    confirmOn = null;
    if (!id) return;
    queueMicrotask(() => {
      if (confirmed === id) confirmed = null;
      else flips = { ...flips, [id]: (flips[id] ?? 0) + 1 };
    });
  }
  function confirmSwitch() {
    if (!asked) return;
    confirmed = asked;
    onswitch(asked, true);
  }
  const confirmOnRow = $derived(installed.find((p) => p.plugin === confirmOn) ?? null);

  // ---- add a marketplace
  let adding = $state(false);
  let source = $state("");
  let addError = $state<string | null>(null);
  const addBusy = $derived(busy["market:add"] ?? null);

  function openAdd() {
    source = "";
    addError = null;
    adding = true;
  }
  async function submitAdd() {
    if (!source.trim() || addBusy) return;
    addError = null;
    const err = await onaddmarket(source.trim());
    if (err) addError = err;
    else adding = false;
  }

  // ---- import from Claude Code: a dry run first, the person confirms what it showed
  let importing = $state(false);
  let withPlugins = $state(false);
  const importDone = $derived(importResult !== null && !importResult.dry_run);
  const wouldDo = $derived(importResult?.rows.filter((r) => r.status === "would_add" || r.status === "would_install").length ?? 0);
  const IMPORT_STATUS: Record<ImportRow["status"], { text: string; tone: "ok" | "neutral" | "danger" | "info" | "warn" }> = {
    added: { text: "добавлен", tone: "ok" }, exists: { text: "уже есть", tone: "neutral" }, would_add: { text: "будет добавлен", tone: "info" },
    installed: { text: "установлен, выключен", tone: "ok" }, would_install: { text: "будет установлен выключенным", tone: "info" },
    skipped: { text: "пропущен", tone: "warn" }, error: { text: "ошибка", tone: "danger" },
  };

  function openImport() {
    withPlugins = false;
    onimportreset();
    importing = true;
    onimportpreview(false);
  }
  function closeImport() {
    importing = false;
    onimportreset();
  }
  function setWithPlugins(v: boolean) {
    withPlugins = v;
    onimportpreview(v);
  }
</script>

<Section title="Плагины" subtitle="Скиллы, команды и MCP-серверы из маркетплейсов в формате Claude Code и Codex">
  {#snippet actions()}
    <Button icon="arrow-down" onclick={openImport}>Импорт из Claude Code</Button>
    <Button icon="refresh" loading={marketBusy !== null} disabled={markets.length === 0} onclick={() => onupdate(null)}>Обновить все</Button>
    <Button variant="primary" icon="plus" onclick={openAdd}>Добавить маркетплейс</Button>
  {/snippet}

  {#if error}<Notice tone="danger" title="Плагины не загрузились.">{shortError(error.message)}</Notice>{/if}
  {#if opError}<Notice tone="danger" title="Не получилось.">{shortError(opError)}</Notice>{/if}

  <Card flush>
    {#if loading}
      {#each [0, 1] as i (i)}
        <div class="sk"><Skeleton width="160px" height="13px" /><Skeleton width="60%" height="10px" /></div>
      {/each}
    {:else if markets.length === 0}
      <EmptyState compact icon="plug" title="Маркетплейсов нет" text="Добавь репозиторий вида owner/repo, адрес git или папку на этом компьютере.">
        {#snippet action()}<Button icon="plus" onclick={openAdd}>Добавить маркетплейс</Button>{/snippet}
      </EmptyState>
    {:else}
      <ul class="list">
        {#each markets as m, i (m.name)}
          {@const working = busy[`market:${m.name}`] ?? busy["market:*"]}
          <li class="mrow m-rise" style:--i={Math.min(i, 7)}>
            <div class="x-main">
              <div class="x-line">
                <span class="name">{m.name}</span>
                <Chip>{KIND[m.kind]}</Chip>
                <Chip mono>{fmtInt(m.plugins)} {plural(m.plugins, "плагин", "плагина", "плагинов")}</Chip>
              </div>
              <p class="x-desc mono" title={m.source}>{m.source}</p>
              <p class="meta">
                {[m.updated ? `обновлён ${stamp(m.updated)}` : "", m.commit.slice(0, 7)].filter(Boolean).join(" · ")}
              </p>
              {#if m.error}<p class="x-err"><span title={m.error}>{shortError(m.error)}</span></p>{/if}
            </div>
            <div class="state">
              {#if working}
                <span class="prog"><Spinner size={13} />{working}</span>
              {:else}
                <IconButton icon="refresh" label="Обновить маркетплейс" disabled={m.kind === "directory"} onclick={() => onupdate(m.name)} />
                <IconButton bind:el={btns[`m:${m.name}`]} icon="trash" label="Удалить маркетплейс" tone="danger" aria-expanded={confirmMarket === m.name} onclick={() => (confirmMarket = confirmMarket === m.name ? null : m.name)} />
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>

  <div class="bar">
    <Segmented
      label="Какие плагины показать"
      size="sm"
      bind:value={tab}
      options={[
        { value: "installed", label: "Установленные", count: installed.length },
        { value: "available", label: "Доступные", count: available.length },
      ]}
    />
    <div class="filters">
      {#if markets.length > 1}<Field kind="select" options={marketOptions} bind:value={market} />{/if}
      <Field placeholder="Поиск по названию и описанию" bind:value={query} />
    </div>
  </div>

  <Card flush>
    {#if loading}
      {#each [0, 1, 2] as i (i)}
        <div class="sk"><Skeleton width="140px" height="13px" /><Skeleton width="70%" height="10px" /></div>
      {/each}
    {:else if rows.length === 0}
      {#if tab === "installed" && installed.length === 0}
        <EmptyState compact icon="plug" title="Плагинов не установлено" text="Открой «Доступные» и поставь нужный. Установка ничего не запускает, плагин остаётся выключенным." />
      {:else}
        <EmptyState compact icon="search" title="Ничего не нашлось" text="Смени маркетплейс или поисковую строку." />
      {/if}
    {:else}
      <ul class="list">
        {#each rows.slice(0, shown) as p (p.plugin)}
          {@const working = busy[p.plugin]}
          <li class="row" class:off={tab === "installed" && !p.enabled}>
            <div class="x-main">
              <div class="x-line">
                <button type="button" class="name btn" onclick={() => onopen(p.plugin)}>{p.name}</button>
                {#if p.version}<Chip mono>{p.version}</Chip>{/if}
                <Chip>{p.marketplace}</Chip>
                {#if p.missing}<Chip tone="danger" icon="alert">копия пропала, поставь заново</Chip>{/if}
              </div>
              {#if p.description}<p class="x-desc">{p.description}</p>{/if}
              {#if tab === "installed"}
                <p class="meta">
                  {fmtInt(p.skills.length)} {plural(p.skills.length, "скилл", "скилла", "скиллов")} · {fmtInt(p.commands.length)} {plural(p.commands.length, "команда", "команды", "команд")} · {fmtInt(mcpCount(p))} {plural(mcpCount(p), "MCP-сервер", "MCP-сервера", "MCP-серверов")}
                </p>
                {#if mcpCount(p) > 0}<p class="trust"><Icon name="shield" size={13} />{TRUST}</p>{/if}
              {:else if !p.supported}
                <p class="x-err"><span title={p.reason}>{shortError(p.reason)}</span></p>
              {/if}
            </div>
            <div class="state">
              {#if working}
                <span class="prog"><Spinner size={13} />{working}</span>
              {:else if tab === "installed"}
                {#key `${p.plugin}:${flips[p.plugin] ?? 0}`}
                  <span class="sw" bind:this={anchors[`t:${p.plugin}`]}>
                    <Toggle label="Плагин {p.name}" checked={p.enabled} onchange={(v) => wantSwitch(p, v)} /><span>{p.enabled ? "включён" : "выключен"}</span>
                  </span>
                {/key}
                <IconButton bind:el={btns[`d:${p.plugin}`]} icon="trash" label="Удалить плагин" tone="danger" aria-expanded={confirmPlugin === p.plugin} onclick={() => (confirmPlugin = confirmPlugin === p.plugin ? null : p.plugin)} />
              {:else if p.installed}
                <Chip tone="ok" icon="check">установлен</Chip>
              {:else if !p.supported}
                <Chip tone="warn" dashed>не ставится</Chip>
              {:else}
                <Button size="sm" icon="arrow-down" onclick={() => oninstall(p.plugin)}>Установить</Button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
      {#if rows.length > shown}
        <div class="more"><Button variant="ghost" size="sm" onclick={() => (shown += PAGE)}>Показать ещё {Math.min(PAGE, rows.length - shown)}, осталось {fmtInt(rows.length - shown)}</Button></div>
      {/if}
    {/if}
  </Card>
  {#if busyAny}<p class="hint">Операции с git идут по одной, остальные настройки работают как обычно.</p>{/if}
</Section>

<Confirm
  open={confirmMarket !== null}
  anchor={confirmMarket ? btns[`m:${confirmMarket}`] : null}
  text="Клон маркетплейса удалится. Уже установленные из него плагины останутся."
  action="Удалить"
  onconfirm={() => confirmMarket && onremovemarket(confirmMarket)}
  onclose={() => (confirmMarket = null)}
/>
<Confirm
  open={confirmPlugin !== null}
  anchor={confirmPlugin ? btns[`d:${confirmPlugin}`] : null}
  text="Копия плагина удалится из кэша. Скиллы и MCP-серверы плагина пропадут из списков."
  action="Удалить"
  onconfirm={() => confirmPlugin && onuninstall(confirmPlugin)}
  onclose={() => (confirmPlugin = null)}
/>
<Confirm
  open={confirmOn !== null}
  anchor={confirmOn ? anchors[`t:${confirmOn}`] : null}
  text="{confirmOnRow ? `${confirmOnRow.name}: ` : ''}{TRUST}. Включить?"
  action="Включить"
  danger={false}
  onconfirm={confirmSwitch}
  onclose={cancelSwitch}
/>

<Sheet open={adding} title="Новый маркетплейс" subtitle="Репозиторий клонируется целиком, ничего из него не запускается" width={560} onclose={() => !addBusy && (adding = false)}>
  <Field
    label="Источник"
    mono
    placeholder="anthropics/claude-plugins-official"
    hint="owner/repo на GitHub, адрес git (после # можно указать ветку или тег) или папка на этом компьютере"
    bind:value={source}
    disabled={addBusy !== undefined}
    onkeydown={(e) => e.key === "Enter" && void submitAdd()}
    autofocus
  />
  {#if addBusy}<Notice tone="info"><span class="prog"><Spinner size={13} />Клонирую репозиторий, это может занять до минуты. Можно закрыть настройки, клон дойдёт до конца.</span></Notice>{/if}
  {#if addError}<Notice tone="danger"><span title={addError}>{shortError(addError)}</span></Notice>{/if}
  {#snippet actions()}
    <Button variant="ghost" disabled={addBusy !== undefined} onclick={() => (adding = false)}>Отмена</Button>
    <Button variant="primary" loading={addBusy !== undefined} disabled={!source.trim()} onclick={submitAdd}>Добавить</Button>
  {/snippet}
</Sheet>

<Sheet open={importing} title="Импорт из Claude Code" subtitle="Читаются маркетплейсы и список плагинов из ~/.claude, туда ничего не пишется" width={620} onclose={closeImport}>
  <div class="opt">
    <Toggle label="Поставить и плагины, включённые в Claude Code" checked={withPlugins} disabled={importBusy !== null || importDone} onchange={setWithPlugins} />
    <span>Поставить и плагины, включённые в Claude Code. Они останутся выключенными, пока ты не включишь их сам.</span>
  </div>
  {#if importBusy === "preview"}
    <p class="prog pad"><Spinner size={13} />Смотрю, что есть в Claude Code…</p>
  {:else if importError}
    <Notice tone="danger"><span title={importError}>{shortError(importError)}</span></Notice>
  {:else if importResult}
    {#if importDone}<Notice tone="ok">Готово.{withPlugins ? " Плагины выключены, включи нужные в списке." : ""}</Notice>{:else}<p class="hint">Так будет. Пока ничего не изменено.</p>{/if}
    {#if importResult.rows.length === 0}
      <p class="hint">Импортировать нечего.</p>
    {:else}
      <ul class="irows">
        {#each importResult.rows as r (r.kind + r.name)}
          {@const s = IMPORT_STATUS[r.status]}
          <li>
            <span class="iname"><Chip size="sm">{r.kind === "marketplace" ? "маркетплейс" : "плагин"}</Chip><span class="mono">{r.name}</span></span>
            <Chip tone={s.tone}>{s.text}</Chip>
            {#if r.reason}<span class="why" title={r.reason}>{shortError(r.reason, 140)}</span>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  {/if}
  {#if importBusy === "run"}<Notice tone="info"><span class="prog"><Spinner size={13} />Клонирую маркетплейсы и ставлю плагины, это может занять несколько минут.</span></Notice>{/if}
  {#snippet actions()}
    {#if importDone}
      <Button variant="primary" onclick={closeImport}>Готово</Button>
    {:else}
      <Button variant="ghost" disabled={importBusy === "run"} onclick={closeImport}>Отмена</Button>
      <Button variant="primary" loading={importBusy === "run"} disabled={importBusy !== null || wouldDo === 0} onclick={() => onimportrun(withPlugins)}>Импортировать{wouldDo ? ` (${wouldDo})` : ""}</Button>
    {/if}
  {/snippet}
</Sheet>

<Drawer open={detail !== null} title={detail?.name ?? "Плагин"} subtitle={detail?.plugin} width={460} onclose={onclosedetail}>
  {#if detail}
    {#if detail.description}<p class="dd">{detail.description}</p>{/if}
    <dl class="facts">
      {#if detail.version}<dt>Версия</dt><dd class="mono">{detail.version}</dd>{/if}
      {#if detail.author}<dt>Автор</dt><dd>{detail.author}</dd>{/if}
      <dt>Маркетплейс</dt><dd>{detail.marketplace}</dd>
      <dt>Состояние</dt><dd>{detail.installed ? (detail.enabled ? "установлен, включён" : "установлен, выключен") : detail.supported ? "не установлен" : "не ставится"}</dd>
    </dl>
    {#if !detail.supported}<Notice tone="warn"><span title={detail.reason}>{shortError(detail.reason)}</span></Notice>{/if}
    {#each detail.warnings as w (w)}<Notice tone="warn">{shortError(w)}</Notice>{/each}
    {#if detail.installed}
      <h4>Что приносит</h4>
      <div class="part">
        <span class="lbl">Скиллы</span>
        {#if detail.skills.length}<ul class="items">{#each detail.skills as s (s)}<li class="mono">{s}</li>{/each}</ul>{:else}<span class="none">нет</span>{/if}
      </div>
      <div class="part">
        <span class="lbl">Команды</span>
        {#if detail.commands.length}<ul class="items">{#each detail.commands as c (c)}<li class="mono">/{c}</li>{/each}</ul>{:else}<span class="none">нет</span>{/if}
      </div>
      <div class="part">
        <span class="lbl">MCP-серверы</span>
        {#if detail.mcp_servers.length}
          <ul class="items">
            {#each detail.mcp_servers as s (s)}
              <li><span class="mono">{s}</span>{#if detail.mcp_commands[s]}<code class="cmdline">{detail.mcp_commands[s]}</code>{:else if detailLoading}<span class="none">команда загружается…</span>{/if}</li>
            {/each}
          </ul>
          <p class="trust"><Icon name="shield" size={13} />{TRUST}</p>
        {:else}<span class="none">нет</span>{/if}
      </div>
      {#if detail.hooks || detail.agents > 0}
        <div class="part">
          <span class="lbl">Не поддерживается пока</span>
          <ul class="items">
            {#if detail.hooks}<li>хуки: не поддерживается пока</li>{/if}
            {#if detail.agents > 0}<li>агенты ({detail.agents}): не поддерживается пока</li>{/if}
          </ul>
        </div>
      {/if}
    {:else if detail.supported}
      <p class="hint">Что внутри плагина, станет видно после установки. Установка ничего не запускает.</p>
    {/if}
  {/if}
  {#snippet actions()}
    {#if detail && !detail.installed && detail.supported}
      <Button variant="primary" icon="arrow-down" loading={busy[detail.plugin] !== undefined} onclick={() => detail && oninstall(detail.plugin)}>Установить</Button>
    {/if}
    <Button onclick={onclosedetail}>Закрыть</Button>
  {/snippet}
</Drawer>

<style>
  .list { list-style: none; margin: 0; padding: 0; }
  .row, .mrow {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-3) var(--space-5);
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .row + .row, .mrow + .mrow { border-top: 1px solid var(--border); }
  .row:hover, .mrow:hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .x-main { min-width: 0; }
  .x-line { display: flex; align-items: center; gap: var(--space-2); min-width: 0; flex-wrap: wrap; }
  .name { font: 600 var(--fs-sm) / 1.4 var(--font-mono); color: var(--text); }
  .name.btn { padding: 0; border: 0; background: none; text-align: left; cursor: pointer; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }
  .name.btn:hover { color: var(--accent-text); }
  .name.btn:focus-visible { box-shadow: var(--ring); }
  .off .name, .off .x-desc { color: var(--text-muted); }
  .x-desc {
    margin: 4px 0 0;
    color: var(--text-muted);
    font-size: var(--fs-xs);
    line-height: var(--lh-body);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  .x-desc.mono { font-family: var(--font-mono); display: block; white-space: nowrap; text-overflow: ellipsis; }
  .meta { margin: 3px 0 0; color: var(--text-muted); font-size: var(--fs-2xs); font-variant-numeric: tabular-nums; }
  .x-err { margin: 4px 0 0; color: var(--danger); font: 400 var(--fs-xs) / var(--lh-body) var(--font-mono); overflow-wrap: anywhere; }
  .trust { display: flex; align-items: center; gap: 6px; margin: 4px 0 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .state { display: flex; align-items: center; justify-content: flex-end; gap: var(--space-3); min-width: 150px; }
  .sw { display: inline-flex; align-items: center; gap: var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  .prog { display: inline-flex; align-items: center; gap: var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  .pad { padding: var(--space-3) 0; }
  .sk { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4) var(--space-5); }
  .sk + .sk { border-top: 1px solid var(--border); }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
  .filters { display: flex; gap: var(--space-2); align-items: flex-start; }
  .filters :global(input), .filters :global(select) { min-width: 200px; }
  .more { display: flex; justify-content: center; padding: var(--space-3); border-top: 1px solid var(--border); }
  .hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .mono { font-family: var(--font-mono); }
  .opt { display: flex; align-items: flex-start; gap: var(--space-3); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .irows { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-2); }
  .irows li { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; padding: var(--space-2) 0; border-top: 1px solid var(--border); }
  .iname { display: inline-flex; align-items: center; gap: var(--space-2); flex: 1; min-width: 0; font-size: var(--fs-xs); }
  .why { flex-basis: 100%; color: var(--text-muted); font-size: var(--fs-xs); overflow-wrap: anywhere; }
  .dd { margin: 0 0 var(--space-3); color: var(--text); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .facts { display: grid; grid-template-columns: max-content 1fr; gap: 4px var(--space-4); margin: 0 0 var(--space-3); font-size: var(--fs-xs); }
  .facts dt { color: var(--text-muted); }
  .facts dd { margin: 0; overflow-wrap: anywhere; }
  h4 { margin: var(--space-4) 0 var(--space-2); font: 600 var(--fs-sm) / 1.4 var(--font-sans); }
  .part { display: flex; flex-direction: column; gap: 4px; margin-bottom: var(--space-3); }
  .lbl { color: var(--text-muted); font-size: var(--fs-xs); }
  .items { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; font-size: var(--fs-xs); }
  .none { color: var(--text-faint); font-size: var(--fs-xs); }
  .cmdline { display: block; margin-top: 2px; padding: var(--space-1) var(--space-2); border-radius: var(--radius-sm); background: var(--surface-sunken); font: 400 var(--fs-xs) / 1.5 var(--font-mono); overflow-wrap: anywhere; }
</style>
