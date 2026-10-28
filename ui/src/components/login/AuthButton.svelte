<script lang="ts">
  // the main button of a page: grey until the fields are filled, `ready` after that. while a request runs it says what it
  // does ("Вход...") and jitters 2px at 0.1 s, the way the reference's "Authorizing..." does; lower motion levels only change the text
  import { motionLevel } from "../../lib/motion";

  let { label, busyLabel, ready, busy = false }: { label: string; busyLabel: string; ready: boolean; busy?: boolean } = $props();

  let el = $state<HTMLButtonElement>();

  $effect(() => {
    if (!busy || !el || motionLevel() !== "full") return;
    const jitter = el.animate([{ transform: "translateX(-2px)" }, { transform: "translateX(2px)" }], { duration: 100, iterations: Infinity, direction: "alternate" });
    return () => jitter.cancel();
  });
</script>

<button bind:this={el} class="go" class:ready class:busy type="submit" disabled={!ready || busy} aria-busy={busy}>{busy ? busyLabel : label}</button>

<style>
  .go { position: relative; width: 100%; height: calc(var(--control-h) + var(--space-1)); margin-top: var(--space-2); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-sunken); color: var(--text-faint); font: 600 var(--fs-md) / 1 var(--font-sans); cursor: not-allowed; overflow: hidden; transition: background-color var(--dur-slow) var(--ease-standard), color var(--dur-slow) var(--ease-standard), border-color var(--dur-slow) var(--ease-standard), transform var(--dur-fast) var(--ease-out), box-shadow var(--dur-fast) var(--ease-out); }
  .go.ready, .go.busy { background: var(--text); border-color: var(--text); color: var(--text-inverse); }
  .go.ready { cursor: pointer; }
  .go.ready:hover { background: var(--accent-strong); border-color: var(--accent-strong); transform: translateY(-1px); box-shadow: var(--shadow-2); }
  .go.ready:active { transform: scale(0.98); }
  .go.busy { cursor: progress; }
  /* a sheen runs over the button while it works */
  .go.busy::after { content: ""; position: absolute; inset: 0; background: linear-gradient(100deg, transparent 30%, color-mix(in oklab, var(--text-inverse) 28%, transparent) 50%, transparent 70%) 0 0 / 200% 100%; animation: m-shimmer 1.4s linear infinite; }
  :global(:root[data-motion="off"]) .go.busy::after, :global(:root[data-motion="reduced"]) .go.busy::after { animation: none; }
  @media (prefers-reduced-motion: reduce) { :global(:root:not([data-motion="full"])) .go.busy::after { animation: none; } }
</style>
