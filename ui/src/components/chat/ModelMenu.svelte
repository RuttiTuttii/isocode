<script lang="ts">
  // model picker: a chip that opens an upward menu. the menu stays in the DOM so open and close can animate.
  // models come grouped by provider (lib/models.ts buildMenu); a group says where its list came from: live, the built-in
  // hint, or nothing (reason + «Повторить»). keys: arrows, Home/End, Enter, Esc; above 8 models a filter takes the typing
  import { onMount, tick } from "svelte";
  import {
    HINT_TEXT, PROTOCOL_LABEL, STATE_WORD, buildMenu, flatItems, formatMultiplier, formatWindow, needsFilter, providerState, reasonHint, reasonText, windowTitle,
    type MenuItem,
  } from "../../lib/models";
  import { modelStore } from "../../lib/models.svelte";

  let open = $state(false);
  let wrap = $state<HTMLDivElement>();
  let chip = $state<HTMLButtonElement>();
  let menu = $state<HTMLDivElement>();
  let list = $state<HTMLDivElement>();
  let filter = $state<HTMLInputElement>();
  let query = $state("");
  let cursor = $state(0);
  // the cursor moved by keys: a group that needs explaining then explains itself without a hover
  let keys = $state(false);
  let said = $state("");

  const sel = $derived(modelStore.effective);
  const cur = $derived(modelStore.current);
  const dot = $derived(modelStore.currentState);
  const filtering = $derived(needsFilter(modelStore.providers));
  const groups = $derived(buildMenu(modelStore.providers, filtering ? query : ""));
  const items = $derived(flatItems(groups));
  const at = $derived(new Map(items.map((it, i) => [it.key, i])));
  const waiting = $derived(modelStore.status === "idle" || (modelStore.status === "loading" && modelStore.providers.length === 0));
  const failed = $derived(modelStore.status === "error" && modelStore.providers.length === 0);
  const showList = $derived(!waiting && !failed && modelStore.providers.length > 0);
  const chipWaiting = $derived(!sel && (modelStore.status === "idle" || modelStore.status === "loading" || modelStore.rowsStatus === "loading"));
  const cursorGroup = $derived(groups.findIndex((g) => g.items.some((it) => at.get(it.key) === cursor)));
  const isLocal = $derived(cur?.model?.local ?? cur?.provider.protocol === "ollama");
  const curMult = $derived(formatMultiplier(cur?.model?.costMultiplier));

  function close(back = true) {
    if (!open) return;
    open = false;
    if (back) chip?.focus({ preventScroll: true });
  }

  async function show() {
    void modelStore.ensure();
    modelStore.dismissNotice();
    query = "";
    keys = false;
    open = true;
    // the cursor starts on the chosen model
    const chosen = sel ? buildMenu(modelStore.providers).flatMap((g) => g.items).findIndex((it) => it.kind === "model" && it.provider === sel.provider && it.entry.id === sel.model) : -1;
    cursor = Math.max(0, chosen);
    await tick();
    const target = filter ?? list ?? menu?.querySelector<HTMLElement>("button, a[href]") ?? menu;
    target?.focus({ preventScroll: true });
    scrollToCursor();
  }

  const toggle = () => (open ? close() : void show());

  function scrollToCursor() {
    list?.querySelector(`#mm-opt-${cursor}`)?.scrollIntoView({ block: "nearest" });
  }

  function move(to: number) {
    if (items.length === 0) return;
    cursor = (to + items.length) % items.length;
    keys = true;
    void tick().then(scrollToCursor);
  }

  async function activate(item: MenuItem | undefined) {
    if (!item) return;
    if (item.kind === "model") {
      modelStore.select(item.provider, item.entry.id);
      said = `Выбрана модель ${item.entry.id}, провайдер ${item.provider}.`;
      close();
      return;
    }
    said = `Спрашиваем ${item.provider} ещё раз.`;
    await modelStore.retry(item.provider);
    const next = modelStore.providers.find((p) => p.name === item.provider);
    said = next && next.source !== "none" ? `${item.provider}: список получен.` : `${item.provider}: ${reasonText(next?.reason ?? "")}.`;
  }

  async function refresh() {
    said = "Обновляем список моделей.";
    await modelStore.refresh();
    said = modelStore.status === "error" ? `Не удалось обновить список: ${modelStore.error}` : "Список моделей обновлён.";
  }

  function onmenukey(e: KeyboardEvent) {
    const onButton = e.target instanceof HTMLButtonElement || e.target instanceof HTMLAnchorElement;
    switch (e.key) {
      case "Escape":
        e.preventDefault();
        e.stopPropagation();
        close();
        return;
      case "ArrowDown":
        e.preventDefault();
        return move(cursor + 1);
      case "ArrowUp":
        e.preventDefault();
        return move(cursor - 1);
      case "PageDown":
        e.preventDefault();
        return move(Math.min(cursor + 5, items.length - 1));
      case "PageUp":
        e.preventDefault();
        return move(Math.max(cursor - 5, 0));
      case "Home":
        if (e.target === filter && query) return;
        e.preventDefault();
        return move(0);
      case "End":
        if (e.target === filter && query) return;
        e.preventDefault();
        return move(items.length - 1);
      case "Enter":
        if (onButton || e.isComposing) return;
        e.preventDefault();
        void activate(items[cursor]);
        return;
      default:
        // typing anywhere in the menu goes to the filter
        if (filter && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey && e.target !== filter) filter.focus();
    }
  }

  function onchipkey(e: KeyboardEvent) {
    if (!open && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      void show();
    }
  }

  // the filter changes the list under the cursor: it goes back to the top
  function onfilter() {
    cursor = 0;
    keys = true;
  }

  // the list shrank under the cursor (a retry that came back empty)
  $effect(() => {
    if (cursor >= items.length) cursor = Math.max(0, items.length - 1);
  });

  // the notice about a stale choice fades by itself
  $effect(() => {
    if (!modelStore.notice) return;
    const t = setTimeout(() => modelStore.dismissNotice(), 9000);
    return () => clearTimeout(t);
  });

  onMount(() => void modelStore.ensure());
