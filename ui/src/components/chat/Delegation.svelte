<script lang="ts">
  // the orchestrator hands work to a subagent. everything the subagent does nests inside, with its own status tile,
  // and the orchestrator keeps control: add an instruction, or stop the agent
  import type { Block, DelegationBlock, Inspectable } from "../../lib/chat";
  import MarkTile from "../ui/MarkTile.svelte";
  import Collapse from "../ui/Collapse.svelte";
  import BlockList from "./BlockList.svelte";

  interface Props {
    block: DelegationBlock;
    oninspect: (item: Inspectable) => void;
    onpick: (id: string) => void;
    onmerge: () => void;
    onstop: () => void;
  }

  let { block, oninspect, onpick, onmerge, onstop }: Props = $props();

  const names = { worker: "Исполнитель", reviewer: "Ревьюер", clarifier: "Уточнитель" } as const;

  let now = $state(performance.now());
  $effect(() => {
    if (block.status !== "running") return;
    const timer = setInterval(() => (now = performance.now()), 500);
    return () => clearInterval(timer);
  });
  const elapsed = $derived(block.status === "running" ? Math.round((now - block.startedAt) / 1000) : block.seconds);

  let userOpen = $state<boolean | null>(null);
  const open = $derived(userOpen ?? block.status === "running");
  let composing = $state(false);
  let draft = $state("");

  function addNote() {
    const text = draft.trim();
    if (text) block.notes.push(text);
    draft = "";
    composing = false;
  }
</script>

<section class="deleg {block.status}">
  <header>
    <button class="head m-press" onclick={() => (userOpen = !open)} aria-expanded={open}>
      <MarkTile state={block.state} size={30} />
      <span class="titles">
        <span class="role"><b>{names[block.agent]}</b><em>субагент</em></span>
        <small>{block.brief}</small>
      </span>
    </button>
    <div class="tools">
      <span class="time t-num">{elapsed}с</span>
      {#if block.status === "running"}
        <button class="act m-press" onclick={() => (composing = !composing)}>Указание</button>
        <button class="act danger m-press" onclick={onstop}>Стоп</button>
      {:else}
        <span class="end">{block.status === "done" ? "завершён" : "остановлен"}</span>
      {/if}
    </div>
  </header>
  <Collapse open={composing}>
    <form class="compose" onsubmit={(e) => { e.preventDefault(); addNote(); }}>
      <input bind:value={draft} placeholder="Дополнительное указание субагенту" />
      <button class="act m-press" type="submit">Отправить</button>
    </form>
  </Collapse>
  {#each block.notes as note, i (i)}<p class="note m-rise">↳ указание оркестратора: {note}</p>{/each}
  <Collapse {open}>
    <div class="inside"><BlockList blocks={block.blocks} {oninspect} {onpick} {onmerge} {onstop} /></div>
  </Collapse>
</section>

<style>
  .deleg { background: color-mix(in srgb, var(--surface-sunken) 55%, transparent); border: 1px solid var(--border); border-radius: var(--radius-lg); overflow: hidden; }
  header { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-2) var(--space-3); }
  .head { flex: 1; min-width: 0; display: flex; align-items: center; gap: var(--space-3); background: none; border: 0; text-align: left; cursor: pointer; }
  .titles { display: flex; flex-direction: column; min-width: 0; }
  .role { display: flex; align-items: baseline; gap: var(--space-2); }
  .role b { font-size: var(--fs-sm); }
  .role em { font-style: normal; color: var(--text-faint); font-size: var(--fs-2xs); text-transform: uppercase; letter-spacing: var(--tracking-label); }
  small { color: var(--text-muted); font-size: var(--fs-xs); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .tools { display: flex; align-items: center; gap: var(--space-2); flex: none; }
  .time { color: var(--text-faint); font-size: var(--fs-xs); }
  .end { color: var(--text-muted); font-size: var(--fs-xs); }
  .act { padding: 3px var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .act:hover { border-color: var(--accent-strong); color: var(--text); }
  .act.danger:hover { border-color: var(--mark-err); color: var(--danger); }
  .compose { display: flex; gap: var(--space-2); padding: 0 var(--space-3) var(--space-3); }
  .compose input { flex: 1; height: 30px; padding: 0 var(--space-3); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); font-size: var(--fs-sm); outline: none; }
  .compose input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); }
  .note { margin: 0 var(--space-4) var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  .inside { padding: var(--space-2) var(--space-4) var(--space-4) var(--space-5); margin-left: 15px; border-left: 2px solid var(--border); display: flex; flex-direction: column; gap: var(--space-3); }
</style>
