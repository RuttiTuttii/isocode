<script lang="ts">
  // one row of a section: name, hint and where the value comes from on the left, the control on the right.
  // `changed` null hides the "по умолчанию / изменено" line (read-only rows), `from` names an outside source ("из ~/.gitconfig")
  import type { Snippet } from "svelte";

  interface Props {
    name: string;
    hint?: string;
    nameId?: string;
    changed?: boolean | null;
    from?: string;
    onreset?: () => void;
    // an id so the toast can scroll to the row
    rowId?: string;
    children: Snippet;
  }
  let { name, hint = "", nameId, changed = null, from = "", onreset, rowId, children }: Props = $props();
</script>

<div class="set" id={rowId}>
  <div class="set-l">
    <span class="set-name" id={nameId}>{name}</span>
    {#if hint}<span class="set-hint">{hint}</span>{/if}
    {#if from}<span class="src">{from}</span>
    {:else if changed === true}<span class="src mod">изменено{#if onreset} <button class="link" type="button" onclick={onreset}>сбросить</button>{/if}</span>
    {:else if changed === false}<span class="src">по умолчанию</span>{/if}
  </div>
  <div class="set-c">{@render children()}</div>
</div>
