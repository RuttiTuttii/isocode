<script lang="ts">
  // a quiet arc that turns with m-spin; stops (and stays readable as a static arc) when motion is off
  interface Props {
    size?: number;
    label?: string;
  }
  let { size = 14, label }: Props = $props();
</script>

<svg
  class="x-spin m-spin"
  width={size}
  height={size}
  viewBox="0 0 16 16"
  role={label ? "status" : undefined}
  aria-label={label}
  aria-hidden={label ? undefined : "true"}
>
  <circle cx="8" cy="8" r="6" class="track" />
  <path d="M8 2a6 6 0 0 1 6 6" class="arc" />
</svg>

<style>
  .x-spin {
    flex: none;
    display: block;
    fill: none;
    stroke-width: 1.75;
    stroke-linecap: round;
  }
  .track {
    stroke: currentColor;
    opacity: 0.18;
  }
  .arc {
    stroke: currentColor;
  }
</style>
