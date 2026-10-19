<script lang="ts">
  // the model answered in a format the harness could not use. this is a normal recoverable event, not an error:
  // a quiet inline note with attempt dots. only when attempts run out does it become a real error with actions
  import type { RepairBlock } from "../../lib/chat";
  import AgentMark from "../ui/AgentMark.svelte";

  interface Props {
    block: RepairBlock;
    onretry?: () => void;
  }

  let { block, onretry }: Props = $props();
  // the headline names what went wrong, so a failing test does not read like a format error
  const fixing = $derived(
    block.cause === "policy" ? "Действие отклонено политикой, прошу исправить"
    : block.cause === "verify" ? "Проверка не прошла, исполнитель исправляет"
    : block.cause === "undeclared_changes" ? "Проверка изменила лишние файлы, исполнитель исправляет"
    : block.cause === "provider" ? "Модель не ответила"
    : "Формат ответа не прошёл проверку, прошу модель исправить"
  );
  const mark = $derived(block.status === "fixing" ? "thinking" : block.status === "fixed" ? "done" : "error");
</script>

<div class="repair {block.status}">
  <AgentMark state={mark} size={20} />
  <div class="copy">
    <span class="title">
      {#if block.status === "fixing"}{fixing}
      {:else if block.status === "fixed"}{block.cause && block.cause !== "invalid_json" ? "Исправлено" : "Формат исправлен"} с попытки {block.attempt}
      {:else}{block.cause && block.cause !== "invalid_json" ? "Исправить не удалось" : "Модель не смогла вернуть корректный ответ"}{/if}
    </span>
    <code>{block.reason}: {block.detail}</code>
  </div>
  <span class="dots" aria-label="попытка {block.attempt} из {block.max}">
    {#each Array.from({ length: block.max }, (_, i) => i) as i (i)}<i class:on={i < block.attempt}></i>{/each}
  </span>
  {#if block.status === "failed"}
    <button class="retry m-press" onclick={() => onretry?.()}>Повторить</button>
  {/if}
</div>

<style>
  .repair { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2) var(--space-4); background: var(--warning-soft); border: 1px solid color-mix(in srgb, var(--mark-warn) 30%, transparent); border-radius: var(--radius-md); font-size: var(--fs-sm); transition: background-color var(--dur-slow) var(--ease-standard), border-color var(--dur-slow) var(--ease-standard); }
  .repair.fixed { background: var(--success-soft); border-color: color-mix(in srgb, var(--mark-ok) 30%, transparent); }
  .repair.failed { background: var(--danger-soft); border-color: color-mix(in srgb, var(--mark-err) 35%, transparent); }
  .copy { display: flex; flex-direction: column; min-width: 0; flex: 1; }
  .title { font-weight: 500; }
  code { font: var(--fs-xs) var(--font-mono); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .dots { display: inline-flex; gap: 4px; }
  .dots i { width: 7px; height: 7px; border-radius: 50%; background: var(--border-strong); transition: background-color var(--dur-base) var(--ease-standard), transform var(--dur-base) var(--ease-spring); }
  .dots i.on { background: var(--mark-warn); transform: scale(1.1); }
  .fixed .dots i.on { background: var(--mark-ok); }
  .failed .dots i.on { background: var(--mark-err); }
  .retry { padding: 4px var(--space-4); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); font-size: var(--fs-xs); cursor: pointer; }
  .retry:hover { border-color: var(--accent-strong); }
</style>
