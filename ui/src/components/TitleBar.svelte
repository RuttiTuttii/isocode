<script lang="ts" module>
  // the custom bar replaces the system frame on Windows only (tauri.windows.conf.json turns decorations off there).
  // macOS and Linux keep their native frame, so nothing renders. a plain browser tab can preview it with #/?titlebar=1
  import { inTauri } from "../lib/env";

  export function titleBarVisible(hash = ""): boolean {
    if (typeof window === "undefined") return false;
    if (inTauri()) {
      const nav = navigator as Navigator & { userAgentData?: { platform?: string } };
      const platform = nav.userAgentData?.platform ?? navigator.userAgent;
      return /windows/i.test(platform);
    }
    return /[?&]titlebar=1\b/.test(hash || location.hash) || /[?&]titlebar=1\b/.test(location.search);
  }
</script>

<script lang="ts">
  import { onMount } from "svelte";
  import AgentMark from "./ui/AgentMark.svelte";

  type AppWindow = import("@tauri-apps/api/window").Window;

  let win: AppWindow | null = null;
  let maximized = $state(false);

  // the bar is mounted exactly when it shows, the attribute gives every shell its height
  onMount(() => {
    document.documentElement.setAttribute("data-titlebar", "");
    let off: (() => void) | undefined;
    let gone = false;
    if (inTauri()) {
      void (async () => {
        const { getCurrentWindow } = await import("@tauri-apps/api/window");
        win = getCurrentWindow();
        const sync = async () => {
          try {
            maximized = (await win?.isMaximized()) ?? false;
          } catch {
            // permission or window gone, keep the last known state
          }
        };
        await sync();
        const unlisten = await win.onResized(sync);
        if (gone) unlisten();
        else off = unlisten;
      })();
    }
    return () => {
      gone = true;
      off?.();
      document.documentElement.removeAttribute("data-titlebar");
    };
  });

  const minimize = () => void win?.minimize();
  const toggle = () => {
    if (win) void win.toggleMaximize();
    else maximized = !maximized; // browser preview only
  };
  const close = () => void win?.close();
</script>

<header class="titlebar" role="toolbar" aria-label="Заголовок окна">
  <div class="drag" data-tauri-drag-region>
    <span class="brand" data-tauri-drag-region>
      <AgentMark size={16} still label="" />
      <span class="name" data-tauri-drag-region>IsoCode</span>
    </span>
  </div>
  <div class="controls">
    <button type="button" class="btn" aria-label="Свернуть" title="Свернуть" onclick={minimize}>
      <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><path d="M0 5.5h10" /></svg>
    </button>
    <button type="button" class="btn" aria-label={maximized ? "Восстановить" : "Развернуть"} title={maximized ? "Восстановить" : "Развернуть"} onclick={toggle}>
      {#if maximized}
        <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><path d="M2.5 2.5V.5h7v7h-2" /><rect x="0.5" y="2.5" width="7" height="7" /></svg>
      {:else}
        <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><rect x="0.5" y="0.5" width="9" height="9" /></svg>
      {/if}
    </button>
    <button type="button" class="btn close" aria-label="Закрыть" title="Закрыть" onclick={close}>
      <svg viewBox="0 0 10 10" width="10" height="10" aria-hidden="true"><path d="M0 0l10 10M10 0L0 10" /></svg>
    </button>
  </div>
</header>

<style>
  .titlebar {
    position: sticky; top: 0; z-index: calc(var(--z-toast) + 1);
    display: flex; align-items: stretch; height: var(--titlebar-h);
    background: var(--surface); border-bottom: 1px solid var(--border);
    user-select: none; -webkit-user-select: none;
  }
  .drag { flex: 1; min-width: 0; display: flex; align-items: center; padding-inline: var(--space-3); }
  .brand { display: inline-flex; align-items: center; gap: var(--space-2); pointer-events: none; }
  .name { font-size: var(--fs-sm); font-weight: 500; color: var(--text-muted); letter-spacing: 0.01em; }

  .controls { display: flex; flex: none; }
  .btn {
    display: grid; place-items: center; width: var(--titlebar-btn-w); height: 100%; padding: 0;
    border: 0; border-radius: 0; background: transparent; color: var(--text);
    cursor: default; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard);
  }
  .btn svg { fill: none; stroke: currentColor; stroke-width: 1; stroke-linecap: butt; pointer-events: none; }
  .btn:hover { background: var(--surface-sunken); }
  .btn:active { background: var(--border); }
  .btn.close:hover, .btn.close:active { background: var(--titlebar-danger); color: var(--titlebar-on-danger); }
  /* inset ring: the bar clips anything that draws outside the button */
  .btn:focus-visible { box-shadow: inset 0 0 0 2px var(--focus); border-radius: 0; }
</style>
