<script lang="ts" module>
export type MarkState =
    | "idle"
    | "thinking"
    | "reading"
    | "running"
    | "reviewing"
    | "merging"
    | "waiting"
    | "done"
    | "error";
</script>

<script lang="ts">
  // the agent's living logo. every work state has its own glyph and motion:
  // thinking = rays breathe in and out, reading = a book flips pages, running = a console with a
  // chasing border, reviewing = a scan beam over a document, merging = two branches flow into one,
  // waiting = bouncing dots, done / error = drawn check / shaken cross
  interface Props {
    state?: MarkState;
    size?: number;
    label?: string;
  }

  let { state = "idle", size = 32, label = "" }: Props = $props();

  const rays = Array.from({ length: 8 }, (_, i) => i);
</script>

<span class="mark s-{state}" style="width:{size}px;height:{size}px" role="img" aria-label={label || state}>
  {#key state}
    <svg viewBox="0 0 32 32" class="glyph">
      {#if state === "idle" || state === "thinking"}
        <g class="spark">
          {#each rays as i (i)}
            <g transform="rotate({i * 45} 16 16)">
              <line class="ray" style="--i:{i}" x1="16" y1="13" x2="16" y2="3.5" />
            </g>
          {/each}
        </g>
      {:else if state === "reading"}
        <path class="cover" d="M16 9.5C12 7.5 7.5 7.5 4 8.8V24.5C7.5 23.2 12 23.2 16 25.2C20 23.2 24.5 23.2 28 24.5V8.8C24.5 7.5 20 7.5 16 9.5Z" />
        <path class="spine" d="M16 9.5V25.2" />
        {#each [0, 1, 2] as p (p)}
          <path class="page" style="--p:{p}" d="M16 9.5C20 7.5 24.5 7.5 28 8.8V24.5C24.5 23.2 20 23.2 16 25.2Z" />
        {/each}
      {:else if state === "running"}
        <rect class="frame-base" x="4" y="6" width="24" height="20" rx="6" />
        <rect class="frame-chase" x="4" y="6" width="24" height="20" rx="6" pathLength="100" />
        <path class="prompt" d="M10.5 12.5l4.5 3.5-4.5 3.5" />
        <line class="cursor" x1="17.5" y1="20" x2="22" y2="20" />
      {:else if state === "reviewing"}
        <rect class="doc" x="7" y="4.5" width="18" height="23" rx="4" />
        {#each [0, 1, 2, 3] as l (l)}
          <line class="doc-line" style="--l:{l}" x1="11" y1={10 + l * 4.2} x2={l === 3 ? 17 : 21} y2={10 + l * 4.2} />
        {/each}
        <rect class="beam" x="7" y="6" width="18" height="3" rx="1.5" />
      {:else if state === "merging"}
        <path class="branch-base" d="M7 6.5C7 17 16 14 16 24.5" />
        <path class="branch-base" d="M25 6.5C25 17 16 14 16 24.5" />
        <path class="branch-flow" style="--b:0" d="M7 6.5C7 17 16 14 16 24.5" pathLength="1" />
        <path class="branch-flow" style="--b:1" d="M25 6.5C25 17 16 14 16 24.5" pathLength="1" />
        <circle class="node" cx="7" cy="6" r="2.6" />
        <circle class="node" cx="25" cy="6" r="2.6" />
        <circle class="node end" cx="16" cy="25" r="3.2" />
      {:else if state === "waiting"}
        <circle class="dot" style="--d:0" cx="7" cy="16" r="2.6" />
        <circle class="dot" style="--d:1" cx="16" cy="16" r="2.6" />
        <circle class="dot" style="--d:2" cx="25" cy="16" r="2.6" />
      {:else if state === "done"}
        <circle class="ring" cx="16" cy="16" r="11.5" pathLength="1" />
        <path class="tick" d="M10.5 16.5l4 4 7.5-9" pathLength="1" />
      {:else if state === "error"}
        <g class="shake">
          <circle class="ring" cx="16" cy="16" r="11.5" pathLength="1" />
          <path class="tick" d="M11.5 11.5l9 9M20.5 11.5l-9 9" pathLength="1" />
        </g>
      {/if}
    </svg>
  {/key}
</span>

<style>
  .mark { display: inline-grid; place-items: center; flex: none; color: var(--accent-strong); transition: color var(--dur-base) var(--ease-standard); }
  .glyph { width: 100%; height: 100%; overflow: visible; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; animation: m-pop var(--dur-slow) var(--ease-spring) both; }

  .s-done { color: var(--success); }
  .s-error { color: var(--danger); }
  .s-waiting { color: var(--warning); }
  .s-reviewing { color: var(--info); }
  .s-merging { color: var(--success); }

  /* thinking: rays breathe out of sync while the whole spark turns in small steps */
  .ray { transform-box: view-box; transform-origin: 16px 16px; }
  .s-idle .ray { animation: ray-idle 4.8s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.25s); }
  .s-thinking .spark { transform-box: view-box; transform-origin: 16px 16px; animation: spark-turn 3.2s var(--ease-in-out) infinite; }
  .s-thinking .ray { animation: ray-think 1.6s var(--ease-in-out) infinite; animation-delay: calc(var(--i) * 0.14s); }
  @keyframes ray-idle { 50% { transform: scaleY(0.78); opacity: 0.7; } }
  @keyframes ray-think { 0%, 100% { transform: scaleY(0.38); } 50% { transform: scaleY(1.12); } }
  @keyframes spark-turn { 0%, 15% { transform: rotate(0); } 50%, 65% { transform: rotate(45deg); } 100% { transform: rotate(90deg); } }

  /* reading: three pages flip around the spine one after another */
  .cover { stroke-width: 2; fill: color-mix(in srgb, currentColor 8%, transparent); }
  .spine { stroke-width: 1.6; opacity: 0.6; }
  .page { stroke-width: 1.4; fill: color-mix(in srgb, currentColor 22%, var(--surface-raised)); transform-box: view-box; transform-origin: 16px 16px; animation: page-flip 2.1s var(--ease-in-out) infinite; animation-delay: calc(var(--p) * 0.38s); }
  @keyframes page-flip { 0% { transform: scaleX(1); } 45%, 100% { transform: scaleX(-1); } 46%, 99% { opacity: 1; } 100% { opacity: 0; } }

  /* running: a bright segment chases around the console frame */
  .frame-base { stroke-width: 1.8; opacity: 0.28; }
  .frame-chase { stroke-width: 2.4; stroke-dasharray: 22 78; animation: chase 1.4s linear infinite; }
  .prompt { stroke-width: 2.4; }
  .cursor { stroke-width: 2.4; animation: m-blink 0.9s steps(1) infinite; }
  @keyframes chase { to { stroke-dashoffset: -100; } }

  /* reviewing: a beam sweeps the document and each line lights as it passes */
  .doc { stroke-width: 2; }
  .doc-line { stroke-width: 1.8; opacity: 0.3; animation: line-lit 2.2s var(--ease-in-out) infinite; animation-delay: calc(var(--l) * 0.42s); }
  .beam { fill: currentColor; stroke: none; opacity: 0.35; animation: beam 2.2s var(--ease-in-out) infinite; }
  @keyframes beam { 0% { transform: translateY(0); } 50% { transform: translateY(15px); } 100% { transform: translateY(0); } }
  @keyframes line-lit { 0%, 100% { opacity: 0.3; } 20% { opacity: 1; } 45% { opacity: 0.3; } }

  /* merging: dashes run down both branches and the target node pulses on arrival */
  .branch-base { stroke-width: 1.8; opacity: 0.25; }
  .branch-flow { stroke-width: 2.6; stroke-dasharray: 0.22 0.78; animation: flow 1.5s linear infinite; animation-delay: calc(var(--b) * 0.2s); }
  .node { fill: currentColor; stroke: none; }
  .node.end { transform-box: fill-box; transform-origin: center; animation: node-pulse 1.5s var(--ease-in-out) infinite; }
  @keyframes flow { from { stroke-dashoffset: 0; } to { stroke-dashoffset: -1; } }
  @keyframes node-pulse { 60%, 100% { transform: scale(1.25); } 80% { transform: scale(0.9); } }

  /* waiting: a relaxed three-dot bounce */
  .dot { fill: currentColor; stroke: none; animation: dot-bounce 1.2s var(--ease-in-out) infinite; animation-delay: calc(var(--d) * 0.16s); }
  @keyframes dot-bounce { 0%, 60%, 100% { transform: translateY(0); } 30% { transform: translateY(-6px); } }

  /* done and error: the ring and the symbol draw themselves */
  .ring { stroke-dasharray: 1; stroke-dashoffset: 1; animation: draw 0.55s var(--ease-out) forwards; }
  .tick { stroke-dasharray: 1; stroke-dashoffset: 1; animation: draw 0.4s var(--ease-out) 0.35s forwards; }
  .shake { transform-box: view-box; transform-origin: 16px 16px; animation: shake 0.5s var(--ease-out) 0.7s both; }
  @keyframes draw { to { stroke-dashoffset: 0; } }
  @keyframes shake { 20% { transform: translateX(-3px); } 40% { transform: translateX(3px); } 60% { transform: translateX(-2px); } 80% { transform: translateX(1.5px); } }

  @media (prefers-reduced-motion: reduce) {
    .glyph, .glyph * { animation: none !important; }
    .ring, .tick { stroke-dashoffset: 0; }
  }
  :global(:root[data-motion="off"]) .glyph, :global(:root[data-motion="off"]) .glyph * { animation: none !important; }
  :global(:root[data-motion="off"]) .ring, :global(:root[data-motion="off"]) .tick { stroke-dashoffset: 0; }
</style>
