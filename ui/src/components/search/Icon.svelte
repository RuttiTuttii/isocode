<script lang="ts">
  // the small line icons of search and filters, one stroke style
  const paths = {
    slash: "M15 4 9 20",
    msg: "M5 5h14v10H10l-4 4v-4H5z",
    file: "M7 3h7l4 4v14H7z M14 3v4h4",
    more: "M6 12h.01M12 12h.01M18 12h.01",
    x: "M7 7l10 10M17 7 7 17",
    err: "M12 8v5M12 16v.01",
    filter: "M4 6h16M7 12h10M10 18h4",
    search: "M20 20l-4.5-4.5",
    review: "M10 7h10M10 12h10M10 17h10M4 9l3-5",
    merged: "M5 12.5 10 17 19 7",
    failed: "M7 7l10 10M17 7 7 17",
  } as const;

  let { name, size = "1rem" }: { name: keyof typeof paths; size?: string } = $props();
</script>

<svg class="ico" viewBox="0 0 24 24" aria-hidden="true" style="width:{size};height:{size}">
  {#if name === "search"}<circle cx="11" cy="11" r="6" />{/if}
  {#if name === "err"}<circle cx="12" cy="12" r="8" />{/if}
  <path d={paths[name]} />
</svg>

<style>
  .ico { flex: none; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
</style>
