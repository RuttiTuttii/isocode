<script lang="ts">
  // top of the sidebar: which project is open, and a popover to change it, search it, make a new one.
  // the button is a listbox trigger; the popover keeps the focus in the search field and moves a selection with the arrows
  // (combobox pattern), Enter opens the selected project, Esc closes and gives the focus back to the button
  import { tick, untrack } from "svelte";
  import { filterProjects, moveSelection, projectLine, tildePath } from "../../lib/projects";
  import { projects, projectUi } from "../../lib/projectStore.svelte";
  import Ico from "./Ico.svelte";

  let wrap = $state<HTMLElement>();
  let button = $state<HTMLButtonElement>();
  let search = $state<HTMLInputElement>();
  let query = $state("");
  let sel = $state(-1);

  const mac = typeof navigator !== "undefined" && /mac|iphone|ipad/i.test(navigator.platform || navigator.userAgent);
  const cmd = mac ? "⌘" : "Ctrl";

  const current = $derived(projects.current);
  const shown = $derived(filterProjects(projects.list, query));
  const gone = $derived(!!current && !current.available);
  const full = (path: string) => tildePath(path, projects.home);

  // the switcher is opened from outside too (cmd+O, "Открыть другой проект"): the flag lives in projectUi
  $effect(() => {
    if (!projectUi.switcher) return;
    // only the flag is tracked: resetting the query must not re-run this when the person types
    untrack(() => {
      query = "";
      sel = Math.max(0, projects.list.findIndex((p) => p.id !== projects.currentId));
      void tick().then(() => search?.focus());
    });
  });

  function toggle() {
    projectUi.switcher = !projectUi.switcher;
  }

  function close(refocus: boolean) {
    projectUi.switcher = false;
    if (refocus) void tick().then(() => button?.focus());
  }

  async function open(id: string) {
    close(true);
    if (id !== projects.currentId) await projects.select(id);
  }

  function newProject() {
    projectUi.openDialog(button);
  }

  function onkey(e: KeyboardEvent) {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close(true);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      sel = moveSelection(sel, e.key === "ArrowDown" ? 1 : -1, shown.length);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = shown[sel];
      if (target) void open(target.id);
    }
  }

  // a click anywhere else closes it; focus leaving through Tab does too
  function outside(e: PointerEvent) {
    if (projectUi.switcher && wrap && !wrap.contains(e.target as Node)) close(false);
  }
  function focusout(e: FocusEvent) {
    if (projectUi.switcher && wrap && e.relatedTarget instanceof Node && !wrap.contains(e.relatedTarget)) close(false);
  }

  $effect(() => {
    // typing narrows the list: the selection never points past its end
    if (sel >= shown.length) sel = shown.length ? 0 : -1;
    if (sel < 0 && shown.length) sel = 0;
  });
</script>

<svelte:window onpointerdown={outside} />

