<script lang="ts">
  // settings > MCP > ready-made servers: a card per catalog entry. the core says what the machine lacks (requires, found with which),
  // so a card that cannot work is disabled with the reason instead of failing later
  import type { McpCatalogRow } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";
  import { enter } from "../../kit/motion";

  interface Props {
    catalog: McpCatalogRow[];
    loading?: boolean;
    error?: string | null; // the core's refusal of the last add or a failed load, word for word
    adding?: string | null; // id of the card that is being added
    onadd: (id: string) => void;
  }
  let { catalog, loading = false, error = null, adding = null, onadd }: Props = $props();

  // what a program from "requires" is called for a person
  const WHAT: Record<string, string> = { npx: "Node.js", uvx: "uv", docker: "Docker" };
  const reason = (c: McpCatalogRow) => c.missing.map((m) => `нужен ${WHAT[m] ?? m}: ${m} не найден`).join(", ");
</script>

<div class="cat">
  <div class="head">
    <h3 class="h">Готовые серверы</h3>
    <p class="sub">Проверенные записи для mcp.json. Добавляются одним нажатием, секреты остаются в оболочке.</p>
  </div>
  {#if error}<Notice tone="danger">{error}</Notice>{/if}
  <div class="grid">
    {#if loading}
      {#each [0, 1, 2] as i (i)}
        <div class="card sk"><Skeleton width="110px" height="14px" /><Skeleton width="90%" height="10px" /><Skeleton width="50%" height="10px" /></div>
      {/each}
    {:else}
      {#each catalog as c, i (c.id)}
        <article class="card" in:enter={{ y: 12, delay: Math.min(i, 7) }}>
          <header class="top">
            <h4 class="name">{c.title}</h4>
            <Chip mono>{c.transport}</Chip>
          </header>
          <p class="desc">{c.description}</p>
          {#each c.secrets as s (s.var)}
            <p class="note" class:warn={!s.set}>
              Нужна переменная <code>{s.var}</code>{s.set ? ", она задана" : ", в оболочке её нет"}: {s.hint}
            </p>
          {/each}
          {#if c.note}<p class="note">{c.note}</p>{/if}
          {#if !c.available}<p class="note warn">{reason(c)}</p>{/if}
          <footer class="acts">
            {#if c.added}
              <Chip tone="ok" icon="check">добавлен{c.added_as && c.added_as !== c.id ? ` как ${c.added_as}` : ""}</Chip>
            {:else}
              <Button size="sm" icon="plus" loading={adding === c.id} disabled={!c.available || adding !== null} onclick={() => onadd(c.id)}>Добавить</Button>
            {/if}
          </footer>
        </article>
      {/each}
    {/if}
  </div>
</div>

<style>
  .cat { display: flex; flex-direction: column; gap: var(--space-3); margin-top: var(--space-4); }
  .h { margin: 0; font: 600 14px / 1.4 var(--font-sans); }
  .sub { margin: 2px 0 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: var(--space-3); }
  .card { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); min-width: 0; }
  .sk { gap: var(--space-2); }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .name { margin: 0; font: 600 13px / 1.4 var(--font-sans); }
  .desc { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .note { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); overflow-wrap: anywhere; }
  .note.warn { color: var(--warning); }
  .acts { display: flex; align-items: center; margin-top: auto; padding-top: var(--space-2); }
  code { font-family: var(--font-mono); font-size: 0.95em; }
</style>
