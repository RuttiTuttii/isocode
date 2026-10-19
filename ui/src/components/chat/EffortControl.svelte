<script lang="ts">
  // reasoning level as four notches with a thumb that slides between them
  import { efforts } from "../../lib/models";

  let { level = $bindable(1) }: { level?: number } = $props();
  const current = $derived(efforts[level] ?? efforts[1]);
</script>

<div class="effort" title={current.hint}>
  <span class="label">рассуждение</span>
  <div class="track" role="radiogroup" aria-label="уровень рассуждения">
    <span class="thumb" style="--l:{level}"></span>
    {#each efforts as item, i (item.id)}
      <button class="notch" class:passed={i <= level} role="radio" aria-checked={i === level} aria-label={item.label} onclick={() => (level = i)}><i></i></button>
    {/each}
  </div>
  {#key level}<b class="m-rise">{current.label}</b>{/key}
</div>

<style>
  .effort { display: inline-flex; align-items: center; gap: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); }
  .label { color: var(--text-faint); }
  .track { position: relative; display: flex; gap: 0; padding: 0 2px; }
  .track::before { content: ""; position: absolute; left: 13px; right: 13px; top: 50%; height: 2px; margin-top: -1px; background: var(--border); border-radius: 2px; }
  .thumb { position: absolute; top: 50%; left: 2px; width: 26px; height: 26px; margin-top: -13px; border-radius: 50%; background: var(--accent-soft); border: 1px solid var(--accent); transform: translateX(calc(var(--l) * 26px)); transition: transform var(--dur-slow) var(--ease-spring); }
  .notch { position: relative; z-index: 1; display: grid; place-items: center; width: 26px; height: 26px; background: none; border: 0; cursor: pointer; padding: 0; }
  .notch i { width: 6px; height: 6px; border-radius: 50%; background: var(--border-strong); transition: background-color var(--dur-base) var(--ease-standard), transform var(--dur-base) var(--ease-spring); }
  .notch.passed i { background: var(--accent-strong); }
  .notch:hover i { transform: scale(1.5); }
  b { display: inline-block; min-width: 4.8em; color: var(--text); font-weight: 500; }
</style>
