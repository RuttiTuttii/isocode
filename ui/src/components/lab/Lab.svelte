<script lang="ts">
  // dev-only gallery of the new screens at #/lab: groups on the left, the chosen group on the right, a bar on top with
  // theme, motion level and the state of the fixtures. ?theme=, ?motion=, ?g= and ?s= in the address pick them directly
  import type { Component } from "svelte";
  import Segmented from "../kit/Segmented.svelte";
  import { STATES, type DemoState } from "./fixtures";
  import KitDemo from "./demos/KitDemo.svelte";
  import ChatDemo from "./demos/ChatDemo.svelte";
  import ComposerDemo from "./demos/ComposerDemo.svelte";
  import ContextDemo from "./demos/ContextDemo.svelte";
  import SettingsDemo from "./demos/SettingsDemo.svelte";
  import ChatsDemo from "./demos/ChatsDemo.svelte";
  import SortDemo from "./demos/SortDemo.svelte";
  import AdminDemo from "./demos/AdminDemo.svelte";

  interface Group {
    id: string;
    label: string;
    view: Component<{ st: DemoState }>;
    states: DemoState[];
  }
  const groups: Group[] = [
    { id: "kit", label: "Примитивы", view: KitDemo, states: ["normal", "loading", "error", "long"] },
    { id: "chat", label: "Блоки чата", view: ChatDemo, states: ["normal", "loading", "empty", "error", "long", "other"] },
    { id: "composer", label: "Поле ввода", view: ComposerDemo, states: ["normal", "empty", "long", "other"] },
    { id: "context", label: "Контекст", view: ContextDemo, states: ["normal", "loading", "empty", "long", "other"] },
    { id: "settings", label: "Настройки", view: SettingsDemo, states: ["normal", "loading", "empty", "error", "long", "other"] },
    { id: "chats", label: "Чаты", view: ChatsDemo, states: ["normal", "loading", "empty", "error", "long", "other"] },
    { id: "sort", label: "Сортировка", view: SortDemo, states: ["normal"] },
    { id: "admin", label: "Администрирование", view: AdminDemo, states: ["normal", "loading", "empty", "error", "long", "other"] }
  ];

  type Theme = "light" | "dark";
  type Motion = "full" | "reduced" | "off";

  // read the flags after "?" in the hash, the app router keeps them there
  const query = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const pickOf = <T extends string>(v: string | null, all: readonly T[], d: T): T => (all.includes(v as T) ? (v as T) : d);

  let theme = $state<Theme>(pickOf(query.get("theme"), ["light", "dark"], "light"));
  let motion = $state<Motion>(pickOf(query.get("motion"), ["full", "reduced", "off"], "full"));
  let gid = $state(pickOf(query.get("g"), groups.map((g) => g.id), "kit"));
  let st = $state<DemoState>(pickOf(query.get("s"), STATES.map((s) => s.value), "normal"));

  const group = $derived(groups.find((g) => g.id === gid) ?? groups[0]!);
  const stateOptions = $derived(STATES.filter((s) => group.states.includes(s.value)));

  $effect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.dataset.motion = motion;
  });

  // a group without the chosen state falls back to the normal one
  $effect(() => {
    if (!group.states.includes(st)) st = "normal";
  });

  // keep the address in sync without a hashchange, so a screenshot can open any state directly
  $effect(() => {
    // other keys (?p= of a demo) survive
    const q = new URLSearchParams(location.hash.split("?")[1] ?? "");
    q.set("theme", theme);
    q.set("motion", motion);
    q.set("g", gid);
    q.set("s", st);
    history.replaceState(null, "", `#/lab?${q.toString()}`);
  });
</script>

<div class="lab">
  <nav class="side" aria-label="Группы компонентов">
    <p class="brand">isocode<span>/</span> <em>lab</em></p>
    <ul>
      {#each groups as g (g.id)}
        <li>
          <button type="button" class="nav" aria-current={g.id === gid ? "page" : undefined} onclick={() => (gid = g.id)}>
            {g.label}
          </button>
        </li>
      {/each}
    </ul>
  </nav>
  <div class="x-main">
    <header class="bar">
      <Segmented label="Тема" size="sm" bind:value={theme} options={[{ value: "light", label: "Светлая" }, { value: "dark", label: "Тёмная" }]} />
      <Segmented
        label="Анимации"
        size="sm"
        bind:value={motion}
        options={[{ value: "full", label: "Полные" }, { value: "reduced", label: "Уменьшенные" }, { value: "off", label: "Выключены" }]}
      />
      <span class="sep"></span>
      <Segmented label="Состояние" size="sm" bind:value={st} options={stateOptions} />
    </header>
    <div class="content">
      <h1 class="title">{group.label}</h1>
      {#key `${gid}:${st}`}
        <div class="m-fade">
          <group.view {st} />
        </div>
      {/key}
    </div>
  </div>
</div>

<style>
  .lab {
    display: grid;
    grid-template-columns: 220px minmax(0, 1fr);
    height: 100vh;
    background: var(--bg);
    color: var(--text);
    font: 400 var(--fs-sm) / var(--lh-body) var(--font-sans);
  }
  .side { border-right: 1px solid var(--border); background: var(--surface); padding: var(--space-5) var(--space-3); overflow: auto; }
  .brand { margin: 0 0 var(--space-5) var(--space-2); font: 600 var(--fs-lg) / 1 var(--font-sans); letter-spacing: var(--tracking-tight); }
  .brand span { color: var(--accent-strong); }
  .brand em { font: italic 400 var(--fs-md) var(--font-display); color: var(--text-muted); }
  ul { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
  .nav {
    width: 100%;
    height: 32px;
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--text-muted);
    text-align: left;
    cursor: pointer;
    transition: background-color var(--dur-fast) var(--ease-standard), color var(--dur-fast) var(--ease-standard);
  }
  .nav:hover { background: color-mix(in oklab, var(--text) 4%, transparent); color: var(--text); }
  .nav[aria-current="page"] { background: var(--accent-soft); color: var(--text); }
  .x-main { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  .bar {
    position: sticky;
    top: 0;
    z-index: var(--z-sticky);
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
    padding: var(--space-3) var(--space-5);
    border-bottom: 1px solid var(--border);
    background: color-mix(in oklab, var(--bg) 88%, transparent);
    backdrop-filter: blur(12px);
  }
  .sep { flex: 1; }
  .content { flex: 1; min-height: 0; overflow: auto; padding: var(--space-5) var(--space-6) var(--space-8); }
  .title { margin: 0 0 var(--space-5); font: 400 var(--fs-xl) / var(--lh-snug) var(--font-display); letter-spacing: var(--tracking-tight); }
</style>
