<script lang="ts">
  // the question before removing or switching off a provider. it says what the step leaves behind, and when nothing active
  // is left it says so in a warning of its own: the tasks then run offline on templates
  import { dialog } from "../../lib/dialog";

  interface Props {
    title: string;
    // what happens, one line
    text: string;
    // consequences, each its own line; `severe` ones get the warning color
    notes?: { text: string; severe?: boolean }[];
    confirm: string;
    danger?: boolean;
    // runs the step; returns the core's error text, or "" to close
    onconfirm: () => Promise<string>;
    oncancel: () => void;
  }
  let { title, text, notes = [], confirm, danger = false, onconfirm, oncancel }: Props = $props();

  let busy = $state(false);
  let error = $state("");

  async function run() {
    if (busy) return;
    busy = true;
    error = "";
    error = await onconfirm();
    busy = false;
  }
</script>

<div class="scrim" aria-hidden="true"></div>
<div class="dlg" role="alertdialog" aria-modal="true" aria-labelledby="pc-h" aria-describedby="pc-d" tabindex="-1" use:dialog={{ onclose: oncancel, busy }}>
  <header>
    <span class="tile" class:danger><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 7V4h4v3M6 7l1 13h10l1-13M10 11v6M14 11v6" /></svg></span>
    <div>
      <h2 id="pc-h">{title}</h2>
      <p id="pc-d">{text}</p>
    </div>
  </header>
  {#if notes.length || error}
    <ul class="notes">
      {#each notes as n (n.text)}
        <li class="m-rise" class:severe={n.severe}>
          <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">{#if n.severe}<path d="M12 4 3 20h18z M12 10v4 M12 17v.01" />{:else}<circle cx="12" cy="12" r="8" /><path d="M12 11v5M12 8v.01" />{/if}</svg>
          <span>{n.text}</span>
        </li>
      {/each}
      {#if error}
        <li class="severe err m-rise" role="alert"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg><span>{error}</span></li>
      {/if}
    </ul>
  {/if}
  <footer>
    <button class="btn btn-ghost" type="button" data-autofocus disabled={busy} onclick={oncancel}>Отмена</button>
    <button class="btn btn-primary confirm m-press" class:danger type="button" aria-busy={busy} disabled={busy} onclick={() => void run()}>
      {#if busy}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Выполняем…{:else}{confirm}{/if}
    </button>
  </footer>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: var(--z-modal); background: var(--overlay); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .dlg { position: fixed; z-index: var(--z-modal); left: 0; right: 0; top: var(--dialog-top); margin: 0 auto; width: min(460px, 100% - var(--space-6)); display: flex; flex-direction: column; background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3); animation: m-scale var(--dur-base) var(--ease-out) both; outline: none; }
  header { display: flex; gap: var(--space-3); align-items: flex-start; padding: var(--space-5) var(--space-5) var(--space-3); }
  h2 { margin: 0; font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
  header p { margin: var(--space-1) 0 0; font-size: var(--fs-sm); color: var(--text-muted); }
  .tile.danger { color: var(--mark-err); }
  .notes { list-style: none; margin: 0; padding: 0 var(--space-5) var(--space-3); display: grid; gap: var(--space-2); }
  .notes li { display: grid; grid-template-columns: auto 1fr; gap: var(--space-2); align-items: start; padding: var(--space-2) var(--space-3); border: 1px solid var(--border); border-left-width: 3px; border-radius: var(--radius-sm); background: var(--surface); font-size: var(--fs-sm); }
  .notes li .ico { margin-top: 2px; color: var(--text-muted); width: 0.875rem; height: 0.875rem; }
  .notes li.severe { border-color: color-mix(in oklab, var(--warning) 40%, transparent); border-left-color: var(--warning); background: var(--warning-soft); }
  .notes li.severe .ico { color: var(--warning); }
  .notes li.err { border-color: color-mix(in oklab, var(--danger) 40%, transparent); border-left-color: var(--danger); background: var(--danger-soft); }
  .notes li.err .ico { color: var(--danger); }
  footer { display: flex; justify-content: flex-end; gap: var(--space-2); padding: var(--space-3) var(--space-5); border-top: 1px solid var(--border); background: var(--surface); border-radius: 0 0 var(--radius-lg) var(--radius-lg); }
  .confirm.danger { background: var(--danger); border-color: var(--danger); color: var(--text-inverse); }
  .confirm.danger:hover:not(:disabled) { background: color-mix(in oklab, var(--danger) 82%, var(--text)); border-color: transparent; }
  .btn:focus-visible { box-shadow: var(--ring); }
</style>
