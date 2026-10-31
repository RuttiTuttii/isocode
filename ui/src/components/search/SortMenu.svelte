<script lang="ts">
  // task list sorting next to "фильтр": a 24px pill "Статус ↑", the arrow turns when the direction flips.
  // the popover picks the key and the direction; every change applies at once
  import type { TaskSort, TaskSortKey } from "../../lib/uiTypes";
  import Icon from "../kit/Icon.svelte";
  import Popover from "../kit/Popover.svelte";
  import Segmented from "../kit/Segmented.svelte";

  interface Props {
    value: TaskSort;
    onchange: (next: TaskSort) => void;
  }
  let { value, onchange }: Props = $props();

  const KEYS: { value: TaskSortKey; label: string; hint: string }[] = [
    { value: "status", label: "Статус", hint: "в работе, на ревью, упало, влито" },
    { value: "period", label: "Период", hint: "по времени последнего изменения" }
  ];

  let open = $state(false);
  let btn: HTMLButtonElement | null = $state(null);
  const label = $derived(KEYS.find((k) => k.value === value.key)?.label ?? "Сортировка");
</script>

<button
  bind:this={btn}
  type="button"
  class="pillbtn m-press"
  class:open
  aria-haspopup="dialog"
  aria-expanded={open}
  aria-label="Сортировка: {label}, {value.dir === 'asc' ? 'по возрастанию' : 'по убыванию'}"
  onclick={() => (open = !open)}
>
  <Icon name="sort" size={12} />
  <span class="lbl">{label}</span>
  <span class="arrow" class:down={value.dir === "desc"} aria-hidden="true"><Icon name="arrow-up" size={12} /></span>
</button>

<Popover {open} anchor={btn} placement="bottom-end" width={260} label="Сортировка задач" onclose={() => (open = false)}>
  <div class="menu">
    <p class="cap" id="sort-key">Сортировать</p>
    <div class="keys" role="radiogroup" aria-labelledby="sort-key">
      {#each KEYS as k (k.value)}
        <label class="key" class:sel={k.value === value.key}>
          <input
            type="radio"
            name="task-sort"
            value={k.value}
            checked={k.value === value.key}
            data-autofocus={k.value === value.key || undefined}
            onchange={() => onchange({ ...value, key: k.value })}
          />
          <span class="dot" aria-hidden="true"></span>
          <span class="txt"><span class="kl">{k.label}</span><span class="kh">{k.hint}</span></span>
        </label>
      {/each}
    </div>
    <Segmented
      label="Направление"
      size="sm"
      full
      value={value.dir}
      options={[{ value: "asc", label: "По возрастанию" }, { value: "desc", label: "По убыванию" }]}
      onchange={(d) => { onchange({ ...value, dir: d }); return false; }}
    />
  </div>
</Popover>

<style>
  .pillbtn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    padding: 0 var(--space-2);
    border: 1px solid transparent;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font: 400 var(--fs-xs) / 1 var(--font-sans);
    cursor: pointer;
  }
  .pillbtn:hover, .pillbtn.open { background: color-mix(in oklab, var(--text) 5%, transparent); color: var(--text); }
  .pillbtn:focus-visible { box-shadow: var(--ring); border-radius: var(--radius-pill); }
  .lbl { white-space: nowrap; }
  .arrow { display: inline-flex; transition: transform var(--dur-slow) var(--ease-spring); }
  .arrow.down { transform: rotate(180deg); }
  .menu { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-3); }
  .cap { margin: 0; font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .keys { display: flex; flex-direction: column; gap: 2px; margin-bottom: var(--space-1); }
  .key {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: 6px var(--space-2);
    border-radius: var(--radius-sm);
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .key:hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .key.sel { background: color-mix(in oklab, var(--accent-soft) 80%, transparent); }
  .key:has(input:focus-visible) { box-shadow: var(--ring); }
  .key input { position: absolute; opacity: 0; pointer-events: none; }
  .dot { flex: none; position: relative; width: 14px; height: 14px; margin-top: 2px; border: 1.5px solid var(--border-strong); border-radius: 50%; }
  .dot::after { content: ""; position: absolute; inset: 2.5px; border-radius: 50%; background: var(--accent-strong); transform: scale(0); transition: transform var(--dur-slow) var(--ease-spring); }
  .sel .dot { border-color: var(--accent-strong); }
  .sel .dot::after { transform: scale(1); }
  .txt { display: flex; flex-direction: column; gap: 2px; }
  .kl { font: 500 var(--fs-sm) / 1.3 var(--font-sans); }
  .kh { color: var(--text-muted); font-size: var(--fs-2xs); }
</style>
