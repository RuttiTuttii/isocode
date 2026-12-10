<script lang="ts">
  // message box with the working controls of a desktop agent: model, reasoning level, context fill, send/stop.
  // the model is the store's choice (lib/models.svelte.ts); with no model connected the picker gives way to the offline chip
  import { modelStore } from "../../lib/models.svelte";
  import ModelMenu from "./ModelMenu.svelte";
  import EffortControl from "./EffortControl.svelte";
  import ContextRing from "../ui/ContextRing.svelte";
  import ContextPopover from "../context/ContextPopover.svelte";
  import FileChips from "./composer/FileChips.svelte";
  import AttachChips from "./composer/AttachChips.svelte";
  import Icon from "../kit/Icon.svelte";
  import { checkAdd, pastedName, readAttached, type Attached } from "../../lib/attachments";
  import MentionPicker from "./composer/MentionPicker.svelte";
  import ModeSwitch from "./composer/ModeSwitch.svelte";
  import SlashPalette from "./composer/SlashPalette.svelte";
  import type { ContextReportData, MentionItem, RunMode, SlashItem } from "../../lib/uiTypes";

  interface Props {
    busy: boolean;
    // no provider is active: the run uses template stubs instead of a model
    offline?: boolean;
    effort?: number;
    contextUsed: number;
    placeholder?: string;
    onsend: (text: string, files: Attached[]) => void;
    onstop: () => void;
    // the free chat: palettes for / and @, the run mode and the report behind the ring. without it the card is the plain one
    chat?: {
      slash: SlashItem[];
      mentions: MentionItem[];
      mode: RunMode;
      // code mode is on in the core: a small mark next to the run mode
      codeMode?: boolean;
      report: ContextReportData | null;
      compacting: boolean;
      onmode: (mode: RunMode) => void;
      onfiles: (query: string) => void;
      onreport: () => void;
      oncompact: (focus: string) => void;
    };
  }

  let { busy, offline = false, effort = $bindable(1), contextUsed, placeholder = "Опишите задачу или задайте вопрос", onsend, onstop, chat }: Props = $props();

  let value = $state("");
  let area = $state<HTMLTextAreaElement>();
  // files for the next message, only the free chat takes them
  let attached = $state<Attached[]>([]);
  let problem = $state("");
  let picker_ = $state<HTMLInputElement>();
  let fileSeq = 0;
  let dragging = $state(false);

  // called by the picker, the paste handler and the drop zone of the chat
  export async function addFiles(list: File[]) {
    if (!chat || list.length === 0) return;
    const { accepted, errors } = checkAdd(attached, list.map((f) => ({ name: f.name, size: f.size })));
    problem = errors.join(". ");
    try {
      const read = await Promise.all(accepted.map((i) => readAttached(list[i]!, `f${++fileSeq}`, (f) => URL.createObjectURL(f))));
      attached = [...attached, ...read];
    } catch {
      problem = "Не удалось прочитать файл";
    }
  }

  function removeAttached(index: number) {
    const gone = attached[index];
    if (gone?.preview) URL.revokeObjectURL(gone.preview);
    attached = attached.filter((_, i) => i !== index);
    problem = "";
  }

  function onpaste(event: ClipboardEvent) {
    const files = [...(event.clipboardData?.files ?? [])].map((f) => (f.name === "image.png" || !f.name ? new File([f], pastedName(f.type, new Date()), { type: f.type }) : f));
    if (!chat || files.length === 0) return;
    // a pasted picture is an attachment, pasted text keeps going into the field
    event.preventDefault();
    void addFiles(files);
  }
  // the window of the chosen model when the server says it, else a round guess for the ring
  const windowSize = $derived(modelStore.currentWindow ?? 200_000);
  // with a draft the send button queues it; without one (or outside the free chat) it stops the running turn
  const hasDraft = $derived(value.trim() !== "" || attached.length > 0);
  const stopping = $derived(busy && (!chat || !hasDraft));

  function grow() {
    if (!area) return;
    area.style.height = "auto";
    area.style.height = `${Math.min(area.scrollHeight, 200)}px`;
  }

  function submit() {
    const text = value.trim();
    // the free chat queues a message sent during a turn; the task flow has to wait for the turn
    if ((!text && attached.length === 0) || (busy && !chat)) return;
    onsend(text, attached);
    // the previews now belong to the sent message
    attached = [];
    problem = "";
    value = "";
    caret = 0;
    requestAnimationFrame(grow);
  }

  // the token right before the caret decides which palette is open
  let caret = $state(0);
  let dismissed = $state(false);
  let card = $state<HTMLDivElement>();
  let ringEl = $state<HTMLElement>();
  let ctxOpen = $state(false);
  let slash = $state<SlashPalette>();
  let picker = $state<MentionPicker>();
  const token = $derived.by(() => {
    const m = /(^|\s)([/@])([^\s]*)$/.exec(value.slice(0, caret));
    return m ? { sign: m[2] as "/" | "@", query: m[3] ?? "", at: caret - (m[3]?.length ?? 0) - 1 } : null;
  });
  const slashOpen = $derived(!!chat && !dismissed && token?.sign === "/");
  const atOpen = $derived(!!chat && !dismissed && token?.sign === "@");
  // the paths named with @ in the text are the chips above it
  const files = $derived.by(() => {
    // the word being typed is not a chip yet
    const text = token?.sign === "@" ? value.slice(0, token.at) + value.slice(caret) : value;
    return [...new Set([...text.matchAll(/(?:^|\s)@(\S+)/g)].map((m) => m[1]!))];
  });

  $effect(() => {
    if (atOpen) chat?.onfiles(token?.query ?? "");
  });

  function replaceToken(text: string) {
    if (!token) return;
    value = `${value.slice(0, token.at)}${text} ${value.slice(caret)}`;
    caret = token.at + text.length + 1;
    queueMicrotask(() => {
      area?.setSelectionRange(caret, caret);
      grow();
    });
  }

  function removeFile(path: string) {
    value = value.replace(new RegExp(`(^|\\s)@${path.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?=\\s|$)\\s?`, "g"), "$1");
  }

  function onkey(event: KeyboardEvent) {
    if (slash?.key(event) || picker?.key(event)) return;
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      submit();
    }
  }
