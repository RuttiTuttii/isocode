<script lang="ts">
  // compact status: living mark plus a label that cross-fades when the state changes
  import AgentMark, { type MarkState } from "./AgentMark.svelte";

  interface Props {
    state: MarkState;
    detail?: string;
  }

  let { state, detail = "" }: Props = $props();

  const labels: Record<MarkState, string> = {
    idle: "готов",
    thinking: "думает",
    reading: "читает код",
    running: "выполняет",
    reviewing: "рецензия",
    calling: "вызывает инструмент",
    merging: "слияние",
    waiting: "ждёт вас",
    done: "готово",
    error: "ошибка",
  };
</script>

<span class="pill tone-{state}">
  <AgentMark {state} size={18} />
  {#key state}<span class="label m-rise">{labels[state]}</span>{/key}
  {#if detail}<small>{detail}</small>{/if}
</span>

<style>
  .pill { display: inline-flex; align-items: center; gap: var(--space-2); padding: 3px var(--space-3) 3px var(--space-2); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-pill); font-size: var(--fs-xs); font-weight: 500; color: var(--text); box-shadow: var(--shadow-1); }
  .label { display: inline-block; }
  small { color: var(--text-muted); font-weight: 400; }
  .tone-done { border-color: color-mix(in srgb, var(--success) 40%, var(--border)); }
  .tone-error { border-color: color-mix(in srgb, var(--danger) 45%, var(--border)); }
  .tone-waiting { border-color: color-mix(in srgb, var(--warning) 45%, var(--border)); }
</style>
