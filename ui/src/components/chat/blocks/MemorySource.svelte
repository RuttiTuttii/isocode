<script lang="ts">
  // where a memory entry came from, always visible: the person's own words are a filled accent chip,
  // an agent's conclusion is a dashed outline. shared by the chat chip and the memory settings
  import type { MemoryScope, MemorySource } from "../../../lib/uiTypes";
  import Chip from "../../kit/Chip.svelte";

  interface Props {
    source: MemorySource;
    scope?: MemoryScope;
  }
  let { source, scope }: Props = $props();
</script>

<span class="ms">
  {#if scope}<Chip>{scope === "global" ? "глобально" : "проект"}</Chip>{/if}
  {#if source === "user_said"}
    <Chip tone="accent" solid icon="quote" title="Запись сделана по твоим словам">твои слова</Chip>
  {:else}
    <Chip tone="accent" dashed icon="spark" title="Агент решил сам, это не твои слова">вывод агента</Chip>
  {/if}
</span>

<style>
  .ms { display: inline-flex; gap: 4px; flex-wrap: wrap; }
</style>
