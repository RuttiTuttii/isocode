<script lang="ts">
  // settings > Память: the scope switch with counts, search, a foldable "Что сюда попадает", the entries and an
  // "Добавить запись" sheet. rows rise in on first show, fold out on removal, a new row rises alone
  import type { Failure, MemoryEntry, MemoryScope } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Collapse from "../../kit/Collapse.svelte";
  import EmptyState from "../../kit/EmptyState.svelte";
  import Field from "../../kit/Field.svelte";
  import Icon from "../../kit/Icon.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Segmented from "../../kit/Segmented.svelte";
  import Sheet from "../../kit/Sheet.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import { enter, fold } from "../../kit/motion";
  import Card from "./Card.svelte";
  import MemoryRow from "./MemoryRow.svelte";
  import Section from "./Section.svelte";

  type Result = boolean | void | Promise<boolean | void>;
  interface Props {
    entries: MemoryEntry[];
    loading?: boolean;
    error?: Failure | null;
    // the core's refusal of the last add or edit, shown word for word under the field
    saveError?: string | null;
    scope?: MemoryScope;
    // return false (or resolve false) to keep the sheet or the editor open
    onadd: (scope: MemoryScope, text: string) => Result;
    onedit: (id: string, text: string) => Result;
    ontoggle: (id: string, enabled: boolean) => void;
    onremove: (id: string) => void;
    onopensource: (entry: MemoryEntry) => void;
  }
  let {
    entries,
    loading = false,
    error = null,
    saveError = null,
    scope = $bindable("global"),
    onadd,
    onedit,
    ontoggle,
    onremove,
    onopensource
  }: Props = $props();

  const MAX = 500;
  const INTO: Record<MemoryScope, string> = {
    global: "Как ты хочешь общаться, язык, инструменты, роль и опыт.",
    project: "Решения и архитектура, команды сборки и тестов, договорённости, пути."
  };

  let query = $state("");
  let about = $state(false);
  let adding = $state(false);
  let addScope = $state<MemoryScope>("global");
  let addText = $state("");
  let saving = $state(false);
  let editingId = $state<string | null>(null);

  const counts = $derived({
    global: entries.filter((e) => e.scope === "global").length,
    project: entries.filter((e) => e.scope === "project").length
  });
  const shown = $derived.by(() => {
    const q = query.trim().toLowerCase();
    return entries
      .filter((e) => e.scope === scope)
      .filter((e) => !q || e.text.toLowerCase().includes(q) || e.quote.toLowerCase().includes(q));
  });

  // the first rows cascade, later additions rise alone
  let settled = $state(false);
  $effect(() => {
    if (!loading && !settled) setTimeout(() => (settled = true), 0);
  });

  function openAdd() {
    addScope = scope;
    addText = "";
    adding = true;
  }
  async function submitAdd() {
    const t = addText.trim();
    if (!t || t.length > MAX) return;
    saving = true;
    const ok = await onadd(addScope, t);
    saving = false;
    if (ok !== false) adding = false;
  }
  async function edit(id: string, text: string) {
    editingId = id;
    const ok = await onedit(id, text);
    if (ok !== false) editingId = null;
    return ok;
  }
</script>

