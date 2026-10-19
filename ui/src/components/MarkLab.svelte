<script lang="ts">
  // lab for the agent mark and the live counters: every status, the way statuses hand over to each other, odometer, context ring
  import { markStates, type MarkState } from "../lib/marks";
  import AgentMark from "./ui/AgentMark.svelte";
  import MarkTile from "./ui/MarkTile.svelte";
  import StatusPill from "./ui/StatusPill.svelte";
  import Odometer from "./ui/Odometer.svelte";
  import ContextRing from "./ui/ContextRing.svelte";

  const sizes = [18, 32, 56];
  let size = $state(32);
  let rowKey = $state<Record<string, number>>({});
  let allKey = $state(0);

  const story: MarkState[] = ["thinking", "reading", "running", "waiting", "reviewing", "merging", "done"];
  const caption: Record<MarkState, string> = {
    idle: "Готов к задаче.",
    thinking: "Разбираю задачу и ищу нужные файлы.",
    reading: "Читаю код в ветке.",
    running: "Запускаю тесты в песочнице.",
    reviewing: "Ревьюер проверяет изменения.",
    merging: "Сливаю ветку в main.",
    waiting: "Нужно ваше решение, чтобы продолжить.",
    done: "Готово, ветка слита.",
    error: "Что-то пошло не так.",
  };
  let playing = $state(false);
  let step = $state(0);
  let timer: ReturnType<typeof setInterval> | undefined;
  const storyState = $derived<MarkState>(playing ? (story[step] ?? "idle") : "idle");

  let tokens = $state(48_210);
  let used = $state(61_000);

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
    timer = setInterval(() => (step = (step + 1) % story.length), 3000);
  }

  $effect(() => () => clearInterval(timer));
</script>

<div class="lab">
  <h3 class="t-subhead">
    слэш по статусам
    <span class="sizes" role="group" aria-label="размер">
      {#each sizes as s (s)}<button class="chip-btn m-press" class:on={size === s} onclick={() => (size = s)}>{s}px</button>{/each}
    </span>
    <button class="ghost m-press" onclick={() => (allKey += 1)}>проиграть всё заново</button>
  </h3>
  <p class="t-small">Все глифы вписаны в один «ink box» ~20px, поэтому ни один статус не выглядит крупнее другого. В рамке слэш держит силуэт.</p>
  <div class="grid">
    {#each markStates as st, i (st.id)}
      <div class="cell m-rise" style="--i:{i}">
        <div class="stage">
          {#key `${allKey}-${rowKey[st.id] ?? 0}`}<MarkTile state={st.id} size={Math.max(size + 24, 52)} />{/key}
        </div>
        <div class="legend"><b>{st.label}</b><button class="replay m-press" onclick={() => replay(st.id)} aria-label="повторить {st.label}" title="повторить">↻</button></div>
        <span class="t-small">{st.note}</span>
      </div>
    {/each}
  </div>

  <h3 class="t-subhead">переходы между статусами <button class="ghost m-press" onclick={toggleStory}>{playing ? "остановить" : "проиграть цепочку"}</button></h3>
  <p class="t-small">Старый глиф поворачивается и сжимается, новый въезжает с обратной стороны. Статус держится не меньше 0,9 с, даже если реальный шаг был мгновенным.</p>
  <div class="story">
    <MarkTile state={storyState} size={72} />
    <div class="copy">
      <StatusPill state={storyState} />
      {#key storyState}<p class="m-rise">{caption[storyState]}</p>{/key}
    </div>
    <div class="tiny"><AgentMark state={storyState} size={18} /><span class="t-small">18px</span></div>
  </div>

  <h3 class="t-subhead">счётчик токенов</h3>
  <p class="t-small">Каждая цифра — колесо, как в аналоговом спидометре: младшие разряды приземляются первыми, при переносе 9 → 0 колесо продолжает вращаться в ту же сторону.</p>
  <div class="metrics">
    <div class="meter">
      <span class="t-label">токены</span>
      <span class="big"><Odometer value={tokens} label="токенов" /></span>
      <div class="btns">
        <button class="ghost m-press" onclick={() => (tokens += 7)}>+7</button>
        <button class="ghost m-press" onclick={() => (tokens += 480)}>+480</button>
        <button class="ghost m-press" onclick={() => (tokens += 12_340)}>+12 340</button>
        <button class="ghost m-press" onclick={() => (tokens = Math.max(0, tokens - 3_000))}>−3 000</button>
      </div>
    </div>
    <div class="meter">
      <span class="t-label">контекст</span>
      <span class="big"><ContextRing {used} size={200_000} /></span>
      <div class="btns">
        <button class="ghost m-press" onclick={() => (used = Math.min(200_000, used + 30_000))}>+30K</button>
        <button class="ghost m-press" onclick={() => (used = 61_000)}>сброс</button>
      </div>
    </div>
  </div>
</div>

<style>
  .lab { display: flex; flex-direction: column; gap: var(--space-3); }
  h3 { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-3); margin: var(--space-6) 0 var(--space-1); }
  p { margin: 0; }
  .sizes { display: inline-flex; gap: 4px; margin-left: auto; }
  .chip-btn, .ghost { padding: 2px var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); font-size: var(--fs-xs); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard), border-color var(--dur-fast) var(--ease-standard); }
  .chip-btn.on { background: var(--text); color: var(--text-inverse); border-color: var(--text); }
  .ghost:hover, .chip-btn:hover:not(.on) { border-color: var(--accent-strong); color: var(--text); }

  .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: var(--space-3); }
  .cell { display: flex; flex-direction: column; align-items: center; gap: var(--space-2); padding: var(--space-4) var(--space-3); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); text-align: center; }
  .stage { display: grid; place-items: center; width: 100%; min-height: 96px; background: var(--surface-sunken); border-radius: var(--radius-md); }
  .legend { display: flex; align-items: center; gap: var(--space-2); }
  .legend b { font-size: var(--fs-sm); }
  .replay { width: 22px; height: 22px; border: 0; border-radius: 50%; background: none; color: var(--text-faint); cursor: pointer; }
  .replay:hover { background: var(--surface-sunken); color: var(--text); }

  .story { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: var(--space-5); padding: var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-1); }
  .copy { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); min-height: 62px; }
  .copy p { font-size: var(--fs-md); }
  .tiny { display: flex; flex-direction: column; align-items: center; gap: var(--space-2); }

  .metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: var(--space-3); }
  .meter { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); padding: var(--space-5); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-1); }
  .big { font-size: var(--fs-3xl); line-height: 1; letter-spacing: -0.02em; min-height: 1.3em; display: flex; align-items: center; }
  .btns { display: flex; flex-wrap: wrap; gap: var(--space-2); }

  @media (max-width: 720px) { .story { grid-template-columns: 1fr; justify-items: start; } .sizes { margin-left: 0; } }
</style>
