<script lang="ts">
  // «Проекты»: where new projects go and the recent ones from the registry (`harness project list`), with «Забыть».
  // forgetting only drops the entry from the list, the folder stays on disk; the toast offers to take it back.
  // the default folder is shown, not edited: the core takes it from HARNESS_PROJECTS_DIR, there is no setting to save yet
  import { projects, projectUi } from "../../lib/projectStore.svelte";
  import type { Project } from "../../lib/projects";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    onerror?: (text: string | null) => void;
  }
  let { onerror }: Props = $props();

  function when(iso: string): string {
    const d = new Date(iso);
    return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("ru-RU", { day: "numeric", month: "long" });
  }

  async function forget(p: Project) {
    onerror?.(null);
    const gone = await projects.forget(p.id);
    if (!gone) {
      onerror?.(projects.error || `не удалось убрать «${p.name}» из списка`);
      return;
    }
    projectUi.showToast(`«${gone.name}» убран из списка`, () => void projects.restore(gone));
  }
</script>

<section class="sect" id="projects" aria-labelledby="h-projects">
  <h2 id="h-projects">Проекты <a href="#/settings/projects" aria-label="ссылка на раздел">#</a></h2>
  <p class="lead">Куда ложатся новые проекты и какие вы открывали недавно.</p>
  <div class="rows">
    <SettingRow name="Папка для новых проектов" hint="Предлагается при создании проекта, там же можно выбрать другую" nameId="l-pdir">
      <code class="path" aria-labelledby="l-pdir">{projects.projectsDir || "~/IsoCode"}</code>
    </SettingRow>
    <SettingRow name="Новый проект" hint="Откроется тот же диалог, что и в рабочем месте" nameId="l-pnew">
      <button class="btn" type="button" aria-labelledby="l-pnew" onclick={(e) => projectUi.openDialog(e.currentTarget as Element)}>Создать или открыть…</button>
    </SettingRow>
    <div class="set full">
      {#if projects.status === "error"}
        <p class="desc" role="alert">{projects.error}</p>
      {:else if projects.list.length === 0}
        <p class="desc">Проектов пока нет. Первый появится, когда вы создадите или откроете папку.</p>
      {:else}
        <ul class="recent" aria-label="Недавние проекты">
          {#each projects.list as p (p.id)}
            <li class="recent-row">
              <div class="recent-main">
                <span class="recent-name">{p.name}{#if p.id === projects.currentId} <span class="src">открыт сейчас</span>{/if}</span>
                <span class="recent-path" title={p.path}>{p.path}</span>
                {#if !p.available}<span class="recent-warn">папка недоступна</span>{/if}
              </div>
              {#if when(p.last_opened_at)}<span class="recent-when">{when(p.last_opened_at)}</span>{/if}
              <button class="btn btn-ghost" type="button" aria-label={`Забыть проект ${p.name}`} onclick={() => forget(p)}>Забыть</button>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  </div>
</section>

<style>
  .path { font-family: var(--font-mono); font-size: var(--fs-xs); color: var(--text-muted); overflow-wrap: anywhere; }
  .recent { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); width: 100%; }
  .recent-row { display: flex; align-items: center; gap: var(--space-4); padding: var(--space-3) 0; border-top: 1px solid var(--border); }
  .recent-row:first-child { border-top: 0; }
  .recent-main { display: grid; gap: var(--space-1); min-width: 0; flex: 1; }
  .recent-name { font-weight: 600; font-size: var(--fs-sm); overflow-wrap: anywhere; }
  .recent-path { font-family: var(--font-mono); font-size: var(--fs-xs); color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .recent-warn { font-size: var(--fs-xs); color: var(--text-muted); }
  .recent-warn::before { content: "⚠ "; }
  .recent-when { font-size: var(--fs-xs); color: var(--text-muted); white-space: nowrap; }
</style>