<Section title="Память" subtitle="Что агент знает о тебе и проекте">
  {#snippet actions()}
    <Button variant="primary" icon="plus" onclick={openAdd}>Добавить запись</Button>
  {/snippet}

  <div class="tools">
    <Segmented
      label="Область памяти"
      bind:value={scope}
      options={[
        { value: "global", label: "Глобальная", count: counts.global },
        { value: "project", label: "Проект", count: counts.project }
      ]}
    />
    <label class="search">
      <Icon name="search" size={14} />
      <input type="search" placeholder="Поиск по записям" aria-label="Поиск по записям" bind:value={query} />
    </label>
  </div>

  <Card dashed>
    <Collapse bind:open={about}>
      {#snippet summary()}<span class="sum">Что сюда попадает</span>{/snippet}
      <div class="about">
        <p><b>Попадает:</b> {INTO[scope].toLowerCase()}</p>
        <p><b>Не запоминается:</b> секреты и ключи, содержимое файлов, временное состояние задачи.</p>
      </div>
    </Collapse>
  </Card>

  {#if error}
    <Notice tone="danger" title="Память не загрузилась.">{error.message}</Notice>
  {/if}

  <Card flush>
    {#if loading}
      {#each [0, 1, 2] as i (i)}
        <div class="sk">
          <Skeleton width="84px" height="20px" radius="pill" />
          <Skeleton width={i === 1 ? "52%" : "78%"} height="12px" />
          <Skeleton width="120px" height="10px" />
        </div>
      {/each}
    {:else if shown.length === 0}
      <EmptyState
        compact
        icon="memory"
        title={query ? "Ничего не нашлось" : scope === "global" ? "Глобальная память пуста" : "Память проекта пуста"}
        text={query ? "Попробуй другие слова." : "Агент сохранит сюда то, что стоит помнить между чатами. Можно добавить запись самому."}
      >
        {#snippet action()}
          {#if !query}<Button icon="plus" onclick={openAdd}>Добавить запись</Button>{/if}
        {/snippet}
      </EmptyState>
    {:else}
      <div class="list">
        {#each shown as e, i (e.id)}
          <div class="k-fold" in:enter={{ y: 12, delay: settled ? 0 : Math.min(i, 7) }} out:fold>
            <div>
              <MemoryRow
                entry={e}
                max={MAX}
                onedit={edit}
                {ontoggle}
                {onremove}
                {onopensource}
                error={editingId === e.id ? saveError : null}
              />
            </div>
          </div>
        {/each}
      </div>
    {/if}
  </Card>
</Section>

<Sheet open={adding} title="Новая запись" subtitle="Попадёт в каждый запрос этой области" width={520} onclose={() => (adding = false)}>
  <Segmented
    label="Область новой записи"
    full
    bind:value={addScope}
    options={[{ value: "global", label: "Глобальная" }, { value: "project", label: "Проект" }]}
  />
  <Field
    kind="textarea"
    label="Текст"
    rows={4}
    max={MAX}
    autofocus
    placeholder={addScope === "global" ? "Например: отвечай по-русски, коротко" : "Например: тесты запускаются через pytest -q"}
    bind:value={addText}
    error={saveError}
    onkeydown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submitAdd(); } }}
  />
  <p class="x-hint">Секреты, ключи и содержимое файлов сюда не пиши.</p>
  {#snippet actions()}
    <Button variant="ghost" onclick={() => (adding = false)}>Отмена</Button>
    <Button variant="primary" loading={saving} disabled={!addText.trim() || addText.length > MAX} onclick={submitAdd}>Сохранить</Button>
  {/snippet}
</Sheet>

<style>
  .tools { display: flex; align-items: center; gap: var(--space-3); }
  .search {
    flex: 1;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    height: 32px;
    padding: 0 var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface-sunken);
    color: var(--text-muted);
    transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard);
  }
  .search:focus-within { border-color: var(--focus); box-shadow: var(--ring); }
  .search input { flex: 1; min-width: 0; border: 0; outline: none; background: transparent; color: var(--text); font-size: var(--fs-sm); }
  .search input:focus-visible { box-shadow: none; }
  .sum { font: 600 var(--fs-sm) / 1.4 var(--font-sans); }
  .about { padding: var(--space-2) 0 0 22px; color: var(--text-muted); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .about p { margin: 0 0 4px; }
  .about b { color: var(--text); font-weight: 600; }
  .list > :first-child :global(.mrow) { border-top: 0; }
  .sk { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4) var(--space-5); }
  .sk + .sk { border-top: 1px solid var(--border); }
  .x-hint { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
</style>
