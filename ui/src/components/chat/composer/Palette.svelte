<script lang="ts" generics="T">
  // the shared list behind the "/" and "@" palettes: a popover above the composer card, up to 8 visible rows,
  // group captions, one active row. focus stays in the textarea, so the owner forwards keys through key(e)
  import type { Snippet } from "svelte";
  import Popover from "../../kit/Popover.svelte";
  import type { Row } from "./palette";
  interface Props {
    open: boolean;
    anchor: HTMLElement | null | undefined;
    rows: Row<T>[];
    id: string;
    label: string;
    empty: string;
    active?: number;
    onpick: (item: T) => void;
    onclose: () => void;
    row: Snippet<[T, boolean]>;
  }
  let { open, anchor, rows, id, label, empty, active = $bindable(0), onpick, onclose, row }: Props = $props();

  let list: HTMLDivElement | undefined = $state();
  let width = $state(480);

  $effect(() => {
    if (open && anchor) width = Math.min(anchor.offsetWidth, 560);
  });

  // the active row resets to the first enabled one whenever the list changes
  $effect(() => {
    void rows;
    active = rows.findIndex((r) => !r.disabled);
  });

  // keep the active row in view inside the 8-row window
  $effect(() => {
    const el = list?.querySelector<HTMLElement>(`#${CSS.escape(`${id}-opt-${active}`)}`);
    el?.scrollIntoView({ block: "nearest" });
  });

  function move(step: number) {
    if (rows.length === 0) return;
    let i = active;
    for (let n = 0; n < rows.length; n++) {
      i = (i + step + rows.length) % rows.length;
      if (!rows[i]?.disabled) break;
    }
    active = i;
  }

  // the owner calls this from the textarea keydown; true means the key was used here
  export function key(e: KeyboardEvent): boolean {
    if (!open) return false;
    if (e.key === "ArrowDown") move(1);
    else if (e.key === "ArrowUp") move(-1);
    else if (e.key === "Enter" || e.key === "Tab") {
      const r = rows[active];
      if (!r || r.disabled) return false;
      onpick(r.item);
    } else if (e.key === "Escape") onclose();
    else return false;
    e.preventDefault();
    return true;
  }

  export function activeId(): string | undefined {
    return open && rows[active] ? `${id}-opt-${active}` : undefined;
  }
</script>

<Popover {open} {anchor} placement="top-start" gap={8} {width} role="listbox" {label} focus={false} {id} {onclose}>
  <div bind:this={list} class="pal">
    {#each rows as r, i (r.id)}
      {#if i === 0 || rows[i - 1]?.group !== r.group}
        <div class="cap" role="presentation">{r.group}</div>
      {/if}
      <div
        id="{id}-opt-{i}"
        class="opt"
        role="option"
        aria-selected={i === active}
        aria-disabled={r.disabled || undefined}
        class:x-on={i === active}
        class:off={r.disabled}
        tabindex="-1"
        onpointermove={() => !r.disabled && (active = i)}
        onpointerdown={(e) => e.preventDefault()}
        onclick={() => !r.disabled && onpick(r.item)}
        onkeydown={() => {}}
      >
        {@render row(r.item, i === active)}
      </div>
    {/each}
    {#if rows.length === 0}<div class="none">{empty}</div>{/if}
  </div>
</Popover>

<style>
  /* 8 rows of 34px plus a caption */
  .pal { max-height: calc(34px * 8 + 28px); overflow: auto; padding: var(--space-1); }
  .cap {
    padding: var(--space-2) var(--space-2) var(--space-1);
    font: 500 var(--fs-2xs) / 1 var(--font-sans);
    letter-spacing: var(--tracking-label);
    text-transform: uppercase;
    color: var(--text-muted);
  }
  .opt {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 34px;
    padding: 0 var(--space-2);
    border-radius: var(--radius-sm);
    cursor: pointer;
    transition: background-color var(--dur-instant) var(--ease-standard);
  }
  .opt.x-on { background: color-mix(in oklab, var(--accent-soft) 85%, transparent); }
  .opt.off { opacity: 0.5; cursor: default; }
  .none { padding: var(--space-3); color: var(--text-muted); font-size: var(--fs-sm); }
</style>
