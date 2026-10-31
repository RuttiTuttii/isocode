<script lang="ts">
  // compact checklist of the agent. the item in work pulses (m-live), done items get a drawn check and a struck,
  // faded line. when everything is done the block folds into one line "Выполнено 5 из 5" that opens on click
  import type { TodoData } from "../../../lib/uiTypes";
  import Icon from "../../kit/Icon.svelte";
  import Odometer from "../../kit/Odometer.svelte";

  interface Props {
    data: TodoData;
  }
  let { data }: Props = $props();

  const done = $derived(data.items.filter((t) => t.status === "completed").length);
  const all = $derived(data.items.length > 0 && done === data.items.length);
  let peek = $state(false); // opened by hand after everything was done
  const open = $derived(!all || peek);
</script>

<section class="todo" class:all aria-label="Задачи агента">
  <button type="button" class="head" disabled={!all} aria-expanded={all ? open : undefined} onclick={() => (peek = !peek)}>
    {#if all}
      <span class="okmark"><Icon name="check" size={14} ink /></span>
      <span class="ttl">Выполнено {done} из {data.items.length}</span>
      <span class="chev" class:turned={open}><Icon name="chevron-right" size={12} /></span>
    {:else}
      <span class="ttl label">Задачи</span>
      <span class="count"><Odometer value={done} /> из {data.items.length}</span>
    {/if}
  </button>
  <div class="fold" class:open inert={!open}>
    <ul class="list">
      {#each data.items as t, i (i)}
        <li class="item {t.status}" style:--i={Math.min(i, 7)}>
          <span class="mark">
            {#if t.status === "completed"}
              <Icon name="check" size={14} ink />
            {:else if t.status === "in_progress"}
              <span class="dot m-live" aria-hidden="true"></span>
            {:else}
              <span class="ring" aria-hidden="true"></span>
            {/if}
          </span>
          <span class="txt">{t.content}</span>
          <span class="k-sr">{t.status === "completed" ? "готово" : t.status === "in_progress" ? "в работе" : "ждёт"}</span>
        </li>
      {/each}
    </ul>
  </div>
</section>

<style>
  .todo {
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
    overflow: hidden;
  }
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    width: 100%;
    height: 36px;
    padding: 0 var(--space-3);
    border: 0;
    background: transparent;
    color: var(--text);
    text-align: left;
    font: 500 var(--fs-sm) / 1 var(--font-sans);
  }
  .head:not(:disabled) { cursor: pointer; }
  .head:not(:disabled):hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .head:disabled { opacity: 1; }
  .head:focus-visible { box-shadow: inset var(--ring); }
  .label { font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .count { margin-left: auto; color: var(--text-muted); font: 400 var(--fs-xs) / 1 var(--font-sans); font-variant-numeric: tabular-nums; }
  .okmark { display: inline-flex; color: var(--success); }
  .ttl { flex: none; }
  .chev { margin-left: auto; display: inline-flex; color: var(--text-muted); transition: transform var(--dur-base) var(--ease-out); }
  .chev.turned { transform: rotate(90deg); }
  .fold { display: grid; grid-template-rows: 0fr; transition: grid-template-rows var(--dur-base) var(--ease-in); }
  .fold.open { grid-template-rows: 1fr; transition: grid-template-rows var(--dur-slow) var(--ease-out); }
  .list { min-height: 0; overflow: hidden; margin: 0; padding: 0 var(--space-3) var(--space-2); list-style: none; }
  .item { display: flex; align-items: flex-start; gap: var(--space-2); padding: 5px 0; font-size: var(--fs-sm); line-height: var(--lh-snug); }
  .fold.open .item { animation: m-rise var(--dur-slow) var(--ease-out) both; animation-delay: calc(var(--i) * var(--stagger)); }
  .mark { flex: none; display: grid; place-items: center; width: 16px; height: 16px; margin-top: 1px; color: var(--success); }
  .ring { width: 11px; height: 11px; border: 1.5px solid var(--border-strong); border-radius: 50%; }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--mark-accent); color: var(--mark-accent); }
  .txt {
    min-width: 0;
    text-decoration: line-through;
    text-decoration-color: transparent;
    transition: color var(--dur-slow) var(--ease-out), text-decoration-color var(--dur-slow) var(--ease-out);
  }
  .in_progress .txt { font-weight: 500; }
  .completed .txt { color: var(--text-muted); text-decoration-color: var(--text-muted); }
</style>
