<script lang="ts">
  // reasoning level: four stops, click a stop or swipe the thumb, it springs to the nearest one
  import { efforts } from "../../lib/models";
  import { snapdrag } from "../../lib/snapdrag";

  let { level = $bindable(1) }: { level?: number } = $props();
  let preview = $state<number | null>(null);
  const shown = $derived(preview ?? level);
  const current = $derived(efforts[shown] ?? efforts[1]!);
</script>

<div class="effort" title={current.hint}>
  <span class="label">рассуждение</span>
  <div
    class="track"
    role="radiogroup"
    aria-label="уровень рассуждения"
    style="--l:{level}"
    use:snapdrag={{ count: efforts.length, value: level, onchange: (i) => (level = i), onpreview: (i) => (preview = i) }}
  >
    <span class="thumb"></span>
    {#each efforts as item, i (item.id)}
      <button class="notch" class:passed={i <= shown} role="radio" aria-checked={i === level} aria-label={item.label} onclick={() => (level = i)}><i></i></button>
    {/each}
  </div>
  {#key shown}<b class="m-rise">{current.label}</b>{/key}
</div>

<style>
  .effort { display: inline-flex; align-items: center; gap: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); }
  .label { color: var(--text-faint); }
  .track { position: relative; display: flex; padding: 0 2px; cursor: grab; user-select: none; }
  .track:global(.dragging) { cursor: grabbing; }
  .track::before { content: ""; position: absolute; left: 15px; right: 15px; top: 50%; height: 2px; margin-top: -1px; background: var(--border); border-radius: 2px; }
  .thumb { position: absolute; top: 50%; left: 2px; width: 26px; height: 26px; margin-top: -13px; border-radius: 50%; background: var(--accent-soft); border: 1px solid var(--accent); transform: translateX(var(--drag, calc(var(--l) * 26px))); transition: transform var(--dur-slow) var(--ease-spring), scale var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out); }
  .track:global(.dragging) .thumb { transition: scale var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out); scale: 1.12; box-shadow: var(--shadow-2); }
  .notch { position: relative; z-index: 1; display: grid; place-items: center; width: 26px; height: 26px; background: none; border: 0; cursor: inherit; padding: 0; }
  .notch i { width: 6px; height: 6px; border-radius: 50%; background: var(--border-strong); transition: background-color var(--dur-base) var(--ease-standard); }
  .notch.passed i { background: var(--mark-accent); }
  b { display: inline-block; min-width: 4.8em; color: var(--text); font-weight: 500; }
</style>
