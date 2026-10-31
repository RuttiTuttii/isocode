<script lang="ts">
  // one stroke icon from icons.ts. ink draws the paths with a pen stroke (m-ink) once on mount
  import { icons, type IconName } from "./icons";

  interface Props {
    name: IconName;
    size?: number;
    ink?: boolean;
    label?: string; // set only when the icon carries meaning on its own
  }
  let { name, size = 16, ink = false, label }: Props = $props();
</script>

<svg
  class="icon"
  width={size}
  height={size}
  viewBox="0 0 16 16"
  aria-hidden={label ? undefined : "true"}
  role={label ? "img" : undefined}
  aria-label={label}
  style:--dur-ink={ink ? "var(--dur-slow)" : undefined}
>
  {#each icons[name] as d, i (i)}
    <path {d} class:m-ink={ink} pathLength={ink ? 1 : undefined} style:--i={i} />
  {/each}
</svg>

<style>
  .icon {
    flex: none;
    display: block;
    fill: none;
    stroke: currentColor;
    stroke-width: 1.5;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
</style>
