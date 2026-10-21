<script lang="ts">
  // the tasks of the sidebar: a row per task, the "ещё N задач" fold, and the empty state when the filters leave nothing
  import { STATUS_LABEL, explainEmpty, plural, type Filters, type TaskEntry, type TaskStatus } from "../../lib/search";
  import type { MarkState } from "../../lib/marks";
  import MarkTile from "../ui/MarkTile.svelte";
  import Icon from "./Icon.svelte";

  interface Props {
    tasks: TaskEntry[];
    // how many tasks there are before the filters
    total: number;
    filters: Filters;
    filtered: boolean;
    activeId: string;
    onopen: (task: TaskEntry) => void;
    onwiden: () => void;
    onreset: () => void;
  }
  let { tasks, total, filters, filtered, activeId, onopen, onwiden, onreset }: Props = $props();

  // eight rows are enough at a glance, the rest unfolds on request; a filtered list is shown whole
  const FOLD = 8;
  let unfolded = $state(false);
  const shown = $derived(filtered || unfolded ? tasks : tasks.slice(0, FOLD));
  const hidden = $derived(tasks.length - shown.length);

  const tile: Record<TaskStatus, MarkState> = { running: "idle", review: "reviewing", merged: "done", failed: "error" };
  const icon = { running: "slash", review: "review", merged: "merged", failed: "failed" } as const;
</script>

{#if filtered && tasks.length === 0}
  <div class="fempty">
    <b>Под эти фильтры ничего не попало</b>
    <p>{explainEmpty(filters)}</p>
    <div class="acts">
      {#if filters.period !== "all"}<button class="sx-btn" type="button" onclick={onwiden}>за всё время</button>{/if}
      <button class="sx-btn ghost" type="button" onclick={onreset}>сбросить все</button>
    </div>
  </div>
{:else}
  <ul class="list" aria-labelledby="tasks-h">
    {#each shown as task, i (task.id)}
      <li class="m-rise" style="--i:{Math.min(i, 7)}">
        <button class="row" class:active={task.id === activeId} aria-current={task.id === activeId ? "true" : undefined} title={task.title} onclick={() => onopen(task)}>
          <MarkTile state={tile[task.status]} size={30} still />
          <span class="rcopy">
            <b>{task.title}</b>
            <small>
              <span class="branch">{task.branch}</span>
              <span class="st {task.status}"><Icon name={icon[task.status]} size="0.75rem" />{STATUS_LABEL[task.status]}</span>
            </small>
          </span>
        </button>
      </li>
    {/each}
  </ul>
  {#if hidden > 0}
    <button class="sx-link more" type="button" onclick={() => (unfolded = true)}>ещё {hidden} {plural(hidden, "задача", "задачи", "задач")}</button>
  {:else if unfolded && !filtered && total > FOLD}
    <button class="sx-link more" type="button" onclick={() => (unfolded = false)}>свернуть</button>
  {/if}
{/if}

<style>
  .list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
  .row { width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2); background: none; border: 0; border-radius: var(--radius-sm); text-align: left; cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .row:hover { background: var(--surface-sunken); }
  .row.active { background: var(--accent-soft); }
  .rcopy { display: flex; flex-direction: column; min-width: 0; flex: 1; }
  .rcopy b { font-size: var(--fs-sm); font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .rcopy small { display: flex; align-items: center; gap: var(--space-2); color: var(--text-muted); font-size: var(--fs-2xs); }
  .branch { min-width: 0; flex: 0 1 auto; font-family: var(--font-mono); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .st { flex: none; display: inline-flex; align-items: center; gap: 3px; font-family: var(--font-sans); }
  .st.running { color: var(--accent-text); }
  .st.review { color: var(--info); }
  .st.merged { color: var(--success); }
  .st.failed { color: var(--danger); }
  .more { margin: var(--space-1) var(--space-2); font-size: var(--fs-xs); text-align: left; }
  .fempty { margin-top: var(--space-2); padding: var(--space-4); border: 1px dashed var(--border-strong); border-radius: var(--radius-md); display: grid; gap: var(--space-2); justify-items: start; font-size: var(--fs-sm); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .fempty p { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .acts { display: flex; gap: var(--space-2); flex-wrap: wrap; }
</style>
