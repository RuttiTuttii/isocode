<script lang="ts">
  // reviewer verdict: checks resolve one by one, merge stays the developer's explicit decision
  import type { VerdictBlock } from "../../lib/chat";
  import AgentMark from "../ui/AgentMark.svelte";

  interface Props {
    block: VerdictBlock;
    onmerge: () => void;
  }

  let { block, onmerge }: Props = $props();

  const mark = $derived(block.merge === "merged" ? "done" : block.merge === "merging" ? "merging" : block.verdict === "approved" ? "waiting" : "reviewing");
  const title = $derived(
    block.merge === "merged" ? "Слито в main" : block.merge === "merging" ? "Выполняю слияние" : block.verdict === "approved" ? "Рецензент одобрил" : "Идёт рецензия"
  );
</script>

<div class="verdict" class:approved={block.verdict === "approved"} class:merged={block.merge === "merged"}>
  <div class="head">
    <AgentMark state={mark} size={34} />
    <div class="titles">
      <span class="t-label">рецензия</span>
      {#key title}<strong class="m-rise">{title}</strong>{/key}
    </div>
  </div>
  <ul>
    {#each block.checks as check, i (i)}
      <li class={check.state}>
        <span class="state">
          {#if check.state === "ok"}<svg viewBox="0 0 16 16"><path d="M4 8.5l3 3 5-6" pathLength="1" /></svg>
          {:else if check.state === "running"}<i class="arc m-spin"></i>{/if}
        </span>
        <span class="label">{check.label}</span>
        <small>{check.detail}</small>
      </li>
    {/each}
  </ul>
  {#if block.verdict === "approved"}
    <div class="foot m-rise">
      {#if block.merge === "idle"}
        <span class="note">Слияние в <code>main</code> — только по вашему решению.</span>
        <button class="merge m-press" onclick={onmerge}>Слить в main</button>
      {:else if block.merge === "merging"}
        <span class="note">Применяю коммиты и убираю worktree…</span>
      {:else}
        <span class="note ok">Ветка слита, worktree удалён.</span>
      {/if}
    </div>
  {/if}
</div>

<style>
  .verdict { padding: var(--space-4) var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); transition: border-color var(--dur-slow) var(--ease-standard); }
  .verdict.approved { border-color: color-mix(in srgb, var(--info) 40%, var(--border)); }
  .verdict.merged { border-color: color-mix(in srgb, var(--success) 55%, var(--border)); }
  .head { display: flex; align-items: center; gap: var(--space-4); margin-bottom: var(--space-4); }
  .titles { display: flex; flex-direction: column; gap: 5px; }
  strong { font: var(--fs-xl) / 1 var(--font-display); letter-spacing: var(--tracking-tight); font-weight: 400; }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; }
  li { display: grid; grid-template-columns: 22px 1fr auto; align-items: center; gap: var(--space-2); padding: var(--space-2) 0; border-top: 1px solid var(--border); font-size: var(--fs-sm); color: var(--text-faint); transition: color var(--dur-base) var(--ease-standard); }
  li.running { color: var(--text); }
  li.ok { color: var(--text); }
  li small { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); }
  .state { display: grid; place-items: center; width: 18px; height: 18px; border: 1.5px solid var(--border-strong); border-radius: 50%; transition: background-color var(--dur-base) var(--ease-standard), border-color var(--dur-base) var(--ease-standard); }
  li.ok .state { background: var(--success); border-color: var(--success); animation: m-pop var(--dur-slow) var(--ease-spring); }
  li.running .state { border-color: var(--info); }
  .state svg { width: 11px; height: 11px; fill: none; stroke: var(--surface-raised); stroke-width: 2.6; stroke-linecap: round; stroke-linejoin: round; }
  .state path { stroke-dasharray: 1; stroke-dashoffset: 1; animation: tick 0.4s var(--ease-out) 0.1s forwards; }
  @keyframes tick { to { stroke-dashoffset: 0; } }
  .arc { width: 9px; height: 9px; border: 2px solid transparent; border-top-color: var(--info); border-radius: 50%; }
  .foot { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); flex-wrap: wrap; margin-top: var(--space-4); padding-top: var(--space-4); border-top: 1px solid var(--border); }
  .note { color: var(--text-muted); font-size: var(--fs-sm); }
  .note.ok { color: var(--success); }
  .note code { font: var(--fs-xs) var(--font-mono); padding: 1px 5px; background: var(--surface-sunken); border-radius: var(--radius-xs); }
  .merge { height: var(--control-h); padding: 0 var(--space-5); background: var(--text); color: var(--text-inverse); border: 0; border-radius: var(--radius-sm); font-weight: 600; font-size: var(--fs-sm); cursor: pointer; box-shadow: var(--shadow-2); transition: box-shadow var(--dur-fast) var(--ease-out), transform var(--dur-instant) var(--ease-standard); }
  .merge:hover { box-shadow: var(--shadow-3); }
  @media (prefers-reduced-motion: reduce) { .state path { animation: none; stroke-dashoffset: 0; } }
</style>
