<script lang="ts">
  // chat blocks in a 760px column next to the agent tile, the way they sit in a turn
  import type { AskData, CheckpointChipData, JobData, TodoData } from "../../../lib/uiTypes";
  import AskForm from "../../chat/blocks/AskForm.svelte";
  import CheckpointChip from "../../chat/blocks/CheckpointChip.svelte";
  import CompactionNotice from "../../chat/blocks/CompactionNotice.svelte";
  import JobBlock from "../../chat/blocks/JobBlock.svelte";
  import MemoryChip from "../../chat/blocks/MemoryChip.svelte";
  import SkillChip from "../../chat/blocks/SkillChip.svelte";
  import SnippetBlock from "../../chat/blocks/SnippetBlock.svelte";
  import TodoBlock from "../../chat/blocks/TodoBlock.svelte";
  import ToolCallRow from "../../chat/blocks/ToolCallRow.svelte";
  import Button from "../../kit/Button.svelte";
  import Notice from "../../kit/Notice.svelte";
  import Frame from "../Frame.svelte";
  import * as F from "../fixtures";

  import { untrack } from "svelte";

  let { st }: { st: F.DemoState } = $props();
  // the lab remounts the demo on every state change, the first value is all it needs
  const s0 = untrack(() => st);

  // the ask form answers itself in the lab so the fold into the summary can be seen
  let ask = $state<AskData>(s0 === "other" ? F.ASK_ANSWERED : F.ASK_STEPS);
  let ask1 = $state<AskData>(s0 === "other" ? F.ASK_SKIPPED : F.ASK_ONE);
  let cp = $state<CheckpointChipData>(s0 === "other" ? F.CP_RESTORED : F.CP_SAVED);
  let todo = $state<TodoData>(s0 === "other" ? F.TODO_DONE : s0 === "long" ? F.TODO_LONG : F.TODO);

  // the running job prints a line every beat while the lab is open
  let job = $state<JobData>(s0 === "error" ? F.JOB_FAIL : s0 === "other" ? F.JOB_KILLED : s0 === "empty" ? { ...F.JOB_RUN, lines: [] } : F.JOB_RUN);
  $effect(() => {
    if (job.state !== "running") return;
    let n = job.lines.length;
    const t = setInterval(() => {
      n = (n + 1) % F.JOB_LINES.length;
      job = { ...job, seconds: job.seconds + 1, lines: [...job.lines, F.JOB_LINES[n] ?? ""].slice(-200) };
    }, 900);
    return () => clearInterval(t);
  });

  function advanceTodo() {
    const items = todo.items.map((t) => ({ ...t }));
    const i = items.findIndex((t) => t.status === "in_progress");
    if (i >= 0) items[i]!.status = "completed";
    const nx = items.find((t) => t.status === "pending");
    if (nx) nx.status = "in_progress";
    todo = { ...todo, items };
  }

  const tools = $derived(
    st === "loading" ? F.TOOLS.map((t) => ({ ...t, status: "running" as const, result: [] }))
    : st === "error" ? [...F.TOOLS.slice(0, 2), F.TOOL_ERROR]
    : st === "long" ? [F.TOOL_LONG, ...F.TOOLS]
    : F.TOOLS
  );
  const snippets = $derived(
    st === "long" ? [F.SNIP_HUGE, F.SNIP_LONG_PATH]
    : st === "empty" ? [F.SNIP_EMPTY]
    : st === "error" ? [F.SNIP_DIFF]
    : [F.SNIP_TERMINAL, F.SNIP_EXCERPT, F.SNIP_GREP, F.SNIP_NEW, F.SNIP_DIFF]
  );
</script>

<div class="list">
  <Frame title="Вызовы тулов" note="подряд идущие строки складываются в один список; клик раскрывает результат" kind="chat">
    {#snippet children()}
      {#each tools as t (t.id)}<ToolCallRow data={t} />{/each}
    {/snippet}
  </Frame>

  <Frame title="Сниппеты" note="12 строк и маска, «ещё N строк» раскрывает остальное" kind="chat">
    {#snippet children(log)}
      {#each snippets as s (s.id)}
        <SnippetBlock data={s} onopen={(p) => log("onopen", p)} onrefresh={(id) => log("onrefresh", id)} />
      {/each}
    {/snippet}
  </Frame>

  <Frame title="Задачи агента" kind="chat">
    {#snippet children()}
      <TodoBlock data={todo} />
      <div><Button size="sm" onclick={advanceTodo}>Следующий шаг</Button></div>
    {/snippet}
  </Frame>

  <Frame title="Вопросы" note="шаги слайдом; после ответа форма сворачивается в строку" kind="chat">
    {#snippet children(log)}
      <AskForm
        data={ask}
        onsubmit={(a) => { log("onsubmit", a); ask = { ...ask, answered: { answers: a } }; }}
        onskip={() => { log("onskip"); ask = { ...ask, answered: { skipped: true } }; }}
      />
      <AskForm
        data={ask1}
        onsubmit={(a) => { log("onsubmit", a); ask1 = { ...ask1, answered: { answers: a } }; }}
        onskip={() => { log("onskip"); ask1 = { ...ask1, answered: { skipped: true } }; }}
      />
    {/snippet}
  </Frame>

  <Frame title="Память, скилл, точка отката" kind="chat">
    {#snippet children(log)}
      <div class="chips">
        <MemoryChip data={F.MEM_USED} />
        <MemoryChip data={F.MEM_SAVED} onedit={(id) => log("onedit", id)} onremove={(id) => log("onremove", id)} />
        <SkillChip data={st === "long" ? { id: "sk2", name: "very-long-skill-name-for-the-legacy-streaming-normalizer" } : F.SKILL} />
      </div>
      <CheckpointChip data={cp} onrestore={(c) => { log("onrestore", c); cp = { ...cp, state: "restored" }; }} />
    {/snippet}
  </Frame>

  <Frame title="Сжатие контекста" kind="chat">
    {#snippet children()}
      <CompactionNotice data={st === "error" ? F.COMPACT_FAIL : F.COMPACT_DONE} />
      {#if st !== "error"}<CompactionNotice data={{ ...F.COMPACT_DONE, id: "n3", auto: false, before: 128_400, after: 21_800 }} />{/if}
    {/snippet}
  </Frame>

  <Frame title="Фоновая задача" note="вывод идёт сам; прокрути вверх, появится «К концу»" kind="chat">
    {#snippet children(log)}
      <JobBlock data={job} onkill={(j) => { log("onkill", j); job = { ...job, state: "killed" }; }} />
      {#if st === "normal"}<JobBlock data={F.JOB_EXIT} />{/if}
    {/snippet}
  </Frame>

  {#if st === "error"}
    <Frame title="Ошибка истории" note="kit/Notice, отдельного блока нет" kind="chat">
      {#snippet children(log)}
        <Notice tone="danger" onclose={() => log("onclose")}>История чата не сохраняется: база недоступна. Проверь место на диске</Notice>
      {/snippet}
    </Frame>
  {/if}
</div>

<style>
  .list { display: flex; flex-direction: column; gap: var(--space-6); max-width: 980px; }
  .chips { display: flex; gap: var(--space-2); flex-wrap: wrap; }
</style>
