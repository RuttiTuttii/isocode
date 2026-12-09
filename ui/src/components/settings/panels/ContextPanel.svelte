<script lang="ts">
  // settings > Контекст: window size with presets, automatic compaction, the summary model, saving chats.
  // every change reports the whole next value through onchange
  import type { ContextSettings } from "../../../lib/uiTypes";
  import Field from "../../kit/Field.svelte";
  import Segmented from "../../kit/Segmented.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtInt } from "../../kit/format";
  import Card from "./Card.svelte";
  import Row from "./Row.svelte";
  import Section from "./Section.svelte";

  interface Props {
    value: ContextSettings;
    models: string[];
    onchange: (next: ContextSettings) => void;
  }
  let { value, models, onchange }: Props = $props();

  const PRESETS = [
    { value: "8000", label: "8 тыс." },
    { value: "32000", label: "32 тыс." },
    { value: "128000", label: "128 тыс." },
    { value: "200000", label: "200 тыс." },
    { value: "1000000", label: "1 млн" },
    { value: "0", label: "Не знаю" }
  ];

  // the typed number lives here until Enter or blur, so half typed values never reach the core
  let draft = $state("");
  let bad = $state<string | null>(null);
  $effect(() => {
    draft = value.window ? String(value.window) : "";
  });

  function commit() {
    const n = draft.trim() === "" ? 0 : Number(draft.replace(/\s/g, ""));
    if (!Number.isInteger(n) || n < 0 || n > 10_000_000) {
      bad = "Целое число токенов, от 0 до 10 млн";
      return;
    }
    bad = null;
    if (n !== value.window) onchange({ ...value, window: n });
  }

  // same rule as the window: the typed number reaches the core only after Enter or blur
  let agentsDraft = $state("");
  let agentsBad = $state<string | null>(null);
  $effect(() => {
    agentsDraft = String(value.maxAgents);
  });

  function commitAgents() {
    const n = Number(agentsDraft.trim());
    if (!Number.isInteger(n) || n < 1 || n > 16) {
      agentsBad = "Целое число от 1 до 16";
      return;
    }
    agentsBad = null;
    if (n !== value.maxAgents) onchange({ ...value, maxAgents: n });
  }

  const set = (patch: Partial<ContextSettings>) => onchange({ ...value, ...patch });
  const preset = $derived(PRESETS.find((p) => Number(p.value) === value.window)?.value);
  const options = $derived([
    { value: "", label: "Как в чате" },
    ...models.map((m) => ({ value: m, label: m })),
    // a saved model the provider no longer lists stays visible
    ...(value.compactModel && !models.includes(value.compactModel) ? [{ value: value.compactModel, label: `${value.compactModel} (нет в списке)` }] : [])
  ]);
</script>

<Section title="Контекст" subtitle="Сколько помещается в запрос и что делать, когда место кончается">
  <Card flush>
    <Row title="Окно контекста" hint="0 значит неизвестно, считаем 128 тыс." id="ctx-window">
      <div class="win">
        <div class="x-num">
          <Field
            id="ctx-window"
            mono
            placeholder="0"
            bind:value={draft}
            error={bad}
            onkeydown={(e) => e.key === "Enter" && commit()}
            onblur={commit}
          />
          <span class="unit">токенов</span>
        </div>
        <Segmented
          label="Готовые размеры окна"
          size="sm"
          value={preset}
          options={PRESETS}
          onchange={(v) => { set({ window: Number(v) }); return false; }}
        />
      </div>
      {#if value.window > 0}<p class="x-now">Сейчас: {fmtInt(value.window)} токенов</p>{/if}
    </Row>
    <Row title="Автоматическое сжатие" hint="Перед запросом, когда оценка доходит до окна минус резерв">
      <Toggle label="Автоматическое сжатие" checked={value.autoCompact} onchange={(v) => set({ autoCompact: v })} />
    </Row>
    <Row title="Агенты одновременно" hint="Сколько субагентов из одного ответа работают параллельно, остальные ждут в очереди" id="ctx-agents">
      <div class="x-num">
        <Field
          id="ctx-agents"
          mono
          placeholder="3"
          bind:value={agentsDraft}
          error={agentsBad}
          onkeydown={(e) => e.key === "Enter" && commitAgents()}
          onblur={commitAgents}
        />
        <span class="unit">от 1 до 16</span>
      </div>
    </Row>
    <Row title="Код-режим" hint="Модель пишет короткий Python-скрипт, который вызывает инструменты как функции, вместо одного вызова за ход. Скрипт идёт в песочнице чата" id="ctx-code">
      <Toggle label="Код-режим" checked={value.codeMode} onchange={(v) => set({ codeMode: v })} />
    </Row>
    <Row title="Модель для резюме" hint="Кто пишет краткое резюме старых сообщений" id="ctx-model">
      <div class="sel">
        <Field id="ctx-model" kind="select" mono={value.compactModel !== ""} value={value.compactModel} {options} onchange={(v) => set({ compactModel: v })} />
      </div>
    </Row>
    <Row title="Сохранять чаты" hint="Нужны для поиска по прошлым чатам. Хранятся только на этом компьютере.">
      <Toggle label="Сохранять чаты" checked={value.saveChats} onchange={(v) => set({ saveChats: v })} />
    </Row>
  </Card>
</Section>

<style>
  .win { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); width: 100%; }
  .x-num { display: flex; align-items: flex-start; gap: var(--space-2); max-width: 260px; }
  .x-num :global(.field) { flex: 1; }
  .unit { line-height: 34px; color: var(--text-muted); font-size: var(--fs-xs); }
  .x-now { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .sel { width: min(100%, 360px); }
</style>
