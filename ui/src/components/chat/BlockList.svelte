<script lang="ts">
  // renders a list of blocks. delegations nest, so this component and Delegation render each other
  import type { Block, Inspectable } from "../../lib/chat";
  import Markdown from "./Markdown.svelte";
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
  import AgentBlock from "./blocks/AgentBlock.svelte";
  import ScriptBlock from "./blocks/ScriptBlock.svelte";
  import AskForm from "./blocks/AskForm.svelte";
  import CheckpointChip from "./blocks/CheckpointChip.svelte";
  import CompactionNotice from "./blocks/CompactionNotice.svelte";
  import JobBlock from "./blocks/JobBlock.svelte";
  import MemoryChip from "./blocks/MemoryChip.svelte";
  import FileCard from "./blocks/FileCard.svelte";
  import SkillChip from "./blocks/SkillChip.svelte";
  import SnippetBlock from "./blocks/SnippetBlock.svelte";
  import TodoBlock from "./blocks/TodoBlock.svelte";
  import ToolCallRow from "./blocks/ToolCallRow.svelte";
  import Notice from "../kit/Notice.svelte";

  interface Props {
    blocks: Block[];
    oninspect: (item: Inspectable) => void;
    onpick: (id: string) => void;
    onmerge: () => void;
    onstop: () => void;
    // the free chat: answers to the agent's questions, restore of a checkpoint, killing a job, opening a file from a snippet
    onanswer?: (id: string, answers: Record<string, string>) => void;
    onskip?: (id: string) => void;
    onrestore?: (checkpoint: string) => void;
    onkill?: (job: string) => void;
    // the host shows failures itself; the promise only lets the card show a busy state
    onopenfile?: (path: string) => void | Promise<unknown>;
    onrevealfile?: (path: string) => Promise<unknown>;
    onmemory?: () => void;
  }

  let { blocks, oninspect, onpick, onmerge, onstop, onanswer, onskip, onrestore, onkill, onopenfile, onrevealfile, onmemory }: Props = $props();
</script>

{#each blocks as block (block.id)}
  <div class="block m-rise">
    {#if block.kind === "text"}
      <Markdown text={block.text} streaming={block.streaming} {onopenfile} />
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
    {:else if block.kind === "agent"}<AgentBlock data={block} {oninspect} {onpick} {onmerge} {onstop} />
    {:else if block.kind === "script"}<ScriptBlock data={block} {oninspect} {onpick} {onmerge} {onstop} />
    {:else if block.kind === "toolcall"}<ToolCallRow data={block} />
    {:else if block.kind === "snippet"}<SnippetBlock data={block.data} onopen={onopenfile} />
    {:else if block.kind === "file"}<FileCard data={block.data} onopen={async (p) => void (await onopenfile?.(p))} onreveal={onrevealfile} />
    {:else if block.kind === "todo"}<TodoBlock data={block} />
    {:else if block.kind === "ask"}<AskForm data={block} onsubmit={(a) => onanswer?.(block.id, a)} onskip={() => onskip?.(block.id)} />
    {:else if block.kind === "memory"}<MemoryChip data={block.data} onedit={onmemory} onremove={onmemory} />
    {:else if block.kind === "skill"}<SkillChip data={block} />
    {:else if block.kind === "checkpoint"}<CheckpointChip data={block} onrestore={onrestore} />
    {:else if block.kind === "compaction"}<CompactionNotice data={block} />
    {:else if block.kind === "job"}<JobBlock data={block} onkill={onkill} />
    {:else if block.kind === "notice"}<Notice tone={block.level === "error" ? "danger" : block.level}>{block.text}</Notice>
    {/if}
  </div>
{/each}

<style>
  .block { min-width: 0; }
</style>
