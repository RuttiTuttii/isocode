<script lang="ts">
  // renders a list of blocks. delegations nest, so this component and Delegation render each other
  import { segments, type Block, type Inspectable } from "../../lib/chat";
  import Terminal from "./Terminal.svelte";
  import Thinking from "./Thinking.svelte";
  import PlanList from "./PlanList.svelte";
  import DiffCard from "./DiffCard.svelte";
  import ChoiceCard from "./ChoiceCard.svelte";
  import VerdictCard from "./VerdictCard.svelte";
  import McpCall from "./McpCall.svelte";
  import RepairNotice from "./RepairNotice.svelte";
  import TaskCard from "./TaskCard.svelte";
  import Delegation from "./Delegation.svelte";

  interface Props {
    blocks: Block[];
    oninspect: (item: Inspectable) => void;
    onpick: (id: string) => void;
    onmerge: () => void;
    onstop: () => void;
  }

  let { blocks, oninspect, onpick, onmerge, onstop }: Props = $props();
</script>

{#each blocks as block (block.id)}
  <div class="block m-rise">
    {#if block.kind === "text"}
      <p class:m-caret={block.streaming}>{#each segments(block.text) as seg, i (i)}{#if seg.code}<code>{seg.text}</code>{:else}{seg.text}{/if}{/each}</p>
    {:else if block.kind === "thinking"}<Thinking {block} />
    {:else if block.kind === "plan"}<PlanList {block} />
    {:else if block.kind === "terminal"}<Terminal {block} {oninspect} />
    {:else if block.kind === "diff"}<DiffCard {block} {oninspect} />
    {:else if block.kind === "choice"}<ChoiceCard {block} {onpick} />
    {:else if block.kind === "verdict"}<VerdictCard {block} {onmerge} />
    {:else if block.kind === "mcp"}<McpCall {block} {oninspect} />
    {:else if block.kind === "repair"}<RepairNotice {block} />
    {:else if block.kind === "task"}<TaskCard {block} />
    {:else if block.kind === "delegation"}<Delegation {block} {oninspect} {onpick} {onmerge} {onstop} />
    {/if}
  </div>
{/each}

<style>
  .block { min-width: 0; }
  p { margin: 0; line-height: var(--lh-body); text-wrap: pretty; }
  p :global(code) { font: 0.86em var(--font-mono); padding: 1px 6px; background: var(--surface-sunken); border: 1px solid var(--border); border-radius: var(--radius-xs); }
</style>
