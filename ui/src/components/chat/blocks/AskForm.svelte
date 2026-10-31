<script lang="ts">
  // the agent's questions as a card, styled like "уточнение": caps label, serif question, radio cards with a line of
  // description, "Свой вариант" with a field. several questions go in steps (dashes top right) that slide sideways.
  // once answered or skipped the card folds into a one line summary
  import type { AskData } from "../../../lib/uiTypes";
  import Button from "../../kit/Button.svelte";
  import Icon from "../../kit/Icon.svelte";
  import { enter, fold, leave } from "../../kit/motion";

  interface Props {
    data: AskData;
    onsubmit?: (answers: Record<string, string>) => void;
    onskip?: () => void;
  }
  let { data, onsubmit, onskip }: Props = $props();

  const OTHER = "\u0000other";
  let step = $state(0);
  let dir = $state(1);
  let picks = $state<Record<string, string>>({});
  let others = $state<Record<string, string>>({});

  const q = $derived(data.questions[step]);
  const last = $derived(step >= data.questions.length - 1);
  const uid = $derived(`ask-${data.id}`);

  // the answer of one question: a picked option value, the typed "other" text, or free text
  function answerOf(id: string): string {
    const p = picks[id] ?? "";
    return p === OTHER ? (others[id] ?? "").trim() : p.trim();
  }
  const ready = $derived(q ? answerOf(q.id) !== "" : false);

  function next() {
    if (!ready) return;
    if (!last) {
      dir = 1;
      step += 1;
      return;
    }
    const out: Record<string, string> = {};
    for (const x of data.questions) out[x.id] = answerOf(x.id);
    onsubmit?.(out);
  }
  function back() {
    dir = -1;
    step = Math.max(0, step - 1);
  }

  // summary line: labels instead of raw values where an option matches
  const summary = $derived.by(() => {
    const a = data.answered;
    if (!a) return "";
    if ("skipped" in a) return "";
    return data.questions
      .map((x) => {
        const v = a.answers[x.id] ?? "";
        return x.options.find((o) => o.value === v)?.label ?? v;
      })
      .filter(Boolean)
      .join("; ");
  });

  function keys(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      next();
    }
  }
</script>

