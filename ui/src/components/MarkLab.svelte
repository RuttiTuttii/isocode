<script lang="ts">
  // lab for the agent-mark animation sets: pick a whole set, or mix states from different sets, preview at real sizes
  import { preferences } from "../lib/theme.svelte";
  import { markSets, markStates, type MarkSetId, type MarkState } from "../lib/marks";
  import AgentMark from "./ui/AgentMark.svelte";
  import StatusPill from "./ui/StatusPill.svelte";

  const sizes = [18, 32, 56];
  let size = $state(32);
  let rowKey = $state<Record<string, number>>({});
  let allKey = $state(0);

  const story: MarkState[] = ["thinking", "waiting", "running", "reviewing", "merging", "done"];
  let playing = $state(false);
  let step = $state(0);
  let timer: ReturnType<typeof setInterval> | undefined;
  const storyState = $derived<MarkState>(playing ? (story[step] ?? "idle") : "idle");

  function replay(state: MarkState) {
    rowKey[state] = (rowKey[state] ?? 0) + 1;
  }

  function toggleStory() {
    if (playing) {
      playing = false;
      clearInterval(timer);
      return;
    }
    playing = true;
    step = 0;
    timer = setInterval(() => (step = (step + 1) % story.length), 2800);
  }

  $effect(() => () => clearInterval(timer));

  const mixed = $derived(Object.keys(preferences.markMix).length > 0);
  const setName = (id: MarkSetId) => markSets.find((s) => s.id === id)?.name ?? id;
</script>

