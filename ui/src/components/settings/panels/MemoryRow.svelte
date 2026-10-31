<script lang="ts">
  // one memory entry. the person's words carry a quote with an accent bar and a link back to the chat;
  // an agent's conclusion has a dashed outline and says so. edit in place (Cmd/Ctrl+Enter saves, Esc cancels)
  import type { MemoryEntry } from "../../../lib/uiTypes";
  import MemorySource from "../../chat/blocks/MemorySource.svelte";
  import Confirm from "../../kit/Confirm.svelte";
  import IconButton from "../../kit/IconButton.svelte";
  import Toggle from "../../kit/Toggle.svelte";
  import { fmtDate } from "../../kit/format";
  import { replay } from "../../kit/motion";

  interface Props {
    entry: MemoryEntry;
    max?: number;
    // false keeps the editor open (the core refused); the reason comes in error
    onedit: (id: string, text: string) => boolean | void | Promise<boolean | void>;
    ontoggle: (id: string, enabled: boolean) => void;
    onremove: (id: string) => void;
    onopensource: (entry: MemoryEntry) => void;
    error?: string | null;
  }
  let { entry, max = 500, onedit, ontoggle, onremove, onopensource, error = null }: Props = $props();

  let editing = $state(false);
  let draft = $state("");
  let area: HTMLTextAreaElement | undefined = $state();
  let row: HTMLDivElement | undefined = $state();
  let trash: HTMLButtonElement | null = $state(null);
  let confirm = $state(false);
  let saving = $state(false);

  function start() {
    draft = entry.text;
    editing = true;
    queueMicrotask(() => {
      area?.focus();
      area?.setSelectionRange(draft.length, draft.length);
    });
  }
  async function save() {
    const t = draft.trim();
    if (!t || t.length > max) return replay(row, "k-shake");
    if (t === entry.text) return void (editing = false);
    saving = true;
    const ok = await onedit(entry.id, t);
    saving = false;
    if (ok === false) replay(row, "k-shake");
    else editing = false;
  }
  function keys(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      save();
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      editing = false;
    }
  }
</script>

<div bind:this={row} class="mrow" class:inferred={entry.source === "inferred"} class:off={!entry.enabled}>
  <div class="x-main">
    <MemorySource source={entry.source} />
    {#if editing}
      <div class="edit">
        <textarea
          bind:this={area}
          bind:value={draft}
          rows="3"
          aria-label="Текст записи"
          aria-invalid={draft.length > max || undefined}
          disabled={saving}
          onkeydown={keys}
        ></textarea>
        <div class="editbar">
          <span class="x-kbd">Ctrl+Enter сохранить · Esc отмена</span>
          <span class="count" class:over={draft.length > max}>{draft.length} / {max}</span>
        </div>
        {#if error}<p class="x-err" role="alert">{error}</p>{/if}
      </div>
    {:else}
      <p class="text">{entry.text}</p>
    {/if}
    <p class="meta">{fmtDate(entry.created_at)} · {entry.scope === "global" ? "глобально" : "проект"}{entry.enabled ? "" : " · выключена"}</p>
    {#if entry.source === "user_said" && entry.quote}
      <figure class="quote">
        <figcaption>слова твои</figcaption>
        <blockquote>«{entry.quote}»</blockquote>
        {#if entry.chat}
          <button type="button" class="x-link" onclick={() => onopensource(entry)}>Открыть в чате</button>
        {/if}
      </figure>
    {:else if entry.source === "inferred"}
      <p class="note">Вывод агента, это не твои слова</p>
    {/if}
  </div>
  <div class="side">
    <IconButton icon={editing ? "check" : "pencil"} label={editing ? "Сохранить" : "Править"} onclick={() => (editing ? save() : start())} />
    <Toggle label="Запись включена" checked={entry.enabled} onchange={(v) => ontoggle(entry.id, v)} />
    <IconButton bind:el={trash} icon="trash" label="Удалить" tone="danger" aria-expanded={confirm} onclick={() => (confirm = !confirm)} />
  </div>
</div>
<Confirm
  open={confirm}
  anchor={trash}
  text="Запись пропадёт из памяти. Агент перестанет её учитывать."
  action="Удалить"
  onconfirm={() => onremove(entry.id)}
  onclose={() => (confirm = false)}
/>

<style>
  .mrow {
    display: flex;
    gap: var(--space-4);
    padding: var(--space-4) var(--space-5);
    border-top: 1px solid var(--border);
    background: var(--surface-raised);
    transition: opacity var(--dur-base) var(--ease-standard), background-color var(--dur-base) var(--ease-standard);
  }
  .inferred { background: var(--surface); }
  .inferred .x-main { padding: var(--space-3); margin: calc(var(--space-3) * -1) 0; border: 1px dashed var(--border-strong); border-radius: var(--radius-md); }
  .off .x-main { opacity: 0.55; }
  .x-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; align-items: flex-start; transition: opacity var(--dur-base) var(--ease-standard); }
  .text { margin: 0; font-size: 14px; line-height: var(--lh-body); overflow-wrap: anywhere; }
  .inferred .text { color: var(--text-muted); }
  .meta { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); font-variant-numeric: tabular-nums; }
  .quote { margin: 2px 0 0; padding: 2px 0 2px var(--space-3); border-left: 2px solid var(--mark-accent); }
  figcaption { font: 500 var(--fs-2xs) / 1.6 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--accent-text); }
  blockquote { margin: 0; font: italic 400 var(--fs-sm) / var(--lh-body) var(--font-display); color: var(--text); overflow-wrap: anywhere; }
  .x-link {
    margin-top: 2px;
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent-text);
    font-size: var(--fs-xs);
    text-decoration: underline;
    text-decoration-color: color-mix(in oklab, var(--accent-text) 40%, transparent);
    text-underline-offset: 3px;
    cursor: pointer;
  }
  .x-link:hover { text-decoration-color: currentColor; }
  .x-link:focus-visible { box-shadow: var(--ring); }
  .note { margin: 0; color: var(--text-muted); font-size: var(--fs-xs); font-style: italic; }
  .side { display: flex; align-items: center; gap: var(--space-2); flex: none; align-self: flex-start; }
  .edit { width: 100%; animation: m-fade var(--dur-base) var(--ease-standard) both; }
  textarea {
    width: 100%;
    min-height: 72px;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--focus);
    border-radius: var(--radius-sm);
    background: var(--surface-raised);
    color: var(--text);
    font: 400 14px / var(--lh-body) var(--font-sans);
    resize: vertical;
    outline: none;
    box-shadow: var(--ring);
  }
  .editbar { display: flex; justify-content: space-between; margin-top: 4px; color: var(--text-muted); font-size: var(--fs-2xs); }
  .count { font-family: var(--font-mono); font-variant-numeric: tabular-nums; }
  .count.over { color: var(--danger); }
  .x-err { margin: 4px 0 0; color: var(--danger); font-size: var(--fs-xs); }
</style>
