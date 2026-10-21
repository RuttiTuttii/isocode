<script lang="ts" generics="T extends string">
  // segmented radio group of the settings screen: Tab enters the chosen option, arrows move and apply at once (ARIA radiogroup)
  import type { Snippet } from "svelte";

  interface Props {
    options: { id: T; label: string }[];
    value: T;
    labelledby: string;
    onchange: (id: T) => void;
    // an icon drawn before the label of an option
    icon?: Snippet<[T]>;
  }
  let { options, value, labelledby, onchange, icon }: Props = $props();

  let group = $state<HTMLElement>();

  function key(e: KeyboardEvent) {
    const step = e.key === "ArrowRight" || e.key === "ArrowDown" ? 1 : e.key === "ArrowLeft" || e.key === "ArrowUp" ? -1 : 0;
    if (!step) return;
    e.preventDefault();
    const i = options.findIndex((o) => o.id === value);
    const next = options[(i + step + options.length) % options.length]!;
    onchange(next.id);
    // focus follows the choice once the buttons got their new tabindex
    queueMicrotask(() => group?.querySelector<HTMLElement>(`[data-v="${next.id}"]`)?.focus());
  }
</script>

<div class="seg" role="radiogroup" tabindex="-1" aria-labelledby={labelledby} bind:this={group} onkeydown={key}>
  {#each options as o (o.id)}
    <button type="button" role="radio" data-v={o.id} aria-checked={o.id === value} tabindex={o.id === value ? 0 : -1} onclick={() => onchange(o.id)}>
      {#if icon}{@render icon(o.id)}{/if}{o.label}
    </button>
  {/each}
</div>