<div class="switcher" bind:this={wrap} onfocusout={focusout}>
  <button
    bind:this={button}
    class="proj m-press"
    class:none={!current}
    class:gone
    type="button"
    aria-haspopup="listbox"
    aria-expanded={projectUi.switcher}
    aria-controls="proj-pop"
    aria-describedby={gone ? "proj-gone" : undefined}
    aria-label={current ? `Проект ${current.name}, ${full(current.path)}. Сменить проект` : "Нет проекта. Создать или открыть"}
    onclick={toggle}
  >
    <span class="k-mt" class:warn={gone} class:faint={!current}><Ico name={gone ? "alert" : current ? "slash" : "folder"} /></span>
    <span class="tx">
      {#if current}
        <b title={current.name}>{current.name}</b>
        {#if gone}<small id="proj-gone">папка не найдена</small>{:else}<small class="k-path" title={current.path}><bdi>{full(current.path)}</bdi></small>{/if}
      {:else}
        <b>Нет проекта</b>
        <small>создай или открой папку</small>
      {/if}
    </span>
    {#if current}<Ico name="chevrons" class="chev" />{/if}
  </button>

  {#if projectUi.switcher}
    <div id="proj-pop" class="pop" role="dialog" aria-label="Проекты">
      <div class="q">
        <Ico name="search" />
        <input
          bind:this={search}
          bind:value={query}
          placeholder="Найти проект"
          aria-label="Найти проект"
          role="combobox"
          aria-expanded="true"
          aria-controls="plist"
          aria-activedescendant={sel >= 0 && shown[sel] ? `p-${shown[sel]?.id}` : undefined}
          autocomplete="off"
          spellcheck="false"
          onkeydown={onkey}
        />
        <span class="k-kbd" aria-hidden="true">esc</span>
      </div>
      {#if shown.length}
        <ul id="plist" role="listbox" aria-label="Недавние проекты">
          {#each shown as p, i (p.id)}
            {@const open_ = p.id === projects.currentId}
            <!-- the options are never focused (the search field keeps the focus, aria-activedescendant points here), so the mouse is the only thing that acts on them -->
            <!-- svelte-ignore a11y_click_events_have_key_events, a11y_interactive_supports_focus -->
            <li
              id="p-{p.id}"
              role="option"
              aria-selected={i === sel}
              aria-current={open_ ? "true" : undefined}
              class:active-row={open_}
              class:gone={!p.available}
              onpointermove={() => (sel = i)}
              onclick={() => void open(p.id)}
            >
              <span class="k-mt" class:warn={!p.available}><Ico name={p.available ? "slash" : "alert"} /></span>
              <span class="tx">
                <b title={p.name}>{p.name}</b>
                <span class="k-path" title={p.path}><bdi>{full(p.path)}</bdi></span>
              </span>
              {#if open_}
                <span class="k-stat cur"><Ico name="check" />открыт</span>
              {:else if !p.available}
                <span class="k-stat warn">нет папки</span>
              {:else if i === sel}
                <span class="k-kbd" aria-hidden="true">↵</span>
              {:else}
                <span></span>
              {/if}
            </li>
          {/each}
        </ul>
      {:else}
        <p class="none-found" role="status">{projects.list.length ? "Ничего не нашлось." : "Проектов пока нет."}</p>
      {/if}
      <div class="acts">
        <button type="button" onclick={newProject}><Ico name="plus" />Новый проект<span class="k-kbds" aria-hidden="true"><span class="k-kbd">{cmd}</span>{#if mac}<span class="k-kbd">⇧</span>{:else}<span class="k-kbd">Shift</span>{/if}<span class="k-kbd">N</span></span></button>
        <button type="button" onclick={() => projectUi.openDialog(button, "folder")}><Ico name="folder" />Открыть папку…<span class="k-kbds" aria-hidden="true"><span class="k-kbd">{cmd}</span><span class="k-kbd">O</span></span></button>
      </div>
    </div>
  {/if}
</div>

<style>
  .switcher { position: relative; }
  .proj {
    width: 100%; display: flex; align-items: center; gap: var(--space-3); padding: var(--space-2);
    border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface-raised); box-shadow: var(--shadow-1);
    cursor: pointer; text-align: left;
  }
  .proj:hover, .proj[aria-expanded="true"] { border-color: var(--border-strong); }
  .proj:focus-visible { box-shadow: var(--ring); }
  .tx { min-width: 0; flex: 1; display: grid; }
  .tx b { font-weight: 500; font-size: var(--fs-sm); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tx small { font: 400 var(--fs-xs) / 1.4 var(--font-mono); color: var(--text-muted); }
  .proj :global(.chev) { color: var(--text-muted); }
  .proj.none { border-style: dashed; box-shadow: none; background: transparent; }
  .proj.none b { color: var(--text-muted); }
  .proj.none small { font-family: var(--font-sans); }
  .proj.gone small { font-family: var(--font-sans); color: var(--warning); }

  .pop {
    position: absolute; z-index: var(--z-popover); top: calc(100% + var(--space-1)); left: 0;
    width: var(--switcher-w); max-height: var(--switcher-max-h); display: flex; flex-direction: column;
    background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-md); box-shadow: var(--shadow-3);
    animation: m-scale var(--dur-fast) var(--ease-out) both; transform-origin: top left;
  }
  .q { display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--border); }
  .q :global(.k-ico) { color: var(--text-muted); }
  .q input { flex: 1; min-width: 0; border: 0; background: transparent; height: var(--control-h); outline: none; font-size: var(--fs-sm); color: var(--text); }
  .q input:focus-visible { box-shadow: none; }
  .q input::placeholder { color: var(--text-faint); }
  .q:has(input:focus-visible) { box-shadow: inset 0 -2px 0 var(--accent-strong); }
  ul { list-style: none; margin: 0; padding: var(--space-1); overflow: auto; display: grid; gap: 1px; }
  li { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: var(--space-3); padding: var(--space-2); border-radius: var(--radius-sm); cursor: pointer; }
  li .tx b { font-weight: 400; }
  li[aria-selected="true"] { background: var(--accent-soft); }
  li.active-row { box-shadow: inset 2px 0 0 var(--accent-strong); background: var(--surface); }
  li.active-row[aria-selected="true"] { background: var(--accent-soft); }
  li .cur { color: var(--accent-text); }
  li.gone .tx b { color: var(--text-muted); }
  .none-found { margin: 0; padding: var(--space-4) var(--space-3); color: var(--text-muted); font-size: var(--fs-sm); }
  .acts { border-top: 1px solid var(--border); padding: var(--space-1); display: grid; }
  .acts button { display: flex; align-items: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-2); border: 0; border-radius: var(--radius-sm); background: transparent; font-size: var(--fs-sm); cursor: pointer; text-align: left; color: var(--text); }
  .acts button:hover { background: var(--surface); }
  .acts button:focus-visible { box-shadow: var(--ring); }
  .acts .k-kbds { margin-left: auto; }
</style>
