<script lang="ts">
  // a stage that looks like the place a component will live in, plus a small journal of the callbacks it fired
  import type { Snippet } from "svelte";

  type Log = (name: string, ...args: unknown[]) => void;
  interface Props {
    title: string;
    note?: string;
    kind?: "chat" | "settings" | "plain" | "composer";
    children: Snippet<[Log]>;
  }
  let { title, note, kind = "plain", children }: Props = $props();

  interface Entry {
    n: number;
    name: string;
    args: string;
  }
  let entries = $state<Entry[]>([]);
  let n = 0;

  // keep the last 6 calls; long payloads are cut so the journal stays one line each
  const log: Log = (name, ...args) => {
    let text = "";
    try {
      text = args.map((a) => (typeof a === "string" ? JSON.stringify(a) : JSON.stringify(a) ?? String(a))).join(", ");
    } catch {
      text = String(args);
    }
    if (text.length > 160) text = `${text.slice(0, 160)}…`;
    entries = [{ n: ++n, name, args: text }, ...entries].slice(0, 6);
  };
</script>

<section class="frame">
  <header class="fh">
    <h3 class="ft">{title}</h3>
    {#if note}<p class="fn">{note}</p>{/if}
  </header>
  <div class="stage kind-{kind}">
    {#if kind === "chat"}
      <div class="turn">
        <span class="avatar" aria-hidden="true">/</span>
        <div class="col">{@render children(log)}</div>
      </div>
    {:else}
      {@render children(log)}
    {/if}
  </div>
  <div class="log" aria-label="Журнал колбэков">
    {#if entries.length === 0}
      <span class="none">колбэков пока не было</span>
    {:else}
      {#each entries as e (e.n)}
        <div class="row m-fade"><span class="name">{e.name}</span><span class="args">({e.args})</span></div>
      {/each}
    {/if}
  </div>
</section>

<style>
  .frame { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
  .fh { display: flex; align-items: baseline; gap: var(--space-3); flex-wrap: wrap; }
  .ft { margin: 0; font: 600 var(--fs-sm) / 1.3 var(--font-sans); }
  .fn { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); }
  .stage {
    min-width: 0;
    padding: var(--space-5);
    border: 1px dashed var(--border);
    border-radius: var(--radius-md);
    background: var(--bg);
  }
  .kind-settings { max-width: 880px; padding: var(--space-6) var(--space-5); }
  .kind-composer { padding-top: var(--space-8); }
  .turn { display: flex; gap: 16px; max-width: 760px; margin: 0 auto; }
  .avatar {
    flex: none;
    display: grid;
    place-items: center;
    width: 38px;
    height: 38px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
    color: var(--accent-text);
    font: 400 var(--fs-md) / 1 var(--font-display);
  }
  .col { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 12px; }
  .log {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-height: 26px;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--surface-sunken);
    font: 400 var(--fs-2xs) / 1.5 var(--font-mono);
    color: var(--text-muted);
  }
  .row { display: flex; gap: 4px; min-width: 0; white-space: nowrap; }
  .name { color: var(--accent-text); }
  .args { overflow: hidden; text-overflow: ellipsis; }
  .none { opacity: 0.8; }
</style>