</script>

<div
  class="composer" class:busy class:drop={dragging} bind:this={card}
  ondragover={(e) => { if (chat && e.dataTransfer?.types.includes("Files")) { e.preventDefault(); dragging = true; } }}
  ondragleave={() => (dragging = false)}
  ondrop={(e) => { if (!chat) return; e.preventDefault(); dragging = false; void addFiles([...(e.dataTransfer?.files ?? [])]); }}
  role="presentation"
>
  {#if chat}<AttachChips items={attached} onremove={removeAttached} />{/if}
  {#if chat}<FileChips paths={files} onremove={removeFile} />{/if}
  <textarea
    bind:this={area} bind:value rows="1" {placeholder}
    aria-controls={slashOpen ? "slash-palette" : atOpen ? "mention-picker" : undefined}
    aria-activedescendant={slashOpen ? slash?.activeId() : atOpen ? picker?.activeId() : undefined}
    oninput={(e) => { grow(); caret = e.currentTarget.selectionStart; dismissed = false; }}
    onclick={(e) => (caret = e.currentTarget.selectionStart)}
    onkeyup={(e) => { if (e.key.startsWith("Arrow") && !slashOpen && !atOpen) caret = e.currentTarget.selectionStart; }}
    onkeydown={onkey} {onpaste}
  ></textarea>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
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
      {#if chat}
        <input bind:this={picker_} type="file" multiple hidden onchange={(e) => { void addFiles([...(e.currentTarget.files ?? [])]); e.currentTarget.value = ""; }} />
        <button type="button" class="clip m-press" onclick={() => picker_?.click()} aria-label="прикрепить файлы" title="Прикрепить файлы: картинки и любые файлы, перетащить или вставить из буфера"><Icon name="paperclip" size={16} /></button>
        <ModeSwitch mode={chat.mode} onchange={chat.onmode} disabled={busy} />
        {#if chat.codeMode}<span class="codemark" title="Код-режим: модель работает через Python-скрипты. Выключается в настройках, раздел Контекст"><Icon name="terminal" size={12} />код</span>{/if}
      {/if}
    </div>
    <div class="right">
      {#if chat}
        <span bind:this={ringEl} role="presentation" onclick={() => { ctxOpen = !ctxOpen; if (ctxOpen) chat.onreport(); }}><ContextRing used={chat.report?.used_estimate ?? contextUsed} size={chat.report?.window || windowSize} notip /></span>
      {:else}
        <ContextRing used={contextUsed} size={windowSize} />
      {/if}
      <button class="send m-press" class:stop={stopping} onclick={stopping ? onstop : submit} disabled={!stopping && !hasDraft} aria-label={stopping ? "остановить" : busy ? "в очередь" : "отправить"} title={stopping ? "Остановить · Esc" : busy ? "В очередь · Enter" : "Отправить · Enter"}>
        <svg viewBox="0 0 20 20" aria-hidden="true">
          <path class="arrow" d="M10 15.5V5M5.5 9.5L10 5l4.5 4.5" />
          <rect class="square" x="5.5" y="5.5" width="9" height="9" rx="2.2" />
        </svg>
      </button>
    </div>
  </div>
</div>

{#if chat}
  <SlashPalette bind:this={slash} items={chat.slash} query={token?.query ?? ""} open={slashOpen} anchor={card ?? null} onpick={(it) => replaceToken(it.kind === "skill" ? `/skill:${it.name}` : `/${it.name}`)} onclose={() => (dismissed = true)} />
  <MentionPicker bind:this={picker} items={chat.mentions} query={token?.query ?? ""} open={atOpen} anchor={card ?? null} onpick={(it) => replaceToken(`@${it.path}`)} onclose={() => (dismissed = true)} />
  {#if chat.report}
    <ContextPopover report={chat.report} compacting={chat.compacting} open={ctxOpen} anchor={ringEl ?? null} onclose={() => (ctxOpen = false)} oncompact={(focus) => { ctxOpen = false; chat.oncompact(focus); }} />
  {/if}
{/if}

<style>
  .composer { position: relative; padding: var(--space-3) var(--space-3) var(--space-3) var(--space-4); background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); transition: border-color var(--dur-base) var(--ease-standard), box-shadow var(--dur-base) var(--ease-standard); }
  .composer:focus-within { border-color: var(--accent-strong); box-shadow: var(--shadow-2), var(--ring); }
  textarea { width: 100%; resize: none; border: 0; outline: none; background: transparent; font: var(--fs-md) / var(--lh-body) var(--font-sans); color: var(--text); max-height: 200px; margin-bottom: var(--space-2); }
  .composer.drop { border-color: var(--accent-strong); background: var(--accent-soft); }
  .problem { margin: 0 0 var(--space-2); font-size: var(--fs-xs); color: var(--danger); }
  .clip { display: grid; place-items: center; width: 28px; height: 28px; padding: 0; border: 0; border-radius: var(--radius-pill); background: transparent; color: var(--text-muted); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard); }
  .codemark { display: inline-flex; align-items: center; gap: var(--space-1); height: 22px; padding: 0 var(--space-2); border-radius: var(--radius-pill); background: var(--accent-soft); color: var(--accent-text); font-size: var(--fs-2xs); text-transform: uppercase; letter-spacing: var(--tracking-label); }
  .clip:hover { background: var(--surface); color: var(--text); }
  .clip:focus-visible { box-shadow: var(--ring); }
  textarea:focus-visible { box-shadow: none; outline: none; }
  textarea::placeholder { color: var(--text-faint); }
  .bar { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
  .left { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2) var(--space-3); flex: 1 1 auto; min-width: 0; }
  .right { display: flex; align-items: center; gap: var(--space-3); flex: none; }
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
