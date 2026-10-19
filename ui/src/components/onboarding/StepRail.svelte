<script lang="ts">
  // left rail of the setup: wordmark with the living slash, the steps threaded on one line, and the
  // theme and motion switches so the very first screen can already be read the way the user prefers.
  // on narrow windows it folds into a top bar with a single progress line
  import MarkTile from "../ui/MarkTile.svelte";
  import Toggle from "../ui/Toggle.svelte";
  import { steps } from "../../lib/setup";
  import type { MarkState } from "../../lib/marks";
  import { preferences } from "../../lib/theme.svelte";

  let { index, mark, reentry }: { index: number; mark: MarkState; reentry: boolean } = $props();

  const progress = $derived(index / (steps.length - 1));
</script>

<aside class="rail">
  <div class="brand">
    <MarkTile state={mark} size={40} />
    <span class="word">isocode<span class="slash">/</span></span>
  </div>
  <p class="t-label kicker">{reentry ? "повторная настройка" : "первый запуск"}</p>

  <ol aria-label="Шаги настройки">
    {#each steps as item, i (item.id)}
      <li class:now={i === index} class:done={i < index} aria-current={i === index ? "step" : undefined}>
        <span class="node" aria-hidden="true">
          {#if i < index}
            <svg viewBox="0 0 16 16"><path class="m-ink" pathLength="1" d="M3.5 8.5l3 3 6-7" /></svg>
          {:else}
            <span class="num t-num">{i + 1}</span>
          {/if}
        </span>
        <span class="txt">
          <b>{item.title}</b>
          <small>{item.hint}</small>
          <span class="sr-only">{i < index ? ", выполнено" : i === index ? ", текущий шаг" : ""}</span>
        </span>
      </li>
    {/each}
  </ol>

  <div class="mini" aria-hidden="true">
    <span class="t-label">{steps[index]?.title}</span>
    <span class="track"><span class="fill" style="transform:scaleX({progress})"></span></span>
  </div>

  <footer>
    <Toggle label="тёмная тема" checked={preferences.theme === "dark"} onchange={(on) => preferences.setTheme(on ? "dark" : "light")} />
    <Toggle label="без анимаций" checked={preferences.motion === "off"} onchange={(on) => preferences.setMotion(on ? "off" : "full")} />
    <p class="lock">
      <svg viewBox="0 0 16 16" aria-hidden="true"><rect x="3.5" y="7" width="9" height="6.5" rx="1.5" /><path d="M5.5 7V5.2a2.5 2.5 0 0 1 5 0V7" /></svg>
      Ключи остаются на этом компьютере
    </p>
  </footer>
</aside>

<style>
  .rail { position: relative; display: flex; flex-direction: column; gap: var(--space-5); padding: var(--space-6) var(--space-5) var(--space-5) var(--space-6); background: var(--surface); border-right: 1px solid var(--border); }
  .brand { display: flex; align-items: center; gap: var(--space-3); }
  .word { font: 400 var(--fs-2xl) / 1 var(--font-display); letter-spacing: var(--tracking-display); color: var(--text); }
  .slash { color: var(--accent); margin-left: 1px; }
  .kicker { margin: calc(var(--space-3) * -1) 0 0 calc(40px + var(--space-3)); }

  ol { list-style: none; margin: var(--space-3) 0 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-4); }
  li { position: relative; display: flex; gap: var(--space-3); align-items: flex-start; color: var(--text-faint); transition: color var(--dur-base) var(--ease-standard); }
  /* the thread between nodes: a quiet track, and an ink fill that grows down once a step is behind */
  li:not(:last-child)::before, li:not(:last-child)::after { content: ""; position: absolute; left: 11.5px; top: 28px; bottom: calc(var(--space-4) * -1 + 4px); width: 1px; background: var(--border); }
  li:not(:last-child)::after { background: var(--mark-ok); transform: scaleY(0); transform-origin: top; transition: transform var(--dur-slow) var(--ease-out); }
  li.done::after { transform: scaleY(1); }
  li.now { color: var(--text); }
  li.done { color: var(--text-muted); }

  .node { position: relative; display: grid; place-items: center; width: 24px; height: 24px; flex: none; border: 1px solid var(--border-strong); border-radius: 50%; background: var(--surface); font-size: var(--fs-2xs); transition: border-color var(--dur-base) var(--ease-standard), background-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-base) var(--ease-standard); }
  li.now .node { border-color: var(--accent-strong); background: var(--accent-soft); color: var(--accent-text); box-shadow: 0 0 0 4px color-mix(in srgb, var(--accent-soft) 70%, transparent); font-weight: 600; }
  li.done .node { border-color: var(--mark-ok); background: var(--success-soft); color: var(--success); }
  .node svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; --dur-ink: var(--dur-slow); }

  .txt { display: flex; flex-direction: column; gap: 1px; min-width: 0; padding-top: 2px; }
  .txt b { font-size: var(--fs-sm); font-weight: 500; line-height: var(--lh-snug); }
  li.now .txt b { font-weight: 600; }
  .txt small { font-size: var(--fs-2xs); line-height: 1.35; color: var(--text-faint); }
  li.now .txt small { color: var(--text-muted); }

  .mini { display: none; }

  footer { margin-top: auto; display: flex; flex-direction: column; gap: var(--space-2); padding-top: var(--space-4); border-top: 1px solid var(--border); }
  .lock { display: flex; align-items: center; gap: var(--space-2); margin: var(--space-1) 0 0; font-size: var(--fs-2xs); color: var(--text-muted); }
  .lock svg { width: 14px; height: 14px; flex: none; fill: none; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; }

  .sr-only { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  @media (max-width: 820px) {
    .rail { flex-direction: row; flex-wrap: wrap; align-items: center; gap: var(--space-3) var(--space-4); padding: var(--space-3) var(--space-4); border-right: 0; border-bottom: 1px solid var(--border); }
    .word { font-size: var(--fs-xl); }
    .kicker, .lock, ol { display: none; }
    .mini { display: flex; flex-direction: column; gap: var(--space-2); flex: 1 1 140px; order: 3; }
    .track { display: block; height: 2px; background: var(--border); border-radius: var(--radius-pill); overflow: hidden; }
    .fill { display: block; height: 100%; background: var(--mark-accent); transform-origin: left; transition: transform var(--dur-slower) var(--ease-out); }
    footer { order: 2; margin: 0 0 0 auto; padding: 0; border: 0; flex-direction: row; gap: var(--space-4); }
  }
</style>
