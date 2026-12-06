<script lang="ts">
  // settings > MCP > import from Claude Code or Codex: the sheet first asks the core for a dry run and shows what would be copied,
  // skipped and which secrets became ${VAR}; only the confirm runs the real import
  import type { McpImportOutcome, McpImportResult } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Sheet from "../../kit/Sheet.svelte";
  import Skeleton from "../../kit/Skeleton.svelte";

  interface Props {
    source: "claude" | "codex" | null; // null keeps the sheet closed
    run: (source: "claude" | "codex", dryRun: boolean) => Promise<McpImportOutcome>;
    onclose: () => void;
  }
  let { source, run, onclose }: Props = $props();

  const NAME = { claude: "Claude Code", codex: "Codex" } as const;
  let phase = $state<"loading" | "preview" | "running" | "done">("loading");
  let result = $state<McpImportResult | null>(null);
  let error = $state<string | null>(null);

  // every opening starts with a dry run
  $effect(() => {
    if (!source) return;
    const asked = source;
    phase = "loading";
    result = null;
    error = null;
    void run(asked, true).then((r) => {
      if (source !== asked) return;
      if (r.ok) (result = r.result, (phase = "preview"));
      else (error = r.error, (phase = "preview"));
    });
  });

  const count = $derived(result ? result.imported.length + result.replaced.length : 0);
  async function confirm() {
    if (!source) return;
    phase = "running";
    const r = await run(source, false);
    if (r.ok) (result = r.result, (error = null), (phase = "done"));
    else (error = r.error, (phase = "preview"));
  }
</script>

<Sheet
  open={source !== null}
  title={source ? `Импорт из ${NAME[source]}` : "Импорт"}
  subtitle={phase === "done" ? "Готово" : "Сначала смотрим, что будет добавлено. Файл не меняется, пока не подтвердишь"}
  width={600}
  {onclose}
>
  {#if phase === "loading"}
    <div class="sk"><Skeleton width="40%" height="14px" /><Skeleton width="80%" height="10px" /><Skeleton width="60%" height="10px" /></div>
  {/if}
  {#if error}<Notice tone="danger">{error}</Notice>{/if}
  {#if result && phase !== "loading"}
    <section class="blk">
      <span class="lbl">{phase === "done" ? "Добавлено" : "Будет добавлено"}</span>
      {#if count === 0}
        <p class="mute">Ничего нового.</p>
      {:else}
        <div class="chips">{#each [...result.imported, ...result.replaced] as n (n)}<Chip mono tone="ok">{n}</Chip>{/each}</div>
      {/if}
    </section>
    {#if result.skipped.length}
      <section class="blk">
        <span class="lbl">Пропущено</span>
        <ul class="list">{#each result.skipped as s (s.name)}<li><code>{s.name}</code> <span class="mute">{s.reason}</span></li>{/each}</ul>
      </section>
    {/if}
    {#if result.secrets.length}
      <section class="blk">
        <span class="lbl">Секреты стали переменными</span>
        <ul class="list">
          {#each result.secrets as s (s.server + s.field)}
            <li><code>{s.server}</code> <span class="mute">{s.field}</span> <code>{"${" + s.var + "}"}</code></li>
          {/each}
        </ul>
        <p class="mute">Значения не копируются. Задай эти переменные в оболочке, иначе сервер не получит ключ.</p>
      </section>
    {/if}
    {#if result.warnings.length && !result.secrets.length}
      <Notice tone="warn">{result.warnings.join(" ")}</Notice>
    {/if}
  {/if}
  {#snippet actions()}
    {#if phase === "done"}
      <Button variant="primary" onclick={onclose}>Закрыть</Button>
    {:else}
      <Button variant="ghost" onclick={onclose}>Отмена</Button>
      <Button variant="primary" loading={phase === "running"} disabled={phase === "loading" || count === 0} onclick={confirm}>
        {count > 0 ? `Добавить ${count}` : "Добавить"}
      </Button>
    {/if}
  {/snippet}
</Sheet>

<style>
  .sk { display: flex; flex-direction: column; gap: var(--space-2); }
  .blk { display: flex; flex-direction: column; gap: var(--space-2); }
  .lbl { font: 500 var(--fs-xs) / 1.3 var(--font-sans); }
  .chips { display: flex; flex-wrap: wrap; gap: var(--space-2); }
  .list { margin: 0; padding: 0; list-style: none; display: flex; flex-direction: column; gap: 4px; font-size: var(--fs-xs); overflow-wrap: anywhere; }
  .mute { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  code { font-family: var(--font-mono); font-size: 0.95em; }
</style>
