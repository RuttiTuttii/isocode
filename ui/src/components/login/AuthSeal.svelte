<script lang="ts">
  // the round seal with a check that draws itself: the request went through. it pops in with the spring easing,
  // the stroke follows (the reference's success circle, in the language of the existing pen strokes)
  let { size = 72 }: { size?: number } = $props();
</script>

<svg class="seal" viewBox="0 0 72 72" width={size} height={size} aria-hidden="true">
  <circle class="ring" cx="36" cy="36" r="32" />
  <path class="tick m-ink" pathLength="1" d="M23 37.5 32 46.5 50 26" />
</svg>

<style>
  .seal { display: block; overflow: visible; fill: none; animation: m-pop var(--dur-slower) var(--ease-spring) both; }
  .ring { stroke: var(--success); stroke-width: 3; fill: color-mix(in oklab, var(--success) 12%, transparent); }
  .tick { stroke: var(--success); stroke-width: 4.5; stroke-linecap: round; stroke-linejoin: round; animation-duration: var(--dur-slow); animation-delay: var(--dur-base); animation-timing-function: var(--ease-out); }
</style>
