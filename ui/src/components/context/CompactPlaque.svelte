<script lang="ts">
  // full window plaque before the first compaction: pick the model that writes the summary. the first card is
  // "Как в чате" (the chat model, the default), the rest are the provider's models. the chosen card gets the accent
  // border and a drawn check. Esc and "Не сейчас" answer null: the chat model writes it and nothing is remembered
  import Button from "../kit/Button.svelte";
  import Icon from "../kit/Icon.svelte";
  import Sheet from "../kit/Sheet.svelte";

  interface Props {
    open: boolean;
    models: string[];
    current: string; // the chat model, provider/model
    // "" = same as the chat (saved as such), a model id = that model, null = not now
    onchoose: (model: string | null) => void;
  }
  let { open, models, current, onchoose }: Props = $props();

  const others = $derived(models.filter((m) => m !== current));
  let pick = $state("");
</script>

<Sheet {open} title="Сжатие контекста" width={560} onclose={() => onchoose(null)}>
  <p class="x-lead">
    Беседа стала длинной, старые сообщения превратятся в краткое резюме. Выбери модель, которая его напишет. Для этого
    хватает недорогой.
  </p>
  <div class="opts" role="radiogroup" aria-label="Модель для резюме">
    {#each [{ value: "", main: "Как в чате", sub: current }, ...others.map((m) => ({ value: m, main: m, sub: "" }))] as o, i (o.value)}
      <label class="opt" class:sel={pick === o.value} style:--i={Math.min(i, 7)}>
        <input type="radio" name="compact-model" value={o.value} bind:group={pick} data-autofocus={i === 0 || undefined} />
        <span class="txt">
          {#if o.value === ""}
            <span class="x-main">Как в чате <span class="def">по умолчанию</span></span>
            <span class="sub">{o.sub}</span>
          {:else}
            <span class="x-main x-mono">{o.main}</span>
          {/if}
        </span>
        <span class="check" aria-hidden="true">
          {#if pick === o.value}<Icon name="check" size={16} ink />{/if}
        </span>
      </label>
    {/each}
  </div>
  <p class="foot">Выбор сохранится, поменять можно в настройках.</p>
  {#snippet actions()}
    <Button variant="ghost" onclick={() => onchoose(null)}>Не сейчас</Button>
    <Button variant="primary" onclick={() => onchoose(pick)}>Выбрать и сжать</Button>
  {/snippet}
</Sheet>

<style>
  .x-lead { margin: 0; color: var(--text-muted); font-size: var(--fs-sm); line-height: var(--lh-body); }
  .opts {
    display: flex;
    flex-direction: column;
    gap: 6px;
    max-height: calc(48px * 8 + 6px * 7);
    overflow: auto;
    padding: 3px;
    margin: -3px;
  }
  .opt {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 48px;
    padding: var(--space-2) var(--space-4);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
    cursor: pointer;
    animation: m-rise var(--dur-slow) var(--ease-out) both;
    animation-delay: calc((var(--i) + 3) * var(--stagger));
    transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard);
  }
  .opt:hover { border-color: var(--border-strong); }
  .opt.sel { border-color: var(--mark-accent); background: var(--accent-soft); box-shadow: 0 0 0 1px var(--mark-accent); }
  .opt:has(input:focus-visible) { box-shadow: var(--ring); }
  .opt input { position: absolute; opacity: 0; pointer-events: none; }
  .txt { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
  .x-main { font: 600 var(--fs-sm) / 1.3 var(--font-sans); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .x-mono { font: 500 var(--fs-sm) / 1.3 var(--font-mono); }
  .def { margin-left: 6px; color: var(--accent-text); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; }
  .sub { color: var(--text-muted); font: 400 var(--fs-xs) / 1.3 var(--font-mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .check { width: 16px; height: 16px; color: var(--accent-strong); flex: none; }
  .foot { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
</style>
