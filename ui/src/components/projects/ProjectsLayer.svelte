<script lang="ts">
  // mounted once in the workspace: the dialog, the toast and the window-wide keys of the projects
  // (new project, switcher). a browser preview can open the dialog or the switcher right away: #/?projects=dialog / switcher
  import { onMount } from "svelte";
  import { isNewProjectKey, isSwitcherKey } from "../../lib/projects";
  import { projects, projectUi } from "../../lib/projectStore.svelte";
  import { inTauri } from "../../lib/env";
  import NewProjectDialog from "./NewProjectDialog.svelte";
  import Ico from "./Ico.svelte";

  function onkeydown(e: KeyboardEvent) {
    if (isNewProjectKey(e)) {
      e.preventDefault();
      if (!projectUi.dialog) projectUi.openDialog();
    } else if (isSwitcherKey(e)) {
      e.preventDefault();
      if (!projectUi.dialog) projectUi.switcher = !projectUi.switcher;
    }
  }

  onMount(() => {
    if (inTauri()) return;
    const tokens = (new URLSearchParams(location.hash.split("?")[1] ?? "").get("projects") ?? "").split(",");
    void projects.ready.then(() => {
      if (tokens.includes("dialog")) projectUi.openDialog();
      else if (tokens.includes("switcher")) projectUi.switcher = true;
    });
  });
</script>

<svelte:window {onkeydown} />

{#if projectUi.dialog}<NewProjectDialog />{/if}

{#if projectUi.toast}
  {@const toast = projectUi.toast}
  {#key toast.id}
    <div class="toast" role="status">
      <Ico name="check" />
      <span>{toast.text}</span>
      {#if toast.undo}
        <button class="k-link" type="button" onclick={() => { toast.undo?.(); projectUi.hideToast(); }}>Вернуть</button>
      {/if}
      <button class="x" type="button" aria-label="Закрыть уведомление" onclick={() => projectUi.hideToast()}><Ico name="x" /></button>
    </div>
  {/key}
{/if}

<style>
  .toast {
    position: fixed; z-index: var(--z-toast); left: 0; right: 0; margin: 0 auto; bottom: var(--space-5); width: max-content; max-width: calc(100% - var(--space-6));
    display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-3) var(--space-2) var(--space-4);
    border: 1px solid var(--border); border-radius: var(--radius-pill); background: var(--surface-raised); box-shadow: var(--shadow-2); font-size: var(--fs-sm);
    animation: m-rise var(--dur-base) var(--ease-out) both;
  }
  .toast :global(.k-ico) { color: var(--success); }
  .x { display: grid; place-items: center; width: 1.75rem; height: 1.75rem; border: 0; border-radius: 50%; background: none; color: var(--text-muted); cursor: pointer; }
  .x:hover { color: var(--text); background: var(--surface); }
  .x:focus-visible { box-shadow: var(--ring); }
</style>
