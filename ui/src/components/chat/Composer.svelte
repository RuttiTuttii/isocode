<script lang="ts">
  // message box with the working controls of a desktop agent: model, reasoning level, context fill, send/stop.
  // the model is the store's choice (lib/models.svelte.ts); with no model connected the picker gives way to the offline chip
  import { modelStore } from "../../lib/models.svelte";
  import ModelMenu from "./ModelMenu.svelte";
  import EffortControl from "./EffortControl.svelte";
  import ContextRing from "../ui/ContextRing.svelte";

  interface Props {
    busy: boolean;
    // no provider is active: the run uses template stubs instead of a model
    offline?: boolean;
    effort?: number;
    contextUsed: number;
    placeholder?: string;
    onsend: (text: string) => void;
    onstop: () => void;
  }

  let { busy, offline = false, effort = $bindable(1), contextUsed, placeholder = "Опишите задачу или задайте вопрос", onsend, onstop }: Props = $props();

  let value = $state("");
  let area = $state<HTMLTextAreaElement>();
  // the window of the chosen model when the server says it, else a round guess for the ring
  const windowSize = $derived(modelStore.currentWindow ?? 200_000);

  function grow() {
    if (!area) return;
    area.style.height = "auto";
    area.style.height = `${Math.min(area.scrollHeight, 200)}px`;
  }

  function submit() {
    const text = value.trim();
    if (!text || busy) return;
    onsend(text);
    value = "";
    requestAnimationFrame(grow);
  }

  function onkey(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      submit();
    }
  }
</script>

<div class="composer" class:busy>
  <textarea bind:this={area} bind:value rows="1" {placeholder} oninput={grow} onkeydown={onkey}></textarea>
  <div class="bar">
    <div class="left">
      {#if offline}
        <div class="offline m-fade">
          <span class="off-chip" title="Модель не подключена: задачи идут по шаблонам, без языковой модели">
            <i aria-hidden="true"></i>офлайн-режим
          </span>
          <a class="off-link" href="#/settings/model">Подключить модель</a>
        </div>
      {:else}
        <ModelMenu />
      {/if}
      <EffortControl bind:level={effort} />
    </div>
    <div class="right">
      <ContextRing used={contextUsed} size={windowSize} />
      <button class="send m-press" class:stop={busy} onclick={busy ? onstop : submit} disabled={!busy && !value.trim()} aria-label={busy ? "остановить" : "отправить"} title={busy ? "Остановить" : "Отправить · Enter"}>
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path class="arrow" d="M10 15.5V5M5.5 9.5L10 5l4.5 4.5" />
          <rect class="square" x="5.5" y="5.5" width="9" height="9" rx="2.2" />
        </svg>
      </button>
    </div>
  </div>
</div>

<style>
  .composer { position: relative; padding: var(--space-3) var(--space-3) var(--space-3) var(--space-4); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); transition: border-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-base) var(--ease-standard); }
  .composer:focus-within { border-color: var(--accent-strong); box-shadow: var(--shadow-2), var(--ring); }
  textarea { width: 100%; resize: none; border: 0; outline: none; background: transparent; font: var(--fs-md) / var(--lh-body) var(--font-sans); color: var(--text); max-height: 200px; margin-bottom: var(--space-2); }
  textarea:focus-visible { box-shadow: none; outline: none; }
  textarea::placeholder { color: var(--text-faint); }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); flex-wrap: wrap; }
  .left, .right { display: flex; align-items: center; gap: var(--space-3); }
  .offline { display: inline-flex; align-items: center; gap: var(--space-2); font-size: var(--fs-xs); }
  .off-chip { display: inline-flex; align-items: center; gap: 6px; height: 28px; padding: 0 var(--space-3); border: 1px solid color-mix(in oklab, var(--warning) 45%, transparent); border-radius: var(--radius-pill); background: var(--warning-soft); color: var(--warning); font-weight: 500; cursor: help; }
  .off-chip i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
  .off-link { color: var(--accent-text); text-decoration: underline; text-underline-offset: 3px; text-decoration-color: color-mix(in oklab, var(--accent-text) 40%, transparent); }
  .off-link:hover { text-decoration-color: currentColor; }
  .off-link:focus-visible { box-shadow: var(--ring); }
  .send { position: relative; display: grid; place-items: center; width: 34px; height: 34px; border: 0; border-radius: 50%; background: var(--text); color: var(--text-inverse); cursor: pointer; transition: background-color var(--dur-base) var(--ease-standard), opacity var(--dur-base) var(--ease-standard); }
  .send:disabled { opacity: 0.28; cursor: default; }
  .send.stop { background: var(--mark-accent); color: var(--on-accent); }
  .send svg { width: 20px; height: 20px; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .arrow, .square { transform-box: view-box; transform-origin: 10px 10px; transition: transform var(--dur-slow) var(--ease-spring), opacity var(--dur-base) var(--ease-standard); }
  .square { fill: currentColor; stroke: none; opacity: 0; transform: scale(0.3) rotate(-90deg); }
  .stop .arrow { opacity: 0; transform: scale(0.3) rotate(90deg); }
  .stop .square { opacity: 1; transform: none; }
</style>
