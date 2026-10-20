<script lang="ts">
  // calligraphy for each setup step, drawn as pen strokes. a broad nib is faked by repeating every path
  // a few times along the 45deg nib angle: strokes across the nib come out thick, strokes along it hairline.
  // every copy draws with the same .m-ink dash animation, so together they read as one stroke of the pen.
  // the resting geometry is the finished drawing, reduced motion just shows it
  import type { StepId } from "../../lib/setup";

  let { name }: { name: StepId | "critical" } = $props();

  // accent strokes take the brand colour, danger ones the error colour (the critical screen only)
  type Stroke = { d: string; accent?: boolean; danger?: boolean };

  const art: Record<StepId | "critical", Stroke[]> = {
    // a looping swash that lifts into the brand slash
    welcome: [
      { d: "M10 70 C38 72 58 34 92 34 C120 34 116 72 90 71 C64 70 86 30 134 38 C176 45 196 72 236 62 C258 56 268 46 276 38" },
      { d: "M266 84 L300 14", accent: true },
    ],
    // a trunk with a branch that leaves and merges back: the repository the agent will work in
    project: [
      { d: "M14 72 C90 72 160 72 306 72" },
      { d: "M64 72 C96 72 100 30 136 30 L198 30 C234 30 238 72 270 72" },
      { d: "M167 30 m-7 0 a7 7 0 1 0 14 0 a7 7 0 1 0 -14 0", accent: true },
    ],
    // a spoken loop: a question goes out, an answer curls back
    provider: [
      { d: "M14 62 C34 22 88 20 100 48 C110 74 72 86 64 62 C56 38 108 26 150 42 C192 58 218 66 256 44 C274 34 288 30 302 34" },
      { d: "M236 82 L262 30", accent: true },
    ],
    // a level line with one tick: the machine is measured before anything is built on it
    system: [
      { d: "M12 70 L306 70" },
      { d: "M44 70 L44 54 M88 70 L88 58 M132 70 L132 54 M176 70 L176 42 M220 70 L220 54 M264 70 L264 58" },
      { d: "M176 42 C190 18 214 14 238 24", accent: true },
    ],
    // a heartbeat across the page: the core is alive and the runtime answers
    environment: [
      { d: "M12 56 L78 56 C92 56 94 18 108 18 C122 18 118 84 134 84 C148 84 146 38 162 38 C176 38 174 56 190 56 L308 56" },
      { d: "M222 74 L240 38", accent: true },
    ],
    // a container drawn in one stroke, the slash isolated inside it
    sandbox: [
      { d: "M14 44 C30 24 48 18 76 18 L242 18 C254 18 262 24 262 34 L262 66 C262 76 254 82 242 82 L78 82 C66 82 60 76 60 66 L60 30" },
      { d: "M150 68 L170 32", accent: true },
    ],
    // a confident line that is cut short: the slash crosses it and only a loose end goes on
    critical: [
      { d: "M10 62 C44 60 66 38 98 40 C128 42 140 64 170 62 C180 61 186 58 190 55" },
      { d: "M204 86 L240 12", accent: true, danger: true },
      { d: "M258 58 C270 57 280 62 290 64" },
    ],
    // a long sweeping check with a curl at the end
    done: [
      { d: "M40 50 C58 54 76 64 96 80 C136 46 196 20 278 14 C294 13 302 20 296 28 C290 36 278 30 284 22" },
    ],
  };

  // the brand slash runs along the usual nib angle and would come out a hairline, so its nib is turned 90deg
  const nib = [0, 1, 2, 3];
</script>

<svg class="ink" viewBox="0 0 320 96" aria-hidden="true" focusable="false">
  {#each art[name] as stroke, i (i)}
    <g class:accent={stroke.accent} class:danger={stroke.danger} style="--n:{i}">
      {#each nib as k (k)}
        <path class="m-ink" d={stroke.d} pathLength="1" transform="translate({k * 0.85} {(stroke.accent ? k : -k) * 0.85})" />
      {/each}
    </g>
  {/each}
</svg>

<style>
  .ink { display: block; width: 100%; max-width: 320px; height: auto; overflow: visible; fill: none; stroke: currentColor; stroke-width: 1.5; stroke-linecap: butt; stroke-linejoin: round; color: var(--text); }
  .accent { color: var(--mark-accent); }
  .accent.danger { color: var(--danger); }
  /* strokes follow each other like a hand lifting and setting down the pen */
  path { animation-delay: calc(var(--n) * var(--dur-ink) * 0.7); }
</style>