{#if data.answered}
  <div class="k-fold" in:fold>
    <div>
    <div class="done-in">
      <span class="ic"><Icon name="check" size={14} ink /></span>
      {#if "skipped" in data.answered}
        <span class="sum"><b>Решение за агентом.</b> Вопросы пропущены</span>
      {:else}
        <span class="sum" title={summary}><b>Ответы приняты:</b> {summary}</span>
      {/if}
    </div>
  </div>
  </div>
{:else if q}
  <div class="k-fold" out:fold>
  <section class="ask" aria-labelledby="{uid}-q">
    <header class="top">
      <span class="label">Вопрос{data.questions.length > 1 ? ` ${step + 1} из ${data.questions.length}` : ""}</span>
      {#if data.questions.length > 1}
        <span class="dashes" aria-hidden="true">
          {#each data.questions as _, i (i)}<span class="dash" class:x-on={i === step} class:past={i < step}></span>{/each}
        </span>
      {/if}
    </header>
    <div class="stage">
      {#key step}
        <div class="pane" in:enter={{ x: 24 * dir, dur: "--dur-slow" }} out:leave={{ x: -24 * dir }}>
          <h3 class="q" id="{uid}-q">{q.prompt}</h3>
          {#if q.options.length === 0}
            <textarea
              class="free"
              rows="3"
              placeholder="Твой ответ"
              aria-labelledby="{uid}-q"
              data-autofocus
              onkeydown={keys}
              value={picks[q.id] ?? ""}
              oninput={(e) => (picks[q.id] = e.currentTarget.value)}
            ></textarea>
          {:else}
            <div class="opts" role="radiogroup" aria-labelledby="{uid}-q">
              {#each q.options as o, i (o.value)}
                <label class="opt" class:sel={picks[q.id] === o.value} style:--i={Math.min(i, 7)}>
                  <input type="radio" name="{uid}-{q.id}" value={o.value} bind:group={picks[q.id]} />
                  <span class="radio" aria-hidden="true"></span>
                  <span class="txt">
                    <span class="ol">{o.label}</span>
                    {#if o.description}<span class="od">{o.description}</span>{/if}
                  </span>
                </label>
              {/each}
              {#if q.allow_other}
                <label class="opt other" class:sel={picks[q.id] === OTHER} style:--i={Math.min(q.options.length, 7)}>
                  <input type="radio" name="{uid}-{q.id}" value={OTHER} bind:group={picks[q.id]} />
                  <span class="radio" aria-hidden="true"></span>
                  <span class="txt">
                    <span class="ol">Свой вариант</span>
                    <input
                      class="otherin"
                      type="text"
                      placeholder="Опиши, как поступить"
                      aria-label="Свой вариант"
                      value={others[q.id] ?? ""}
                      onfocus={() => (picks[q.id] = OTHER)}
                      onkeydown={keys}
                      oninput={(e) => (others[q.id] = e.currentTarget.value)}
                    />
                  </span>
                </label>
              {/if}
            </div>
          {/if}
        </div>
      {/key}
    </div>
    <footer class="foot">
      {#if step > 0}<Button variant="ghost" icon="arrow-left" onclick={back}>Назад</Button>{/if}
      <span class="sp"></span>
      <Button variant="ghost" onclick={() => onskip?.()}>Решай сам</Button>
      <Button variant="primary" disabled={!ready} onclick={next}>{last ? "Ответить" : "Дальше"}</Button>
    </footer>
  </section>
  </div>
{/if}

<style>
  .ask {
    border: 1px solid var(--border);
    border-radius: var(--radius-lg);
    background: var(--surface-raised);
    box-shadow: var(--shadow-1);
    padding: var(--space-4) var(--space-5) var(--space-4);
    overflow: hidden;
  }
  .top { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .label { font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .dashes { display: inline-flex; gap: 4px; }
  .dash { width: 18px; height: 3px; border-radius: 2px; background: var(--border-strong); transform-origin: left; transition: background-color var(--dur-base) var(--ease-standard), transform var(--dur-slow) var(--ease-spring); }
  .dash.past { background: color-mix(in oklab, var(--mark-accent) 55%, var(--border-strong)); }
  .dash.x-on { background: var(--mark-accent); transform: scaleX(1.15); }
  .stage { display: grid; }
  .pane { grid-area: 1 / 1; min-width: 0; }
  .q {
    margin: var(--space-3) 0 var(--space-4);
    font: 400 var(--fs-lg) / var(--lh-snug) var(--font-display);
    letter-spacing: var(--tracking-tight);
    text-wrap: pretty;
  }
  .opts { display: flex; flex-direction: column; gap: var(--space-2); }
  .opt {
    position: relative;
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
    cursor: pointer;
    transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-base) var(--ease-standard), transform var(--dur-instant) var(--ease-standard);
  }
  .opt:hover { border-color: var(--border-strong); }
  .opt:active { transform: scale(0.995); }
  .opt.sel { border-color: var(--mark-accent); background: var(--accent-soft); }
  .opt:has(input[type="radio"]:focus-visible) { box-shadow: var(--ring); }
  .opt input[type="radio"] { position: absolute; opacity: 0; pointer-events: none; }
  .radio {
    flex: none;
    position: relative;
    width: 18px;
    height: 18px;
    margin-top: 1px;
    border: 1.5px solid var(--border-strong);
    border-radius: 50%;
    background: var(--surface-raised);
    transition: border-color var(--dur-fast) var(--ease-standard);
  }
  .radio::after {
    content: "";
    position: absolute;
    inset: 3px;
    border-radius: 50%;
    background: var(--accent-strong);
    transform: scale(0);
    transition: transform var(--dur-slow) var(--ease-spring);
  }
  .sel .radio { border-color: var(--accent-strong); }
  .sel .radio::after { transform: scale(1); }
  .txt { display: flex; flex-direction: column; gap: 3px; min-width: 0; flex: 1; }
  .ol { font: 600 var(--fs-sm) / 1.35 var(--font-sans); }
  .od { color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .otherin, .free {
    width: 100%;
    margin-top: 4px;
    padding: 6px var(--space-2);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    color: var(--text);
    font: 400 var(--fs-sm) / var(--lh-body) var(--font-sans);
    outline: none;
  }
  .free { resize: vertical; padding: var(--space-2) var(--space-3); }
  .otherin:focus, .free:focus { border-color: var(--focus); box-shadow: var(--ring); }
  .foot { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-4); }
  .sp { flex: 1; }
  .done-in {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 36px;
    min-width: 0;
    padding: 0 var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface);
    color: var(--text-muted);
    font-size: var(--fs-sm);
    overflow: hidden;
  }
  .ic { display: inline-flex; color: var(--success); }
  .sum { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sum b { color: var(--text); font-weight: 600; }
</style>
