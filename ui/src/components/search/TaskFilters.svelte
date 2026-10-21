<script lang="ts">
  // the head of the task list: the "задачи" label with the filter button, the panel, the chips of the active filters and
  // the "найдено N из M" line. filters apply at once, there is no apply button
  import { tick } from "svelte";
  import {
    PERIODS, PERIOD_LABEL, ROLES, ROLE_LABEL, STATUSES, STATUS_LABEL, activeCount, emptyFilters, filterChips, removeChip, toggleIn,
    type FilterChip, type Filters, type Period,
  } from "../../lib/search";
  import Icon from "./Icon.svelte";

  interface Props {
    filters: Filters;
    // all tasks and the ones that pass the filters
    total: number;
    found: number;
    labelId?: string;
  }
  let { filters = $bindable(), total, found, labelId = "tasks-h" }: Props = $props();

  let open = $state(false);
  let trigger = $state<HTMLButtonElement>();
  let chipBox = $state<HTMLDivElement>();
  let periodBox = $state<HTMLDivElement>();

  const count = $derived(activeCount(filters));
  const chips = $derived(filterChips(filters));

  async function dropChip(chip: FilterChip, index: number) {
    filters = removeChip(filters, chip);
    await tick();
    // the focus goes to the neighbour chip, or back to the button when none is left
    const buttons = chipBox?.querySelectorAll<HTMLButtonElement>(".chip button") ?? [];
    (buttons[Math.min(index, buttons.length - 1)] ?? trigger)?.focus();
  }

  async function reset() {
    filters = emptyFilters();
    await tick();
    trigger?.focus();
  }

  // a radio group moves with the arrows
  function periodKey(e: KeyboardEvent, period: Period) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const next = PERIODS[(PERIODS.indexOf(period) + step + PERIODS.length) % PERIODS.length] ?? period;
    filters = { ...filters, period: next };
    void tick().then(() => periodBox?.querySelector<HTMLButtonElement>(`[data-v="${next}"]`)?.focus());
  }
</script>

