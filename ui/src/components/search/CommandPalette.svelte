<script lang="ts">
  // the command palette (cmd+k): tasks, dialogs, diff files and terminal commands in one list. mounted only while open,
  // the parent makes the workspace behind it inert and gets the focus back on close.
  // tasks are searched on every key press, the other groups go through `source` (debounce 120 ms, a late answer is dropped)
  import { onMount, untrack } from "svelte";
  import {
    GROUP_LABEL, GROUP_LIMIT, destination, fixLayout, groupsFor, moreLabel, parseQuery, plainItem, plural, rebuildQuery, searchTasks, searchedLine,
    latestRefs, type Corpus, type GroupKind, type ItemRef, type SearchItem,
  } from "../../lib/search";
  import type { GroupSource } from "../../lib/searchSource";
  import Icon from "./Icon.svelte";
  import ResultRow from "./ResultRow.svelte";

  interface Props {
    corpus: Corpus;
    recent: ItemRef[];
    source: GroupSource;
    now: number;
    onopen: (item: SearchItem, keepOpen: boolean) => void;
    onclose: () => void;
  }
  let { corpus, recent, source, now, onopen, onclose }: Props = $props();

  type AsyncKind = Exclude<GroupKind, "tasks">;
  interface Slot { status: "idle" | "loading" | "done" | "error"; items: SearchItem[]; total: number; error: string }
  const blank = (): Slot => ({ status: "idle", items: [], total: 0, error: "" });
  const ASYNC: AsyncKind[] = ["messages", "files", "commands"];
  // where a failed group says it failed
  const IN: Record<GroupKind, string> = { tasks: "задачах", messages: "диалогах", files: "файлах из diff", commands: "командах" };
  const MORE_OF: Record<GroupKind, [string, string, string]> = { tasks: ["задача", "задачи", "задач"], messages: ["реплика", "реплики", "реплик"], files: ["файл", "файла", "файлов"], commands: ["команда", "команды", "команд"] };

  let query = $state("");
  let slots = $state<Record<AsyncKind, Slot>>({ messages: blank(), files: blank(), commands: blank() });
  let limits = $state<Record<GroupKind, number>>({ ...GROUP_LIMIT });
  // the spinner and the skeletons wait for 150 ms, so a quick answer does not flicker
  let slow = $state(false);
  let selectedKey = $state("");
  let suggestion = $state<string | null>(null);
  let input = $state<HTMLInputElement>();
  let dialog = $state<HTMLDivElement>();
  let body = $state<HTMLDivElement>();

  const parsed = $derived(parseQuery(query));
  const kinds = $derived(groupsFor(parsed.scope));

  const taskGroup = $derived(kinds.includes("tasks") && !parsed.empty ? searchTasks(corpus, parsed, limits.tasks) : { kind: "tasks" as const, total: 0, items: [] });
  const views = $derived(
    kinds.map((kind) => {
      if (kind === "tasks") return { kind, status: "done" as Slot["status"], items: taskGroup.items, total: taskGroup.total, error: "" };
      const slot = slots[kind];
      return { kind, status: slot.status, items: slot.items, total: slot.total, error: slot.error };
    }),
  );

  const recentItems = $derived.by(() => {
    // what was opened lately, topped up to three with the newest things when the history is short
    const items: SearchItem[] = [];
    for (const ref of [...recent, ...latestRefs(corpus)]) {
      const item = plainItem(corpus, ref);
      if (item && items.length < 3 && !items.some((i) => i.kind === item.kind && i.id === item.id)) items.push(item);
    }
    return items;
  });

  interface Row { key: string; item?: SearchItem; more?: { kind: GroupKind; rest: number; total: number } }
  const rows = $derived.by((): Row[] => {
    if (parsed.empty) return recentItems.map((item) => ({ key: `r:${item.kind}:${item.id}`, item }));
    const out: Row[] = [];
    for (const view of views) {
      if (view.status === "error") continue;
      for (const item of view.items) out.push({ key: `${view.kind}:${item.id}`, item });
      if (view.total > view.items.length) out.push({ key: `${view.kind}:more`, more: { kind: view.kind, rest: view.total - view.items.length, total: view.total } });
    }
    return out;
  });
  const cur = $derived(Math.max(0, rows.findIndex((row) => row.key === selectedKey)));
  const current = $derived(rows[cur]);
  const indexOf = (key: string) => rows.findIndex((row) => row.key === key);

  const pending = $derived(views.filter((v) => v.status === "loading"));
  const searching = $derived(!parsed.empty && pending.length > 0);
  const failed = $derived(views.filter((v) => v.status === "error"));
  // every group of the search failed, so one message on top instead of one per group
  const allFailed = $derived(!parsed.empty && failed.length === views.length && views.length > 0);
  const none = $derived(!parsed.empty && !searching && !allFailed && rows.length === 0 && failed.length === 0);
  const skeletonKinds = $derived(pending.filter((v) => v.items.length === 0).map((v) => v.kind));

  // ---- searching the async groups
  let queryId = 0;
  const tokens: Record<AsyncKind, number> = { messages: 0, files: 0, commands: 0 };
  let timer: ReturnType<typeof setTimeout> | undefined;
  let slowTimer: ReturnType<typeof setTimeout> | undefined;

  function settle() {
    if (!ASYNC.some((kind) => slots[kind].status === "loading")) {
      slow = false;
      clearTimeout(slowTimer);
    }
  }

  async function exec(kind: AsyncKind, id: number, selectFrom = -1) {
    const mine = ++tokens[kind];
    const slot = slots[kind];
    slot.status = "loading";
    try {
      const result = await source(kind, parsed, limits[kind]);
      if (id !== queryId || mine !== tokens[kind]) return;
      slots[kind] = { status: "done", items: result.items, total: result.total, error: "" };
      if (selectFrom >= 0) {
        const fresh = result.items[selectFrom];
        if (fresh) selectedKey = `${kind}:${fresh.id}`;
      }
    } catch (err) {
      if (id !== queryId || mine !== tokens[kind]) return;
      slots[kind] = { status: "error", items: [], total: 0, error: err instanceof Error ? err.message : String(err) };
    }
    settle();
  }

  function arm(retryKind?: AsyncKind) {
    const wanted = retryKind ? [retryKind] : kinds.filter((k): k is AsyncKind => k !== "tasks");
    for (const kind of wanted) slots[kind].status = "loading";
    clearTimeout(slowTimer);
    slowTimer = setTimeout(() => (slow = true), 150);
    clearTimeout(timer);
    const id = queryId;
    timer = setTimeout(() => wanted.forEach((kind) => void exec(kind, id)), retryKind ? 0 : 120);
  }

  // a new text starts a new search: the old answers stay on screen until the new ones arrive
  $effect(() => {
    const q = parsed;
    untrack(() => {
      queryId += 1;
      limits = { ...GROUP_LIMIT };
      suggestion = null;
      clearTimeout(timer);
      if (body) body.scrollTop = 0;
      if (q.empty) {
        slots = { messages: blank(), files: blank(), commands: blank() };
        slow = false;
        clearTimeout(slowTimer);
        return;
      }
      arm();
    });
  });

  // nothing found: maybe the keyboard was on the other layout
  $effect(() => {
    const isNone = none;
    const q = parsed;
    if (!isNone) {
      suggestion = null;
      return;
    }
    const fixed = fixLayout(q.text);
    if (!fixed) return;
    const probe = parseQuery(rebuildQuery(q, fixed));
    let alive = true;
    void (async () => {
      let hits = searchTasks(corpus, probe, 1).total;
      for (const kind of groupsFor(probe.scope)) {
        if (hits || kind === "tasks") continue;
        try {
          hits += (await source(kind as AsyncKind, probe, 1)).total;
        } catch {
          // a failing group cannot confirm the guess
        }
      }
      if (alive && hits > 0) suggestion = fixed;
    })();
    return () => (alive = false);
  });

  onMount(() => {
    input?.focus({ preventScroll: true });
    return () => {
      queryId += 1;
      clearTimeout(timer);
      clearTimeout(slowTimer);
    };
  });

  // keep the selected row in view
  $effect(() => {
    const i = cur;
    if (!body) return;
    body.querySelector(`#sx-o-${i}`)?.scrollIntoView({ block: "nearest" });
  });

  // ---- actions
  function select(i: number) {
    if (!rows.length) return;
    const row = rows[(i + rows.length) % rows.length];
    if (row) selectedKey = row.key;
  }

  function expand(kind: GroupKind) {
    const prev = kind === "tasks" ? taskGroup.items.length : slots[kind as AsyncKind].items.length;
    limits[kind] += 20;
    if (kind === "tasks") {
      const fresh = searchTasks(corpus, parsed, limits.tasks).items[prev];
      if (fresh) selectedKey = `tasks:${fresh.id}`;
    } else {
      void exec(kind as AsyncKind, queryId, prev);
    }
  }

  function activate(row: Row | undefined, keepOpen: boolean) {
    if (!row) return;
    if (row.more) expand(row.more.kind);
    else if (row.item) onopen(row.item, keepOpen);
  }

  function keydown(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      // the first Esc clears the text, the second closes
      if (query) query = "";
      else onclose();
    } else if (e.key === "Tab") {
      // the focus stays inside: the field and the buttons of the list
      const stops = [...(dialog?.querySelectorAll<HTMLElement>("input, button") ?? [])];
      if (!stops.length) return;
      e.preventDefault();
      const at = stops.indexOf(document.activeElement as HTMLElement);
      stops[(at + (e.shiftKey ? -1 : 1) + stops.length) % stops.length]?.focus();
    }
  }

  function inputKeydown(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      select(cur + 1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      select(cur - 1);
    } else if ((e.key === "Home" || e.key === "End") && (!query || e.metaKey || e.ctrlKey)) {
      // with text in the field Home and End move the caret, as everywhere
      e.preventDefault();
      select(e.key === "Home" ? 0 : rows.length - 1);
    } else if (e.key === "Enter") {
      e.preventDefault();
      activate(current, e.metaKey || e.ctrlKey);
    }
  }

  // clicks on the dead parts of the palette must not pull the focus out of it
  function keepFocus(e: MouseEvent) {
    if (!(e.target instanceof Element) || !e.target.closest("input, button")) e.preventDefault();
  }

  const moreDest = (kind: GroupKind, total: number) => {
    const [one, few, many] = MORE_OF[kind];
    return `все ${total} ${plural(total, one, few, many)} с «${parsed.text}»`;
  };
  const dest = $derived(current?.item ? destination(current.item, now) : current?.more ? moreDest(current.more.kind, current.more.total) : "");
  const counts = $derived(views.filter((v) => v.items.length).map((v) => `${GROUP_LABEL[v.kind]} ${v.total}`).join(", "));
  const live = $derived(
    parsed.empty ? `недавнее: ${recentItems.length}`
      : allFailed ? "поиск не сработал"
      : failed.length ? `поиск по группе «${GROUP_LABEL[failed[0]?.kind ?? "messages"]}» не сработал, остальное найдено`
      : searching && !rows.length ? "ищем"
      : none ? "ничего не найдено"
      : `найдено ${views.reduce((n, v) => n + v.total, 0)}: ${counts}`,
  );
  const shown = (v: { items: SearchItem[]; total: number }) => (v.total > v.items.length ? `${v.items.length} из ${v.total}` : String(v.total));
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="scrim m-fade" onclick={onclose}></div>
<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="palette m-scale" role="dialog" aria-modal="true" aria-label="поиск" tabindex="-1" bind:this={dialog} onkeydown={keydown} onmousedown={keepFocus}>
  <div class="p-in">
    <Icon name="search" size="1.125rem" />
    <input
      bind:this={input} bind:value={query} type="text" role="combobox" aria-expanded="true" aria-controls="sx-list" aria-autocomplete="list"
      aria-activedescendant={rows.length ? `sx-o-${cur}` : undefined} autocomplete="off" spellcheck="false" placeholder="Задачи, реплики, файлы из diff, команды"
      onkeydown={inputKeydown}
    />
    {#if searching && slow}
      <svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>
    {/if}
    <span class="sx-kbd" aria-hidden="true">esc</span>
  </div>

  <div class="p-body" id="sx-list" role="listbox" aria-label="результаты" aria-busy={searching && slow} bind:this={body}>
    {#if parsed.empty}
      {#if recentItems.length}
        <div role="group" aria-label="недавнее, {recentItems.length}">
          <div class="grp" aria-hidden="true"><span class="t-label">недавнее</span><small>{recentItems.length}</small></div>
          {#each recentItems as item, i (item.kind + item.id)}
            <ResultRow id="sx-o-{i}" {item} {now} selected={i === cur} onpick={() => activate(rows[i], false)} onhover={() => (selectedKey = rows[i]?.key ?? "")} />
          {/each}
        </div>
      {/if}
      <div class="hints">
        <span class="sx-kbd">#</span><span>только задачи</span>
        <span class="sx-kbd">@</span><span>только файлы из diff</span>
        <span class="sx-kbd">$</span><span>только команды терминала</span>
        <span class="sx-kbd">"…"</span><span>точная фраза в репликах</span>
      </div>
    {:else if allFailed}
      <div class="p-note" role="alert">
        <Icon name="err" />
        <b>Поиск не сработал</b>
        <code>{failed[0]?.error}</code>
        <button class="sx-btn" type="button" onclick={() => { input?.focus(); kinds.forEach((k) => k !== "tasks" && arm(k as AsyncKind)); }}>Повторить</button>
      </div>
    {:else if none}
      <div class="p-empty">
        <Icon name="search" size="1.5rem" />
        <p class="t-heading">По «{parsed.text}» ничего</p>
        <p>{searchedLine(corpus, kinds)} Файлы вне diff и вывод команд не ищутся.</p>
        {#if suggestion}
          <div class="sugg"><button class="sx-btn" type="button" onclick={() => { input?.focus(); query = rebuildQuery(parsed, suggestion ?? ""); }}>Похоже на раскладку: искать «{suggestion}»</button></div>
        {/if}
      </div>
    {:else}
      {#each views as view (view.kind)}
        {#if view.status === "error"}
          <div class="grp"><span class="t-label">{GROUP_LABEL[view.kind]}</span><small>ошибка</small></div>
          <div class="p-note" role="alert">
            <Icon name="err" />
            <b>Не получилось поискать в {IN[view.kind]}</b>
            <code>{view.error}</code>
            <button class="sx-btn" type="button" onclick={() => { input?.focus(); arm(view.kind as AsyncKind); }}>Повторить</button>
          </div>
        {:else if view.items.length}
          <div role="group" aria-label="{GROUP_LABEL[view.kind]}, {view.total}">
            <div class="grp" aria-hidden="true"><span class="t-label">{GROUP_LABEL[view.kind]}</span><small>{shown(view)}</small></div>
            {#each view.items as item (item.id)}
              {@const i = indexOf(`${view.kind}:${item.id}`)}
              <ResultRow id="sx-o-{i}" {item} {now} selected={i === cur} onpick={() => activate(rows[i], false)} onhover={() => (selectedKey = rows[i]?.key ?? "")} />
            {/each}
            {#if view.total > view.items.length}
              {@const i = indexOf(`${view.kind}:more`)}
              <ResultRow id="sx-o-{i}" more={moreLabel(view.kind, view.total - view.items.length)} {now} selected={i === cur} onpick={() => activate(rows[i], false)} onhover={() => (selectedKey = rows[i]?.key ?? "")} />
            {/if}
          </div>
        {/if}
      {/each}
      {#if slow && skeletonKinds.length}
        <div class="grp"><span class="t-label">{skeletonKinds.map((k) => GROUP_LABEL[k]).join(", ")}</span><small>ищем…</small></div>
        {#each [0, 1, 2] as n (n)}
          <div class="skel" aria-hidden="true"><i class="m-shimmer"></i><span><b class="m-shimmer" style="width:{n === 1 ? 58 : 72}%"></b><b class="m-shimmer" style="width:{n === 1 ? 36 : 44}%"></b></span></div>
        {/each}
      {/if}
    {/if}
  </div>

  <div class="p-foot">
    <div class="dest">
      {#if dest}
        <span aria-hidden="true">→</span><span>откроется: <b>{dest}</b></span>
      {:else if none}
        <span>Esc закроет, ⌫ поправит запрос</span>
      {/if}
    </div>
    <div class="keys" aria-hidden="true">
      <span><span class="sx-kbd">↑</span><span class="sx-kbd">↓</span> выбрать</span>
      <span><span class="sx-kbd">↵</span> открыть</span>
    </div>
  </div>
  <p class="sx-sr" role="status" aria-live="polite">{live}</p>
</div>

<style>
  .scrim { position: fixed; inset: 0; z-index: var(--z-modal); background: var(--overlay); }
  .palette {
    position: fixed; z-index: var(--z-modal); left: 50%; top: var(--palette-top);
    width: min(var(--palette-w), 100% - var(--space-6)); max-height: var(--palette-max-h);
    translate: -50% 0;
    display: flex; flex-direction: column;
    background: var(--surface-raised); border: 1px solid var(--border-strong); border-radius: var(--radius-lg); box-shadow: var(--shadow-3);
    overflow: hidden;
    transform-origin: 50% 0;
    outline: none;
  }
  .p-in { flex: none; display: flex; align-items: center; gap: var(--space-3); padding: 0 var(--space-4); height: calc(var(--control-h) + var(--space-5)); border-bottom: 1px solid var(--border); }
  .p-in > :global(.ico) { color: var(--text-muted); }
  .p-in input { flex: 1; min-width: 0; border: 0; background: transparent; outline: none; font-size: var(--fs-lg); }
  .p-in input:focus-visible { box-shadow: none; }
  .p-in input::placeholder { color: var(--text-faint); }
  .p-in:focus-within { box-shadow: inset 0 -2px 0 var(--accent); }
  .spin { width: 1rem; height: 1rem; flex: none; color: var(--accent-strong); }
  .spin circle { fill: none; stroke: currentColor; stroke-width: 2.4; stroke-linecap: round; stroke-dasharray: 22 60; }
  .p-body { flex: 1; min-height: 0; overflow: auto; padding: var(--space-2); scroll-padding: var(--space-6) 0 var(--space-2); }
  .grp { padding: var(--space-3) var(--space-3) var(--space-1); display: flex; justify-content: space-between; align-items: baseline; position: sticky; top: calc(var(--space-2) * -1); background: var(--surface-raised); z-index: 1; }
  .grp small { font-size: var(--fs-2xs); color: var(--text-muted); font-variant-numeric: tabular-nums; }
  .skel { display: grid; grid-template-columns: auto 1fr; gap: var(--space-3); align-items: center; min-height: var(--result-h); padding: var(--space-2) var(--space-3); }
  .skel i { display: block; width: 1.75rem; height: 1.75rem; border-radius: var(--radius-sm); }
  .skel span { display: grid; gap: var(--space-1); }
  .skel b { display: block; height: 0.6rem; border-radius: var(--radius-xs); }
  .p-note { margin: var(--space-1) var(--space-3) var(--space-2); padding: var(--space-3); display: grid; grid-template-columns: auto 1fr auto; gap: var(--space-1) var(--space-3); align-items: start; border: 1px solid var(--border); border-left: 3px solid var(--danger); border-radius: var(--radius-sm); background: var(--danger-soft); font-size: var(--fs-sm); }
  .p-note > :global(.ico) { color: var(--danger); margin-top: 2px; }
  .p-note code { grid-column: 2; justify-self: start; max-width: 100%; overflow-wrap: anywhere; font: var(--fs-xs) var(--font-mono); padding: 2px var(--space-2); border-radius: var(--radius-xs); background: var(--surface-raised); }
  .p-note :global(.sx-btn) { grid-row: 1 / span 2; grid-column: 3; }
  .p-empty { padding: var(--space-6) var(--space-5); display: grid; justify-items: center; text-align: center; gap: var(--space-2); }
  .p-empty :global(.ico) { color: var(--text-faint); }
  .p-empty .t-heading { font-size: var(--fs-lg); margin: 0; }
  .p-empty p { margin: 0; max-width: 28rem; font-size: var(--fs-sm); color: var(--text-muted); }
  .p-empty p.t-heading { color: var(--text); }
  .sugg { margin-top: var(--space-2); }
  .hints { margin: var(--space-2) var(--space-3) var(--space-3); padding: var(--space-3); border-radius: var(--radius-sm); background: var(--surface); display: grid; grid-template-columns: auto 1fr; gap: var(--space-1) var(--space-3); align-items: center; font-size: var(--fs-xs); color: var(--text-muted); }
  .hints .sx-kbd { font-family: var(--font-mono); justify-self: start; }
  .p-foot { flex: none; display: flex; align-items: center; gap: var(--space-4); padding: var(--space-2) var(--space-4); border-top: 1px solid var(--border); background: var(--surface); font-size: var(--fs-xs); color: var(--text-muted); min-height: calc(var(--control-h) - var(--space-1)); }
  .dest { flex: 1; min-width: 0; display: flex; gap: var(--space-1); align-items: center; white-space: nowrap; overflow: hidden; }
  .dest span { overflow: hidden; text-overflow: ellipsis; }
  .dest b { color: var(--text); font-weight: 500; }
  .keys { display: inline-flex; gap: var(--space-3); align-items: center; flex: none; }
  .keys span { display: inline-flex; gap: 3px; align-items: center; }
</style>