<div class="lab">
  <h3 class="t-subhead">наборы анимаций</h3>
  <div class="sets">
    {#each markSets as item, i (item.id)}
      <button class="set m-rise m-press" class:on={!mixed && preferences.markBase === item.id} style="--i:{i}" onclick={() => preferences.setMarkBase(item.id)}>
        <span class="previews">
          {#each ["thinking", "running", "done"] as const as st (st)}
            <span class="pv"><AgentMark state={st} set={item.id} size={36} /></span>
          {/each}
        </span>
        <b>{item.name}</b>
        <span class="idea">{item.idea}</span>
        <small>{item.physics}</small>
        {#if item.note}<em>сдвиг стиля: {item.note}</em>{/if}
      </button>
    {/each}
  </div>

  <h3 class="t-subhead">
    микс по состояниям
    <span class="sizes" role="group" aria-label="размер">
      {#each sizes as s (s)}<button class="chip-btn m-press" class:on={size === s} onclick={() => (size = s)}>{s}px</button>{/each}
    </span>
    <button class="ghost m-press" onclick={() => (allKey += 1)}>проиграть всё заново</button>
    <button class="ghost m-press" onclick={() => preferences.resetMarks()}>сбросить</button>
  </h3>
  <p class="t-small">Нажмите на ячейку, чтобы взять это состояние из выбранного набора. Всё, что вы выберете, сразу применяется в чате и в статус-пилюле.</p>

  <div class="matrix-wrap">
    <div class="matrix" style="--cols:{markSets.length}">
      <div class="corner"></div>
      {#each markSets as item (item.id)}<div class="col-head t-label">{item.name}</div>{/each}
      {#each markStates as st (st.id)}
        <div class="row-head">
          <span>{st.label}</span>
          <button class="replay m-press" onclick={() => replay(st.id)} aria-label="повторить {st.label}" title="повторить">↻</button>
        </div>
        {#each markSets as item (item.id)}
          <button class="cell m-press" class:on={preferences.markFor(st.id) === item.id} onclick={() => preferences.setMarkFor(st.id, item.id)} aria-label="{st.label}: {item.name}" aria-pressed={preferences.markFor(st.id) === item.id}>
            {#key `${allKey}-${rowKey[st.id] ?? 0}`}
              <AgentMark state={st.id} set={item.id} {size} />
            {/key}
          </button>
        {/each}
      {/each}
    </div>
  </div>

  <h3 class="t-subhead">ваш микс в работе <button class="ghost m-press" onclick={toggleStory}>{playing ? "остановить" : "проиграть цепочку статусов"}</button></h3>
  <div class="story">
    <div class="stage">
      <AgentMark state={storyState} size={72} />
      <StatusPill state={storyState} />
    </div>
    <div class="chat-sample">
      <div class="avatar"><AgentMark state={storyState} size={30} /></div>
      <div class="bubble">
        {#if storyState === "idle"}Готов к задаче.
        {:else if storyState === "thinking"}Разбираю задачу и ищу нужные файлы.
        {:else if storyState === "waiting"}Нужно ваше решение, чтобы продолжить.
        {:else if storyState === "running"}Запускаю тесты в песочнице.
        {:else if storyState === "reviewing"}Ревьюер проверяет изменения.
        {:else if storyState === "merging"}Сливаю ветку в main.
        {:else if storyState === "done"}Готово, ветка слита.
        {:else if storyState === "reading"}Читаю код.
        {:else}Что-то пошло не так.{/if}
      </div>
    </div>
    <div class="tiny"><AgentMark state={storyState} size={18} /><span class="t-small">так выглядит в 18px</span></div>
  </div>

  <p class="t-small current">
    сейчас:
    {#each markStates as st, i (st.id)}{i ? " · " : " "}{st.label} — {setName(preferences.markFor(st.id))}{/each}
  </p>
</div>

<style>
  .lab { display: flex; flex-direction: column; gap: var(--space-3); }
  h3 { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-3); margin: var(--space-6) 0 var(--space-1); }
  .sets { display: grid; grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); gap: var(--space-3); }
  .set { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; padding: var(--space-4); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); text-align: left; cursor: pointer; box-shadow: var(--shadow-1); transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-out), transform var(--dur-fast) var(--ease-out); }
  .set:hover { transform: translateY(-2px); box-shadow: var(--shadow-2); }
  .set.on { border-color: var(--accent-strong); box-shadow: var(--shadow-2), 0 0 0 1px var(--accent-strong); }
  .previews { display: flex; gap: var(--space-2); margin-bottom: var(--space-2); }
  .pv { display: grid; place-items: center; width: 52px; height: 52px; background: var(--surface-sunken); border-radius: var(--radius-md); }
  .set b { font-size: var(--fs-md); }
  .idea { font-size: var(--fs-sm); }
  .set small { color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .set em { color: var(--accent-text); font-size: var(--fs-2xs); font-style: normal; }

  .sizes { display: inline-flex; gap: 4px; margin-left: auto; }
  .chip-btn, .ghost { padding: 2px var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .chip-btn.on { background: var(--text); color: var(--text-inverse); border-color: var(--text); }
  .ghost:hover, .chip-btn:hover:not(.on) { border-color: var(--accent-strong); color: var(--text); }

  .matrix-wrap { overflow-x: auto; padding-bottom: var(--space-2); }
  .matrix { display: grid; grid-template-columns: 110px repeat(var(--cols), minmax(76px, 1fr)); gap: 6px; min-width: 640px; }
  .col-head { align-self: end; text-align: center; padding-bottom: 4px; }
  .row-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-2); font-size: var(--fs-sm); color: var(--text-muted); padding-right: var(--space-2); }
  .replay { width: 24px; height: 24px; border: 0; border-radius: 50%; background: none; color: var(--text-faint); cursor: pointer; font-size: var(--fs-md); }
  .replay:hover { background: var(--surface-sunken); color: var(--text); }
  .cell { display: grid; place-items: center; min-height: 72px; padding: var(--space-2); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  .cell:hover { border-color: var(--accent-strong); }
  .cell.on { border-color: var(--accent-strong); background: var(--accent-soft); box-shadow: 0 0 0 1px var(--accent-strong); }

  .story { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: var(--space-6); padding: var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-1); }
  .stage { display: flex; flex-direction: column; align-items: center; gap: var(--space-3); min-width: 120px; }
  .chat-sample { display: flex; align-items: flex-start; gap: var(--space-3); }
  .bubble { padding: var(--space-3) var(--space-4); background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-lg) var(--radius-lg) var(--radius-lg) var(--radius-xs); font-size: var(--fs-sm); }
  .tiny { display: flex; flex-direction: column; align-items: center; gap: var(--space-2); }
  .current { margin: 0; }

  @media (max-width: 720px) { .story { grid-template-columns: 1fr; justify-items: start; } .sizes { margin-left: 0; } }
</style>
