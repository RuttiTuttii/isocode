<script lang="ts">
  // a skill that rode in this turn: "Скилл · имя"
  import type { SkillChipData } from "../../../lib/uiTypes";
  import Chip from "../../kit/Chip.svelte";

  let { data }: { data: SkillChipData } = $props();
</script>

<div class="row m-pop">
  <Chip tone="info" size="md" icon="skill" title={data.name}>Скилл · <span class="n">{data.name}</span></Chip>
</div>

<style>
  .row { display: flex; transform-origin: left center; }
  .n { font-family: var(--font-mono); }
</style>
