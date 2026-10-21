<script lang="ts">
  // «Git»: where git is found, and the two fixes that already exist (components/git/GitFix.svelte): download the portable one,
  // set the name and e-mail for commits. the same GitFix runs in the first start, so a download going on there is one and the same
  import { onMount, tick } from "svelte";
  import { runPreflight } from "../../lib/api";
  import { gitWhere, type StubState } from "../../lib/settings";
  import type { PreflightReport } from "../../lib/setup";
  import GitFix from "../git/GitFix.svelte";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    report: PreflightReport | null;
    stub?: StubState | null;
    onreport: (report: PreflightReport) => void;
  }
  let { report, stub = null, onreport }: Props = $props();

  const where = $derived(gitWhere(report));
  const recheck = () => (stub ? Promise.resolve(report as PreflightReport) : runPreflight(".", "system"));
  let host = $state<HTMLElement>();

  // the preview of «скачиваем» starts the download by itself, so the state can be looked at
  onMount(async () => {
    if (stub !== "git-dl") return;
    await tick();
    host?.querySelector<HTMLButtonElement>(".gitfix button.primary, .gitfix button")?.click();
  });

  const SOURCE = { system: "системный", portable: "портативный", custom: "указан вручную", unknown: "найден" } as const;
</script>

<section class="sect" id="git" aria-labelledby="h-git">
  <h2 id="h-git">Git <a href="#/settings/git" aria-label="ссылка на раздел">#</a></h2>
  <div class="rows">
    <SettingRow name="Где git" hint="Ищем в PATH, потом в папке приложения">
      {#if !report}
        <span class="stat muted" role="status"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>ищем git…</span>
      {:else if where.found}
        <div class="line">
          <span class="stat ok"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>{SOURCE[where.source]}</span>
          {#if where.version}<code>{where.version}</code>{/if}
        </div>
        {#if where.path}<span class="path" title={where.path}><bdi>{where.path}</bdi></span>{/if}
        {#if where.source === "portable"}
          <span class="desc">Ставили из IsoCode, работает только для приложения. Git в терминале это не меняет.</span>
        {/if}
      {:else}
        <div class="line"><span class="stat err"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10M17 7 7 17" /></svg>не найден</span></div>
        <span class="desc">Без git не создать проект и не сохранить работу агента. Портативный ставится в папку приложения, права администратора не нужны.</span>
      {/if}
    </SettingRow>
    <div class="set full">
      <div class="slot" bind:this={host}>
        <GitFix {report} {recheck} onchanged={onreport} />
      </div>
    </div>
  </div>
</section>