<div class="sec">
  <span class="t-label" id={labelId}>задачи</span>
  <button class="ftrig" type="button" bind:this={trigger} aria-expanded={open} aria-controls="sx-fpanel" aria-label={count ? `фильтр, активно ${count}` : "фильтр"} onclick={() => (open = !open)}>
    <Icon name="filter" size="0.875rem" />
    <span>фильтр</span>{#if count}<span class="cnt" aria-hidden="true">{count}</span>{/if}
  </button>
</div>

{#if open}
  <div class="fpanel" id="sx-fpanel">
    <fieldset class="fgroup">
      <legend class="t-label">статус</legend>
      <div class="tog">
        {#each STATUSES as status (status)}
          <button type="button" aria-pressed={filters.status.includes(status)} onclick={() => (filters = { ...filters, status: toggleIn(filters.status, status) })}>{STATUS_LABEL[status]}</button>
        {/each}
      </div>
    </fieldset>
    <fieldset class="fgroup">
      <legend class="t-label">роль агента</legend>
      <div class="tog">
        {#each ROLES as role (role)}
          <button type="button" aria-pressed={filters.role.includes(role)} onclick={() => (filters = { ...filters, role: toggleIn(filters.role, role) })}>{ROLE_LABEL[role]}</button>
        {/each}
      </div>
    </fieldset>
    <fieldset class="fgroup">
      <legend class="t-label">период</legend>
      <div class="seg" role="radiogroup" aria-label="период" bind:this={periodBox}>
        {#each PERIODS as period (period)}
          <button type="button" role="radio" data-v={period} aria-checked={filters.period === period} tabindex={filters.period === period ? 0 : -1} onclick={() => (filters = { ...filters, period })} onkeydown={(e) => periodKey(e, period)}>{PERIOD_LABEL[period]}</button>
        {/each}
      </div>
    </fieldset>
  </div>
{/if}

{#if chips.length}
  <div class="chips" role="group" aria-label="активные фильтры" bind:this={chipBox}>
    {#each chips as chip, i (chip.key + chip.value)}
      <span class="chip" style="--i:{i}">
        <span class="sx-sr">{chip.group}: </span>{chip.label}
        <button type="button" aria-label="убрать фильтр {chip.group}: {chip.label}" onclick={() => void dropChip(chip, i)}><Icon name="x" size="0.75rem" /></button>
      </span>
    {/each}
  </div>
  <div class="fsum">
    <span role="status" aria-live="polite">найдено <b>{found}</b> из {total}</span>
    <button class="sx-link" type="button" onclick={() => void reset()}>сбросить все</button>
  </div>
{/if}

<style>
  .sec { margin: var(--space-4) var(--space-2) var(--space-1); display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); }
  .ftrig { display: inline-flex; align-items: center; gap: var(--space-1); height: 1.5rem; padding: 0 var(--space-2); border: 1px solid transparent; border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); cursor: pointer; font-size: var(--fs-xs); }
  .ftrig:hover, .ftrig[aria-expanded="true"] { border-color: var(--border); color: var(--text); background: var(--surface-raised); }
  .cnt { min-width: 1.1rem; height: 1.1rem; padding: 0 4px; display: inline-grid; place-items: center; border-radius: var(--radius-pill); background: var(--text); color: var(--text-inverse); font: 600 var(--fs-2xs) / 1 var(--font-sans); }

  .fpanel { margin-top: var(--space-1); padding: var(--space-3); display: grid; gap: var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); box-shadow: var(--shadow-1); animation: m-rise var(--dur-base) var(--ease-out) both; }
  .fgroup { display: grid; gap: var(--space-1); border: 0; margin: 0; padding: 0; min-width: 0; }
  .fgroup legend { padding: 0; margin-bottom: var(--space-1); }
  .tog { display: flex; flex-wrap: wrap; gap: var(--space-1); }
  .tog button {
    display: inline-flex; align-items: center; gap: var(--space-1); height: var(--chip-h); padding: 0 var(--space-2);
    border: 1px solid var(--border); border-radius: var(--radius-pill); background: var(--surface); color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard);
  }
  .tog button:hover { border-color: var(--border-strong); color: var(--text); }
  .tog button[aria-pressed="true"] { background: var(--text); border-color: var(--text); color: var(--text-inverse); }
  .tog button[aria-pressed="true"]::before { content: "✓"; font-size: var(--fs-2xs); }
  .seg { display: flex; padding: 2px; gap: 2px; border-radius: var(--radius-sm); background: var(--surface-sunken); }
  .seg button { flex: 1 1 auto; white-space: nowrap; padding: 0 var(--space-1); height: calc(var(--chip-h) - 2px); border: 0; border-radius: var(--radius-xs); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; }
  .seg button[aria-checked="true"] { background: var(--surface-raised); color: var(--text); box-shadow: var(--shadow-1); font-weight: 600; }
  .seg button[aria-checked="true"]::before { content: "✓ "; font-size: var(--fs-2xs); }

  .chips { margin-top: var(--space-2); display: flex; flex-wrap: wrap; gap: var(--space-1); }
  .chip { display: inline-flex; align-items: center; gap: 2px; height: var(--chip-h); padding: 0 2px 0 var(--space-2); border: 1px solid color-mix(in oklab, var(--accent-strong) 35%, transparent); border-radius: var(--radius-pill); background: var(--accent-soft); color: var(--text); font-size: var(--fs-xs); animation: m-pop var(--dur-base) var(--ease-spring) both; animation-delay: calc(var(--i, 0) * var(--stagger)); }
  .chip button { width: 1.25rem; height: 1.25rem; display: grid; place-items: center; border: 0; border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); cursor: pointer; }
  .chip button:hover { background: var(--surface-raised); color: var(--text); }
  .fsum { margin-top: var(--space-2); display: flex; justify-content: space-between; align-items: baseline; gap: var(--space-2); padding: 0 var(--space-1); font-size: var(--fs-xs); color: var(--text-muted); }
  .fsum b { color: var(--text); font-weight: 600; font-variant-numeric: tabular-nums; }
</style>
