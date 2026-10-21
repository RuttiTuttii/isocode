<script lang="ts">
  // calligraphy for each setup step, drawn as pen strokes. a broad nib is faked by repeating every path
  // a few times along the 45deg nib angle: strokes across the nib come out thick, strokes along it hairline.
  // every copy draws with the same .m-ink dash animation, so together they read as one stroke of the pen.
  // the resting geometry is the finished drawing, reduced motion just shows it
  import type { StepId } from "../../lib/setup";

  let { name }: { name: StepId | "critical" | "done" } = $props();

  // accent strokes take the brand colour, danger ones the error colour (the critical screen only)
  type Stroke = { d: string; accent?: boolean; danger?: boolean };

  const art: Record<StepId | "critical" | "done", Stroke[]> = {
    // a level line with one tick: the machine is measured before anything is built on it
    computer: [
      { d: "M12 70 L306 70" },
      { d: "M44 70 L44 54 M88 70 L88 58 M132 70 L132 54 M176 70 L176 42 M220 70 L220 54 M264 70 L264 58" },
      { d: "M176 42 C190 18 214 14 238 24", accent: true },
    ],
    // a spoken loop: a question goes out, an answer curls back
    model: [
      { d: "M14 62 C34 22 88 20 100 48 C110 74 72 86 64 62 C56 38 108 26 150 42 C192 58 218 66 256 44 C274 34 288 30 302 34" },
      { d: "M236 82 L262 30", accent: true },
    ],
    // a confident line that is cut short: the slash crosses it and only a loose end goes on
    critical: [
      { d: "M10 62 C44 60 66 38 98 40 C128 42 140 64 170 62 C180 61 186 58 190 55" },
      { d: "M204 86 L240 12", accent: true, danger: true },
      { d: "M258 58 C270 57 280 62 290 64" },
    ],
    // a long sweeping check with a curl at the end (the critical screen when the problem went away)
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
