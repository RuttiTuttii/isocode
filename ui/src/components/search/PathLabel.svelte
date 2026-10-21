<script lang="ts">
  // a path in two parts: the directory shrinks with an ellipsis, the file name never does
  import { splitPath, type Range } from "../../lib/search";
  import Highlight from "./Highlight.svelte";

  let { path, ranges = [] }: { path: string; ranges?: Range[] } = $props();
  const parts = $derived(splitPath(path));
</script>

<span class="path" title={path}>
  {#if parts.dir}<span class="dir"><Highlight text={path} {ranges} from={0} to={parts.dir.length} /></span>{/if}
  <span class="name"><Highlight text={path} {ranges} from={parts.dir.length} to={path.length} /></span>
</span>

<style>
  .path { display: flex; min-width: 0; font: var(--fs-sm) var(--font-mono); }
  .dir { flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--text-muted); }
  .name { flex: none; white-space: nowrap; }
</style>
