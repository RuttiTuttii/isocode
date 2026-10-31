<script lang="ts">
  // the sort pill in a stand-in sidebar header "ЗАДАЧИ" next to "фильтр", with a list that follows the order
  import { flip } from "svelte/animate";
  import type { TaskSort } from "../../../lib/uiTypes";
  import Icon from "../../kit/Icon.svelte";
  import { ease, ms } from "../../kit/motion";
  import SortMenu from "../../search/SortMenu.svelte";
  import Frame from "../Frame.svelte";
  import type { DemoState } from "../fixtures";

  // one state only, the prop is part of the lab contract
  let {}: { st: DemoState } = $props();

  let sort = $state<TaskSort>({ key: "status", dir: "asc" });
  const tasks = [
    { id: "014", title: "Обновление токена в auth", status: 0, when: 6, label: "в работе" },
    { id: "013", title: "Экспорт журнала событий", status: 3, when: 2, label: "влито" },
    { id: "012", title: "Лимит параллельных субагентов", status: 3, when: 1, label: "влито" },
    { id: "bf8c", title: "Refresh токена", status: 1, when: 5, label: "на ревью" },
    { id: "e91f", title: "Флаки тест test_gitbus_merge", status: 2, when: 4, label: "упало" }
  ];
  const sorted = $derived(
    [...tasks].sort((a, b) => {
      const d = sort.key === "status" ? a.status - b.status : a.when - b.when;
      return sort.dir === "asc" ? d : -d;
    })
  );
</script>

<Frame title="Сортировка задач" note="пилюля рядом с «фильтр»; применяется сразу">
  {#snippet children(log)}
    <div class="side">
      <div class="head">
        <span class="cap">Задачи</span>
        <span class="tools">
          <span class="fake"><Icon name="filter" size={12} /> фильтр</span>
          <SortMenu value={sort} onchange={(n) => { log("onchange", n); sort = n; }} />
        </span>
      </div>
      <ul>
        {#each sorted as t (t.id)}
          <li animate:flip={{ duration: ms("--dur-slow"), easing: ease("--ease-out") }}>
            <span class="tt">{t.title}</span><span class="meta">task/{t.id} · {t.label}</span>
          </li>
        {/each}
      </ul>
    </div>
  {/snippet}
</Frame>

<style>
  .side { width: 264px; padding: var(--space-3); border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); }
  .head { display: flex; align-items: center; justify-content: space-between; padding: 0 var(--space-2) var(--space-2); }
  .cap { font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); }
  .tools { display: inline-flex; align-items: center; gap: 2px; }
  .fake { display: inline-flex; align-items: center; gap: 5px; height: 24px; padding: 0 var(--space-2); color: var(--text-muted); font-size: var(--fs-xs); }
  ul { list-style: none; margin: 0; padding: 0; }
  li { display: flex; flex-direction: column; gap: 2px; padding: var(--space-2); border-radius: var(--radius-sm); background: var(--surface); }
  .tt { font-size: var(--fs-sm); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .meta { color: var(--text-muted); font: 400 var(--fs-2xs) / 1.3 var(--font-mono); }
</style>
