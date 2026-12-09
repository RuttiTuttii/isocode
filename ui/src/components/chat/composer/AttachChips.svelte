<script lang="ts">
  // files attached to the message, above the textarea: a thumbnail for pictures, an icon for the rest, name, size, remove.
  // with no onremove it is the read-only form used inside a sent message
  import { flip } from "svelte/animate";
  import Icon from "../../kit/Icon.svelte";
  import { midTrim } from "../../kit/format";
  import { ease, enter, leave, ms } from "../../kit/motion";
  import { sizeText, type SentAttachment } from "../../../lib/attachments";

  interface Props {
    items: (SentAttachment & { id?: string })[];
    onremove?: (index: number) => void;  }
  let { items, onremove }: Props = $props();
</script>

{#if items.length > 0}
  <ul class="chips" aria-label="Вложения">
    {#each items as f, i (f.id ?? `${f.name}${i}`)}
      <li
        class="chip" class:pic={!!f.preview}
        title="{f.name}, {sizeText(f.size)}"
        animate:flip={{ duration: ms("--dur-base"), easing: ease("--ease-out") }}
        in:enter={{ scale: 0.82, curve: "--ease-spring" }}
        out:leave={{ scale: 0.9 }}
      >
        {#if f.preview}
          <img src={f.preview} alt={f.name} />
        {:else}
          <span class="ico"><Icon name={f.kind === "image" ? "image" : "file"} size={14} /></span>
        {/if}
        <span class="name">{midTrim(f.name, 28)}</span>
        <span class="size">{sizeText(f.size)}</span>
        {#if onremove}
          <button type="button" class="x" aria-label="Убрать {f.name}" onclick={() => onremove?.(i)}>
            <Icon name="x" size={12} />
          </button>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<style>
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 0 0 var(--space-2); padding: 0; list-style: none; }
  .chip { display: inline-flex; align-items: center; gap: 6px; height: 36px; max-width: 280px; padding: 0 4px 0 4px; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); color: var(--text-muted); font: 400 var(--fs-xs) / 1 var(--font-sans); }
  .chip:not(:has(.x)) { padding-right: 10px; }
  img { width: 28px; height: 28px; object-fit: cover; border-radius: var(--radius-xs); flex: none; }
  .ico { display: grid; place-items: center; width: 28px; height: 28px; border-radius: var(--radius-xs); background: var(--surface-raised); flex: none; }
  .name { min-width: 0; overflow: hidden; white-space: nowrap; color: var(--text); }
  .size { flex: none; color: var(--text-faint); font-family: var(--font-mono); }
  .x { display: grid; place-items: center; width: 22px; height: 22px; padding: 0; border: 0; border-radius: 50%; background: transparent; color: var(--text-muted); cursor: pointer; flex: none; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .x:hover { background: var(--danger-soft); color: var(--danger); }
  .x:focus-visible { box-shadow: var(--ring); }
</style>
