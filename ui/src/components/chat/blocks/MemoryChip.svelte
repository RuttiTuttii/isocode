<script lang="ts">
  // memory in a turn. used: "Из памяти · 3", a popover lists the entries with scope, source and quote.
  // saved: "Запомнил" with a check, the popover shows the entry with "Править" and "Убрать"
  import type { MemoryChipData } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Chip from "../../kit/Chip.svelte";
  import Popover from "../../kit/Popover.svelte";
  import MemorySource from "./MemorySource.svelte";

  interface Props {
    data: MemoryChipData;
    onedit?: (id: string) => void;
    onremove?: (id: string) => void;
  }
  let { data, onedit, onremove }: Props = $props();

  let open = $state(false);
  let anchor: HTMLElement | null = $state(null);
  const used = $derived(data.kind === "used");
</script>

<div class="row">
  <Chip
    bind:el={anchor}
    tone="accent"
    size="md"
    icon={used ? "memory" : "check"}
    expanded={open}
    onclick={() => (open = !open)}
  >
    {used ? `Из памяти · ${data.entries.length}` : "Запомнил"}
  </Chip>
</div>

<Popover {open} {anchor} width={380} label={used ? "Записи памяти в этом ответе" : "Новая запись памяти"} onclose={() => (open = false)}>
  <div class="pop">
    <p class="cap">{used ? "Ехали в системном промпте этого ответа" : "Агент записал в память"}</p>
    <ul class="list">
      {#each data.entries as e, i (e.id)}
        <li class="entry m-rise" class:inferred={e.source === "inferred"} style:--i={Math.min(i, 7)}>
          <MemorySource source={e.source} scope={e.scope} />
          <p class="text">{e.text}</p>
          {#if e.source === "user_said" && e.quote}
            <blockquote class="quote">«{e.quote}»</blockquote>
          {:else if e.source === "inferred"}
            <p class="note">Агент решил сам, это не твои слова</p>
          {/if}
          {#if !used}
            <div class="acts">
              <Button size="sm" icon="pencil" onclick={() => { open = false; onedit?.(e.id); }}>Править</Button>
              <Button size="sm" variant="danger" icon="trash" onclick={() => { open = false; onremove?.(e.id); }}>Убрать</Button>
            </div>
          {/if}
        </li>
      {/each}
    </ul>
  </div>
</Popover>

<style>
  .row { display: flex; }
  .pop { padding: var(--space-3); }
  .cap { margin: 0 0 var(--space-2); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  .entry { display: flex; flex-direction: column; gap: 6px; padding: var(--space-3) 0; border-top: 1px solid var(--border); }
  .entry:first-child { border-top: 0; padding-top: var(--space-1); }
  .text { margin: 0; font-size: var(--fs-sm); line-height: var(--lh-body); overflow-wrap: anywhere; }
  .inferred .text { color: var(--text-muted); }
  .quote {
    margin: 0;
    padding: 2px 0 2px var(--space-3);
    border-left: 2px solid var(--mark-accent);
    color: var(--text-muted);
    font: italic 400 var(--fs-sm) / var(--lh-body) var(--font-display);
    overflow-wrap: anywhere;
  }
  .note { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .acts { display: flex; gap: var(--space-2); margin-top: 2px; }
</style>
