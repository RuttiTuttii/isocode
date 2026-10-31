<script lang="ts">
  // past chats as a split view: a searchable list on the left, a line numbered reader on the right.
  // search waits 250ms after typing; hits replace the rows and open the chat at the matched line, which glows once
  import { tick } from "svelte";
  import type { ChatHit, ChatSummary, Failure } from "../../lib/uiTypes";
  import Button from "../kit/Button.svelte";
  import Confirm from "../kit/Confirm.svelte";
  import CopyButton from "../kit/CopyButton.svelte";
  import EmptyState from "../kit/EmptyState.svelte";
  import Icon from "../kit/Icon.svelte";
  import Notice from "../kit/Notice.svelte";
  import Skeleton from "../kit/Skeleton.svelte";
  import { fmtInt, fmtStamp, plural } from "../kit/format";
  import { enter, leave, replay } from "../kit/motion";

  interface Props {
    chats: ChatSummary[];
    hits: ChatHit[];
    query?: string;
    lines: string[] | null; // the opened chat, readable transcript
    opened: string | null;
    loading?: boolean;
    error?: Failure | null;
    onsearch: (q: string) => void;
    onopen: (id: string, from?: number) => void;
    onremove: (id: string) => void;
  }
  let { chats, hits, query = $bindable(""), lines, opened, loading = false, error = null, onsearch, onopen, onremove }: Props = $props();

  const DEBOUNCE_MS = 250; // the brief's pause before a search goes out
  let timer: ReturnType<typeof setTimeout> | undefined;
  function typed() {
    clearTimeout(timer);
    timer = setTimeout(() => onsearch(query.trim()), DEBOUNCE_MS);
  }
  $effect(() => () => clearTimeout(timer));

  const searching = $derived(query.trim() !== "");
  const byId = $derived(new Map(chats.map((c) => [c.id, c])));
  const current = $derived(opened ? byId.get(opened) ?? null : null);

  // "[word]" in a snippet becomes a mark, everything else stays text
  function marks(snippet: string): { t: string; m: boolean }[] {
    const out: { t: string; m: boolean }[] = [];
    const re = /\[([^\]]*)\]/g;
    let last = 0;
    for (let m = re.exec(snippet); m; m = re.exec(snippet)) {
      if (m.index > last) out.push({ t: snippet.slice(last, m.index), m: false });
      out.push({ t: m[1] ?? "", m: true });
      last = re.lastIndex;
    }
    if (last < snippet.length) out.push({ t: snippet.slice(last), m: false });
    return out;
  }

  // a transcript line that starts a message carries its role: "user: …", "assistant: …", "tool read_file: …"
  type Role = "user" | "assistant" | "tool" | null;
  const parsed = $derived.by(() => {
    let role: Role = null;
    return (lines ?? []).map((raw) => {
      const m = /^(user|assistant|tool)(?:[ :]([^:]{0,40}))?:\s?(.*)$/.exec(raw);
      if (m) {
        role = m[1] as Role;
        return { role, label: m[2] ? `${m[1]} ${m[2]}` : (m[1] ?? ""), text: m[3] ?? "", head: true };
      }
      return { role, label: "", text: raw, head: false };
    });
  });

  // jump to a hit: wait for the lines, center the row, glow it once
  let jump = $state<number | null>(null);
  let reader: HTMLDivElement | undefined = $state();
  $effect(() => {
    const at = jump;
    if (at === null || !lines || !reader) return;
    tick().then(() => {
      const row = reader?.querySelector<HTMLElement>(`[data-line="${at}"]`);
      row?.scrollIntoView({ block: "center" });
      replay(row, "k-flash");
      jump = null;
    });
  });

  function open(id: string, from?: number) {
    jump = from ?? null;
    onopen(id, from);
  }

  // arrows walk the list, the focused row opens on Enter like any button
  function listKeys(e: KeyboardEvent) {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    const items = [...(e.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>("button.item")];
    const i = items.indexOf(document.activeElement as HTMLButtonElement);
    const next = items[Math.max(0, Math.min(items.length - 1, i + (e.key === "ArrowDown" ? 1 : -1)))];
    if (next) {
      e.preventDefault();
      next.focus();
    }
  }

  let confirm = $state(false);
  let delBtn: HTMLButtonElement | null = $state(null);
</script>

<div class="split">
  <aside class="side">
    <label class="search">
      <Icon name="search" size={14} />
      <input type="search" placeholder="Поиск по прошлым чатам" aria-label="Поиск по прошлым чатам" bind:value={query} oninput={typed} />
    </label>

    {#if error}<div class="pad"><Notice tone="danger">{error.message}</Notice></div>{/if}

    <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
    <ul class="list" aria-label={searching ? "Найдено в чатах" : "Чаты"} onkeydown={listKeys}>
      {#if loading}
        {#each [0, 1, 2, 3, 4] as i (i)}
          <li class="sk"><Skeleton width="80%" height="12px" /><Skeleton width="40%" height="10px" /></li>
        {/each}
      {:else if searching}
        {#each hits as h, i (`${h.chat}:${h.line}:${i}`)}
          <li class="m-rise" style:--i={Math.min(i, 7)}>
            <button type="button" class="item" class:sel={h.chat === opened} onclick={() => open(h.chat, h.line)}>
              <span class="title one">{byId.get(h.chat)?.title || h.chat}</span>
              <span class="snip">
                <span class="role {h.role}">{h.tool ? `${h.role} ${h.tool}` : h.role}</span>
                {#each marks(h.snippet) as part, j (j)}{#if part.m}<mark>{part.t}</mark>{:else}{part.t}{/if}{/each}
              </span>
              <span class="meta">{fmtStamp(h.when)} · строка {fmtInt(h.line)}</span>
            </button>
          </li>
        {:else}
          <li class="none">Ничего не нашлось. Поиск ищет слова целиком, перефразировку он не найдёт</li>
        {/each}
      {:else}
        {#each chats as c, i (c.id)}
          <li class="m-rise" style:--i={Math.min(i, 7)}>
            <button type="button" class="item" class:sel={c.id === opened} aria-current={c.id === opened || undefined} onclick={() => open(c.id)}>
              <span class="title">{c.title || "Без названия"}</span>
              <span class="meta">{fmtStamp(c.last)} · {fmtInt(c.messages)} {plural(c.messages, "сообщение", "сообщения", "сообщений")}</span>
            </button>
          </li>
        {/each}
      {/if}
    </ul>
    {#if !loading && !searching && chats.length === 0}
      <EmptyState compact icon="comment" title="Чатов пока нет" text="Чаты появятся здесь, если в настройках включено их сохранение." />
    {/if}
  </aside>

  <section class="reader" aria-label="Чат">
    {#key opened}
      <div class="pane" in:enter={{ x: 24, dur: "--dur-slow" }} out:leave={{ x: -8 }}>
        {#if !opened}
          <div class="placeholder">
            <EmptyState compact icon="comment" title="Выбери чат слева" text="Или найди нужное поиском: попадание откроет чат на нужной строке." />
          </div>
        {:else}
          <header class="head">
            <div class="hl">
              <h3 class="ht">{current?.title || "Без названия"}</h3>
              <span class="id"><code>{opened}</code><CopyButton text={opened} compact /></span>
            </div>
            <Button bind:el={delBtn} size="sm" variant="danger" icon="trash" aria-expanded={confirm} onclick={() => (confirm = !confirm)}>Удалить</Button>
          </header>
          <div bind:this={reader} class="lines" tabindex="-1">
            {#if lines === null}
              {#each [0, 1, 2, 3, 4, 5] as i (i)}<div class="skl"><Skeleton width="{40 + ((i * 17) % 50)}%" height="11px" /></div>{/each}
            {:else}
              {#each parsed as l, i (i)}
                <div class="ln {l.role ?? ''}" class:start={l.head} data-line={i + 1}>
                  <span class="no">{i + 1}</span>
                  <span class="who">{l.label}</span>
                  <span class="tx">{l.text}</span>
                </div>
              {/each}
            {/if}
          </div>
        {/if}
      </div>
    {/key}
  </section>
</div>

<Confirm
  open={confirm}
  anchor={delBtn}
  text="Чат пропадёт из истории и из поиска. Вернуть его будет нельзя."
  action="Удалить чат"
  onconfirm={() => opened && onremove(opened)}
  onclose={() => (confirm = false)}
/>

<style>
  .split {
    display: grid;
    grid-template-columns: 300px minmax(0, 1fr);
    height: 560px;
    border: 1px solid var(--border);
    border-radius: var(--radius-md);
    background: var(--surface-raised);
    overflow: hidden;
  }
  .side { display: flex; flex-direction: column; min-height: 0; border-right: 1px solid var(--border); background: var(--surface); }
  .search {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    height: 32px;
    margin: var(--space-3);
    padding: 0 var(--space-3);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    background: var(--surface-sunken);
    color: var(--text-muted);
  }
  .search:focus-within { border-color: var(--focus); box-shadow: var(--ring); }
  .search input { flex: 1; min-width: 0; border: 0; outline: none; background: transparent; color: var(--text); font-size: var(--fs-sm); }
  .search input:focus-visible { box-shadow: none; }
  .pad { padding: 0 var(--space-3) var(--space-3); }
  .list { flex: 1; min-height: 0; overflow: auto; margin: 0; padding: 0 var(--space-2) var(--space-2); list-style: none; }
  .item {
    display: flex;
    flex-direction: column;
    gap: 4px;
    width: 100%;
    padding: var(--space-2) var(--space-3);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text);
    text-align: left;
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard);
  }
  .item:hover { background: color-mix(in oklab, var(--text) 4%, transparent); }
  .item.sel { background: var(--accent-soft); }
  .item:focus-visible { box-shadow: var(--ring); }
  .title {
    font: 500 var(--fs-sm) / 1.35 var(--font-sans);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
  }
  .title.one { -webkit-line-clamp: 1; line-clamp: 1; }
  .meta { color: var(--text-muted); font-size: var(--fs-2xs); font-variant-numeric: tabular-nums; }
  .snip {
    color: var(--text-muted);
    font-size: var(--fs-xs);
    line-height: var(--lh-body);
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }
  mark { background: var(--accent-soft); color: var(--text); border-radius: 2px; padding: 0 1px; }
  .sel mark { background: color-mix(in oklab, var(--mark-accent) 30%, transparent); }
  .role { margin-right: 6px; font: 500 var(--fs-2xs) / 1 var(--font-mono); }
  .role.user, .ln.user .who { color: var(--accent-text); }
  .role.assistant, .ln.assistant .who { color: var(--text); }
  .role.tool, .ln.tool .who { color: var(--text-muted); }
  .sk { display: flex; flex-direction: column; gap: 6px; padding: var(--space-3); }
  .none { padding: var(--space-3); color: var(--text-muted); font-size: var(--fs-xs); line-height: var(--lh-body); }
  .reader { display: grid; min-width: 0; min-height: 0; }
  .pane { grid-area: 1 / 1; display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .placeholder { margin: auto; }
  .head { display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-3) var(--space-3) var(--space-5); border-bottom: 1px solid var(--border); }
  .hl { flex: 1; min-width: 0; }
  .ht { margin: 0; font: 400 var(--fs-lg) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .id { display: inline-flex; align-items: center; gap: 2px; color: var(--text-muted); }
  code { font: 400 var(--fs-xs) / 1 var(--font-mono); }
  .lines { flex: 1; min-height: 0; overflow: auto; padding: var(--space-2) 0; font: 400 var(--fs-xs) / 20px var(--font-mono); outline: none; }
  .ln { display: grid; grid-template-columns: 52px 112px minmax(0, 1fr); padding-right: var(--space-4); }
  .ln.start { margin-top: 6px; }
  .no { padding-right: var(--space-3); color: var(--text-faint); text-align: right; -webkit-user-select: none; user-select: none; }
  .who { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-right: var(--space-2); font-weight: 500; }
  .tx { white-space: pre-wrap; overflow-wrap: anywhere; font-family: var(--font-sans); font-size: var(--fs-sm); line-height: 20px; }
  .ln.tool .tx { color: var(--text-muted); font-family: var(--font-mono); font-size: var(--fs-xs); }
  .skl { padding: 6px var(--space-5); }
</style>
