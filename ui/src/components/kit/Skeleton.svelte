<script lang="ts">
  // a placeholder bar that shimmers while data is on its way
  interface Props {
    width?: string;
    height?: string;
    radius?: "xs" | "sm" | "md" | "pill";
  }
  let { width = "100%", height = "12px", radius = "xs" }: Props = $props();
</script>

<span
  class="sk m-shimmer"
  style:width
  style:height
  style:border-radius="var(--radius-{radius})"
  aria-hidden="true"
></span>

<style>
  .sk {
    display: block;
    flex: none;
    max-width: 100%;
  }
</style>
