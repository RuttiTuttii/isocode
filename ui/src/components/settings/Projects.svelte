<script lang="ts">
  // «Проекты»: a slot. the default folder for new projects and the list of recent ones (with «Забыть») come with the project
  // registry, which is built apart: it registers its component with registerProjectsSection (lib/settingsSlots.svelte.ts)
  // and it is mounted here. until then the section says what will be here, no fake controls
  import { settingsSlots } from "../../lib/settingsSlots.svelte";

  interface Props {
    onerror?: (text: string | null) => void;
  }
  let { onerror }: Props = $props();

  const Slot = $derived(settingsSlots.projects);
</script>

<section class="sect" id="projects" aria-labelledby="h-projects">
  <h2 id="h-projects">Проекты <a href="#/settings/projects" aria-label="ссылка на раздел">#</a></h2>
  {#if Slot}
    <Slot {onerror} />
  {:else}
    <div class="rows">
      <div class="set full">
        <div class="empty">
          <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7h6l2 2h10v10H3z" /></svg></span>
          <div>
            <b>Здесь будут папка для новых проектов и недавние</b>
            <p class="desc">Для каждого недавнего проекта будет кнопка «Забыть»: он уйдёт из списка, а папка останется на диске.</p>
          </div>
        </div>
      </div>
    </div>
  {/if}
</section>

<style>
  .empty { display: flex; gap: var(--space-4); align-items: flex-start; }
  .empty b { font-weight: 600; font-size: var(--fs-sm); }
  .empty p { margin-top: var(--space-1); }
</style>