</script>

<svelte:window
  onpointerdown={(e) => {
    if (open && wrap && !wrap.contains(e.target as Node)) close(false);
  }}
/>

<div class="wrap" bind:this={wrap} onfocusout={(e) => open && e.relatedTarget && !wrap?.contains(e.relatedTarget as Node) && close(false)}>
  <button
    class="chip m-press" bind:this={chip} type="button" onclick={toggle} onkeydown={onchipkey}
    aria-haspopup="listbox" aria-expanded={open} aria-controls="mm-menu" aria-label={sel ? `Модель: ${sel.model}, провайдер ${sel.provider}` : "Выбор модели"}
  >
    {#if sel}
      <span class="prov">{sel.provider}</span>
      <b title={sel.model}>{sel.model}</b>
      {#if curMult}<em class="mult" title="Коэффициент списания токенов">{curMult}</em>{/if}
      {#if isLocal}<em class="local">локально</em>{/if}
      {#if dot && dot !== "live"}<i class="dot {dot}" title={dot === "hint" ? "Список встроенный" : "Провайдер не отвечает"}></i>{/if}
    {:else if chipWaiting}
      <span class="sk m-shimmer" aria-hidden="true"></span><span class="sr">Загружаем модели</span>
    {:else}
      <b class="none">Модель не выбрана</b>
    {/if}
    <svg class="chev" class:open viewBox="0 0 16 16" aria-hidden="true"><path d="M4 6l4 4 4-4" /></svg>
  </button>

  {#if modelStore.notice && !open}
    <div class="notice m-rise" role="status">
      <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6" /><path d="M8 5v3.5M8 11v.01" /></svg>
      <span>{modelStore.notice}</span>
      <button type="button" aria-label="Закрыть уведомление" onclick={() => modelStore.dismissNotice()}><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" /></svg></button>
    </div>
  {/if}

  <div class="menu" class:open id="mm-menu" role="dialog" aria-label="Выбор модели" aria-busy={modelStore.loadingList} tabindex="-1" inert={!open} bind:this={menu} onkeydown={onmenukey}>
    <header class="mhead">
      <p class="t-label">модель</p>
      <button class="refresh m-press" type="button" aria-label="Обновить список моделей" title="Обновить список" disabled={modelStore.loadingList} onclick={() => void refresh()}>
        <svg class:m-spin={modelStore.loadingList} viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3" /></svg>
      </button>
    </header>

    {#if filtering}
      <div class="find">
        <svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5" /><path d="M10.5 10.5 14 14" /></svg>
        <input
          bind:this={filter} bind:value={query} oninput={onfilter} type="text" role="combobox" aria-label="Найти модель" aria-expanded="true" aria-controls="mm-list"
          aria-activedescendant={items.length ? `mm-opt-${cursor}` : undefined} placeholder="Найти модель" autocomplete="off" spellcheck="false"
        />
      </div>
    {/if}

    {#if showList}
      <div
        class="list" class:stale={modelStore.loadingList} id="mm-list" role="listbox" aria-label="Модели" bind:this={list}
        tabindex={filtering ? -1 : 0} aria-activedescendant={items.length ? `mm-opt-${cursor}` : undefined}
      >
        {#each groups as g, gi (g.provider.name)}
          {@const state = providerState(g.provider)}
          {@const busy = modelStore.retrying.includes(g.provider.name)}
          <div class="group" class:kbd={keys && cursorGroup === gi} role="group" aria-labelledby="mm-g-{gi}" aria-describedby={state === "hint" ? `mm-h-${gi}` : undefined}>
            <div class="ghead" id="mm-g-{gi}">
              {#if busy}
                <svg class="spinner m-spin" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.5" /></svg>
              {:else}
                <i class="dot {state}" aria-hidden="true"></i>
              {/if}
              <b>{g.provider.name}</b>
              <small>{PROTOCOL_LABEL[g.provider.protocol]}</small>
              <span class="flags">
                {#if state === "hint"}<span class="badge hint">подсказка</span>{/if}
                {#if g.allLocal}<em class="local">локально</em>{/if}
              </span>
              <span class="sr">, {STATE_WORD[state]}</span>
            </div>
            {#if state === "hint"}
              <div class="explain" id="mm-h-{gi}"><p>{HINT_TEXT}</p></div>
            {:else if state === "dead"}
              <p class="reason" role="note">
                <b>{reasonText(g.provider.reason)}</b>{#if g.provider.error}<span class="detail" title={g.provider.error}>{g.provider.error}</span>{/if}
                {#if reasonHint(g.provider.reason)}<span class="advice">{reasonHint(g.provider.reason)}</span>{/if}
              </p>
            {/if}
            {#each g.items as it (it.key)}
              {@const i = at.get(it.key) ?? 0}
              {#if it.kind === "model"}
                {@const on = !!sel && sel.provider === it.provider && sel.model === it.entry.id}
                <!-- options are driven by the menu's key handler (aria-activedescendant); the click is the same action -->
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_interactive_supports_focus -->
                <div
                  class="item" class:on class:cur={cursor === i} id="mm-opt-{i}" role="option" aria-selected={on} style="--i:{Math.min(i, 8)}"
                  onclick={() => void activate(it)} onmouseenter={() => ((cursor = i), (keys = false))}
                >
                  <b title={it.entry.id}>{it.entry.id}</b>
                  <span class="side">
                    {#if it.entry.local && !g.allLocal}<em class="local">локально</em>{/if}
                    {#if formatMultiplier(it.entry.costMultiplier)}<span class="mult t-num" title="Коэффициент стоимости токенов">{formatMultiplier(it.entry.costMultiplier)}</span>{/if}
                    {#if it.entry.window !== null}<span class="win t-num" title={windowTitle(it.entry.window)}>{formatWindow(it.entry.window)}</span>{/if}
                    <svg class="tick" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7" /></svg>
                  </span>
                </div>
              {:else}
                <!-- svelte-ignore a11y_click_events_have_key_events, a11y_interactive_supports_focus -->
                <div
                  class="item retry" class:cur={cursor === i} id="mm-opt-{i}" role="option" aria-selected="false" aria-label="Повторить запрос к {g.provider.name}"
                  onclick={() => void activate(it)} onmouseenter={() => ((cursor = i), (keys = false))}
                >
                  <svg class:m-spin={busy} viewBox="0 0 16 16" aria-hidden="true"><path d="M13.5 8a5.5 5.5 0 1 1-1.6-3.9M13.5 2.5v3h-3" /></svg>
                  <span>{busy ? "Спрашиваем…" : "Повторить"}</span>
                </div>
              {/if}
            {/each}
          </div>
        {/each}
        {#if items.length === 0}
          <p class="empty">Ничего не нашлось по «{query}»</p>
        {/if}
      </div>
    {:else if waiting}
      <div class="skeleton" aria-hidden="true">
        {#each [3, 2] as rows, g (g)}
          <div class="sk-head"><i class="m-shimmer"></i><span class="m-shimmer"></span></div>
          {#each { length: rows } as _, r (r)}<div class="sk-row" style="--w:{58 + ((g * 3 + r * 7) % 4) * 9}%"><span class="m-shimmer"></span><i class="m-shimmer"></i></div>{/each}
        {/each}
      </div>
      <p class="sr" role="status">Загружаем список моделей…</p>
    {:else if failed}
      <div class="state" role="alert">
        <b>Не удалось получить список моделей</b>
        <code>{modelStore.error}</code>
        <button class="again m-press" type="button" onclick={() => void refresh()}>Повторить</button>
      </div>
    {:else}
      <div class="state">
        <b>Провайдеров нет</b>
        <span>Подключите модель, и она появится здесь.</span>
      </div>
    {/if}

    <footer class="mfoot"><a href="#/settings/model" onclick={() => close(false)}>Провайдеры и ключи</a></footer>
  </div>
  <p class="sr" role="status" aria-live="polite">{said}</p>
</div>

<style>
  .wrap { position: relative; min-width: 0; }
  .sr { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }

  .chip { display: inline-flex; align-items: center; gap: 6px; max-width: 320px; height: 28px; padding: 0 var(--space-2) 0 var(--space-3); background: none; border: 1px solid var(--border); border-radius: var(--radius-pill); color: var(--text); font-size: var(--fs-xs); cursor: pointer; transition: border-color var(--dur-fast) var(--ease-standard), background-color var(--dur-fast) var(--ease-standard); }
  .chip:hover { border-color: var(--accent); background: var(--surface-sunken); }
  .chip:focus-visible { box-shadow: var(--ring); border-color: var(--accent-strong); }
  .chip b { font-weight: 500; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .chip b.none { color: var(--text-muted); }
  .prov { color: var(--text-faint); flex: none; }
  .prov::after { content: "·"; margin-left: 6px; }
  .sk { width: 112px; height: 10px; border-radius: var(--radius-pill); }
  .local { font-style: normal; flex: none; font-size: var(--fs-2xs); padding: 0 6px; border-radius: var(--radius-pill); background: var(--success-soft); color: var(--success); }
  .mult { font-style: normal; flex: none; font-size: var(--fs-2xs); padding: 0 5px; border-radius: var(--radius-pill); background: var(--surface-sunken); color: var(--text-muted); }
  .chev { flex: none; width: 14px; height: 14px; fill: none; stroke: var(--text-muted); stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; transition: transform var(--dur-base) var(--ease-out); }
  .chev.open { transform: rotate(180deg); }

  /* a status dot never stands alone: the group header and the chip tooltip say it in words too */
  .dot { flex: none; width: 8px; height: 8px; border-radius: 50%; background: var(--mark-ok); }
  .dot.hint { background: transparent; border: 2px solid var(--mark-warn); }
  .dot.dead { background: var(--mark-err); }
  .chip .dot { margin-left: -2px; }

  .notice { position: absolute; left: 0; bottom: calc(100% + 8px); width: 320px; max-width: calc(100vw - 32px); display: flex; align-items: flex-start; gap: var(--space-2); padding: var(--space-2) var(--space-2) var(--space-2) var(--space-3); background: var(--warning-soft); border: 1px solid color-mix(in oklab, var(--warning) 40%, transparent); border-radius: var(--radius-md); box-shadow: var(--shadow-2); font-size: var(--fs-xs); line-height: 1.45; z-index: var(--z-popover); }
  .notice > svg { flex: none; width: 14px; height: 14px; margin-top: 2px; fill: none; stroke: var(--warning); stroke-width: 1.8; stroke-linecap: round; }
  .notice span { flex: 1; }
  .notice button { flex: none; display: grid; place-items: center; width: 22px; height: 22px; border: 0; border-radius: 50%; background: none; color: var(--text-muted); cursor: pointer; }
  .notice button:hover { color: var(--text); background: var(--surface-raised); }
  .notice button svg { width: 12px; height: 12px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; }

  .menu { position: absolute; left: 0; bottom: calc(100% + 8px); width: 340px; max-width: calc(100vw - 32px); display: flex; flex-direction: column; padding: var(--space-2); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-3); z-index: var(--z-popover); outline: none; opacity: 0; visibility: hidden; transform: translateY(8px) scale(0.96); transform-origin: bottom left; transition: opacity var(--dur-fast) var(--ease-standard), transform var(--dur-base) var(--ease-out), visibility 0s linear var(--dur-base); }
  .menu.open { opacity: 1; visibility: visible; transform: none; transition-delay: 0s; }
  .mhead { display: flex; align-items: center; justify-content: space-between; margin: var(--space-1) var(--space-1) var(--space-1) var(--space-3); }
  .mhead .t-label { margin: 0; }
  .refresh { display: grid; place-items: center; width: 26px; height: 26px; border: 0; border-radius: 50%; background: none; color: var(--text-muted); cursor: pointer; }
  .refresh:hover:not(:disabled) { color: var(--text); background: var(--surface-sunken); }
  .refresh:focus-visible { box-shadow: var(--ring); }
  .refresh:disabled { cursor: progress; }
  .refresh svg { width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }

  .find { position: relative; margin: 0 var(--space-1) var(--space-2); }
  .find svg { position: absolute; left: 10px; top: 50%; width: 14px; height: 14px; margin-top: -7px; fill: none; stroke: var(--text-faint); stroke-width: 1.8; stroke-linecap: round; pointer-events: none; }
  .find input { width: 100%; height: 32px; padding: 0 var(--space-3) 0 32px; border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface); font-size: var(--fs-sm); outline: none; transition: border-color var(--dur-fast) var(--ease-standard), box-shadow var(--dur-fast) var(--ease-standard); }
  .find input:focus-visible { border-color: var(--accent-strong); box-shadow: var(--ring); }
  .find input::placeholder { color: var(--text-faint); }

  .list { max-height: min(340px, 46vh); overflow-y: auto; overscroll-behavior: contain; outline: none; transition: opacity var(--dur-base) var(--ease-standard); scrollbar-width: thin; }
  .list.stale { opacity: 0.55; }
  .list:focus-visible { box-shadow: none; }
  .group + .group { margin-top: var(--space-1); padding-top: var(--space-1); border-top: 1px solid var(--border); }
  .ghead { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-3) var(--space-1); font-size: var(--fs-xs); }
  .ghead b { font-weight: 600; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ghead small { color: var(--text-faint); font-size: var(--fs-2xs); white-space: nowrap; }
  .flags { margin-left: auto; display: inline-flex; gap: var(--space-1); }
  .spinner { flex: none; width: 8px; height: 8px; overflow: visible; }
  .spinner circle { fill: none; stroke: var(--accent-strong); stroke-width: 2.4; stroke-linecap: round; stroke-dasharray: 18 40; }
  .badge { font-size: var(--fs-2xs); padding: 0 6px; border-radius: var(--radius-pill); cursor: help; }
  .badge.hint { background: var(--warning-soft); color: var(--warning); }

  /* the hint explains itself under its header: on hover of the header, or while the keys are inside the group */
  .explain { display: grid; grid-template-rows: 0fr; transition: grid-template-rows var(--dur-base) var(--ease-out); }
  .explain p { overflow: hidden; margin: 0; padding: 0 var(--space-3); font-size: var(--fs-xs); line-height: 1.45; color: var(--text-muted); min-height: 0; }
  .ghead:hover + .explain, .group.kbd .explain { grid-template-rows: 1fr; }
  .ghead:hover + .explain p, .group.kbd .explain p { padding-bottom: var(--space-2); }

  .reason { display: grid; gap: 2px; margin: 0 var(--space-1) var(--space-1); padding: var(--space-2) var(--space-3); border-left: 3px solid var(--danger); border-radius: var(--radius-sm); background: var(--danger-soft); font-size: var(--fs-xs); line-height: 1.4; animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .reason b { font-weight: 600; }
  .reason .detail { font-family: var(--font-mono); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .reason .advice { color: var(--text-muted); }

  .item { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); padding: var(--space-2) var(--space-3); border-radius: var(--radius-md); cursor: pointer; transition: background-color var(--dur-fast) var(--ease-standard); }
  .menu.open .item { animation: m-rise var(--dur-base) var(--ease-out) both; animation-delay: calc(var(--i) * 30ms); }
  .item b { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: var(--fs-sm); font-weight: 500; }
  .item.cur { background: var(--surface-sunken); }
  .item.on { background: var(--accent-soft); }
  .item.on b { font-weight: 600; }
  .menu:has(.list:focus-visible) .item.cur, .menu:has(.find input:focus-visible) .item.cur { box-shadow: inset 0 0 0 1.5px var(--accent-strong); }
  .side { display: flex; align-items: center; gap: var(--space-2); flex: none; color: var(--text-muted); font-size: var(--fs-2xs); }
  .tick { width: 14px; height: 14px; fill: none; stroke: var(--accent-text); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; transform: scale(0); transition: transform var(--dur-base) var(--ease-spring); }
  .item.on .tick { transform: scale(1); }
  .item.retry { justify-content: flex-start; gap: var(--space-2); margin: 0 var(--space-1) var(--space-1); color: var(--accent-text); font-size: var(--fs-xs); font-weight: 500; border: 1px solid var(--border); background: var(--surface-raised); }
  .item.retry.cur { background: var(--accent-soft); border-color: var(--accent); }
  .item.retry svg { width: 13px; height: 13px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }

  .empty { margin: 0; padding: var(--space-4) var(--space-3); text-align: center; color: var(--text-muted); font-size: var(--fs-sm); }

  .skeleton { display: grid; gap: var(--space-1); padding: var(--space-1) var(--space-3) var(--space-2); }
  .sk-head { display: flex; align-items: center; gap: var(--space-2); margin-top: var(--space-2); }
  .sk-head i { width: 8px; height: 8px; border-radius: 50%; }
  .sk-head span { width: 84px; height: 10px; border-radius: var(--radius-pill); }
  .sk-row { display: flex; align-items: center; justify-content: space-between; height: 34px; }
  .sk-row span { width: var(--w); height: 12px; border-radius: var(--radius-pill); }
  .sk-row i { width: 30px; height: 10px; border-radius: var(--radius-pill); }

  .state { display: grid; gap: var(--space-2); justify-items: start; padding: var(--space-3) var(--space-3) var(--space-2); font-size: var(--fs-sm); }
  .state code { max-width: 100%; font: var(--fs-xs) / 1.45 var(--font-mono); color: var(--text-muted); overflow-wrap: anywhere; }
  .state span { color: var(--text-muted); font-size: var(--fs-xs); }
  .again { height: 28px; padding: 0 var(--space-3); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface-raised); font-size: var(--fs-xs); font-weight: 500; cursor: pointer; }
  .again:hover { border-color: var(--accent-strong); }
  .again:focus-visible { box-shadow: var(--ring); }

  .mfoot { margin: var(--space-1) var(--space-1) 0; padding: var(--space-2) var(--space-2) var(--space-1); border-top: 1px solid var(--border); font-size: var(--fs-xs); }
  .mfoot a { color: var(--text-muted); text-decoration: none; }
  .mfoot a:hover { color: var(--accent-text); }
  .mfoot a:focus-visible { box-shadow: var(--ring); }

  @media (max-width: 420px) { .chip { max-width: 220px; } }
</style>
