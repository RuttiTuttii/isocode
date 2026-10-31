<script lang="ts">
  // attached files above the textarea inside the card. chips pop in, shrink out, neighbours glide (flip)
  import { flip } from "svelte/animate";
  import Icon from "../../kit/Icon.svelte";
  import { midTrim } from "../../kit/format";
  import { ease, enter, leave, ms } from "../../kit/motion";

  interface Props {
    paths: string[];
    onremove?: (path: string) => void;
  }
  let { paths, onremove }: Props = $props();
</script>

{#if paths.length > 0}
  <ul class="chips" aria-label="Приложенные файлы">
    {#each paths as p (p)}
      <li
        class="chip"
        title={p}
        animate:flip={{ duration: ms("--dur-base"), easing: ease("--ease-out") }}
        in:enter={{ scale: 0.82, curve: "--ease-spring" }}
        out:leave={{ scale: 0.9 }}
      >
        <Icon name={p.endsWith("/") ? "folder" : "file"} size={12} />
        <span class="x-path">{midTrim(p, 38)}</span>
        {#if onremove}
          <button type="button" class="x" aria-label="Убрать {p}" onclick={() => onremove?.(p)}>
            <Icon name="x" size={12} />
          </button>
        {/if}
      </li>
    {/each}
  </ul>
{/if}

<style>
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin: 0; padding: 0; list-style: none; }
  .chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    height: 24px;
    max-width: 320px;
    padding: 0 2px 0 8px;
    border: 1px solid var(--border);
    border-radius: var(--radius-pill);
    background: var(--surface);
    color: var(--text-muted);
    font: 400 var(--fs-xs) / 1 var(--font-mono);
  }
  .x-path { min-width: 0; overflow: hidden; white-space: nowrap; color: var(--text); }
  .x {
    display: grid;
    place-items: center;
    width: 20px;
    height: 20px;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard);
  }
  .x:hover { background: var(--danger-soft); color: var(--danger); }
  .x:focus-visible { box-shadow: var(--ring); }
</style>
