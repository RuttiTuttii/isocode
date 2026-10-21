<script lang="ts">
  // «Песочница»: where the agent's commands run, from the preflight report (lib/setup.ts), and the state of the image.
  // the choice of the backend is automatic in the core, so this is a status list, not a radio: it would change nothing
  import { onMount } from "svelte";
  import { runImagePull, runImageStatus, type ImageStatus } from "../../lib/api";
  import { activeSandbox, checkById, type PreflightReport } from "../../lib/setup";
  import { projects } from "../../lib/projectStore.svelte";
  import { isFailure } from "../../lib/types";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    report: PreflightReport | null;
    root?: string;
  }
  let { report, root: rootProp = "." }: Props = $props();
  const root = $derived(projects.root || rootProp);

  const active = $derived(activeSandbox(report));
  const row = $derived(checkById(report, "sandbox"));
  const BACKENDS = [
    { id: "docker", name: "Docker", note: "полный Linux" },
    { id: "podman", name: "Podman", note: "полный Linux" },
    { id: "wasi", name: "Встроенная", note: "WebAssembly и Python, без полного Linux" },
  ];
  const activeName = $derived(active === "wasi" ? "встроенная" : active === "local" ? "на этом компьютере" : (active ?? ""));

  let image = $state<ImageStatus | null>(null);
  let imageError = $state("");
  let pulling = $state(false);
  let pullError = $state("");
  let pulled = $state(false);

  async function loadImage() {
    const r = await runImageStatus(root);
    if (isFailure(r)) imageError = r.error;
    else {
      image = r;
      imageError = "";
    }
  }
  onMount(() => void loadImage());

  async function pull() {
    if (pulling) return;
    pulling = true;
    pullError = "";
    const r = await runImagePull(root);
    pulling = false;
    if (isFailure(r)) pullError = r.error;
    else {
      pulled = true;
      await loadImage();
    }
  }
</script>

<section class="sect" id="sandbox" aria-labelledby="h-sandbox">
  <h2 id="h-sandbox">Песочница <a href="#/settings/sandbox" aria-label="ссылка на раздел">#</a></h2>
  <p class="lead">Где выполняются команды агента.</p>
  <div class="rows">
    <SettingRow name="Бэкенд" hint="Выбирается автоматически: Docker или Podman, если есть, иначе встроенная" nameId="l-back">
      {#if !report}
        <span class="stat muted" role="status"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>проверяем…</span>
      {:else}
        <div class="backs" role="list" aria-labelledby="l-back">
          {#each BACKENDS as b (b.id)}
            <div class="back-opt" class:on={b.id === active} role="listitem" aria-current={b.id === active ? "true" : undefined}>
              <span>{b.name}<small>{b.note}</small></span>
              {#if b.id === active}
                <span class="stat ok"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>используется сейчас</span>
              {:else}
                <span class="stat muted">не используется</span>
              {/if}
            </div>
          {/each}
        </div>
        {#if row?.detail}<span class="desc">{row.detail}{active && !BACKENDS.some((b) => b.id === active) ? ` (${activeName})` : ""}</span>{/if}
      {/if}
    </SettingRow>
    <SettingRow name="Образ" hint="Для Docker и Podman">
      {#if imageError}
        <div class="snote err" role="alert">
          <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
          <span class="n-title">Не удалось узнать про образ</span>
          <code class="core">{imageError}</code>
          <div class="n-act"><button class="btn btn-sm" type="button" onclick={loadImage}>Повторить</button></div>
        </div>
      {:else if !image}
        <span class="stat muted" role="status"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>смотрим образ…</span>
      {:else if image.present === null}
        <span class="desc">Docker или Podman не найдены, образ не нужен: команды идут во встроенную песочницу.</span>
      {:else if image.present}
        <div class="line">
          <span class="stat ok"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>загружен</span>
          <code>{image.image}</code>
          {#if pulled}<span class="saved" role="status">готово</span>{/if}
        </div>
      {:else}
        <div class="line">
          <span class="stat warn"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4 3 20h18z" /><path d="M12 10v4M12 17v.01" /></svg>не загружен</span>
          <code>{image.image}</code>
        </div>
        <span class="desc">Пока образа нет, команды идут во встроенную песочницу.</span>
        {#if pullError}
          <div class="snote err" role="alert">
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
            <span class="n-title">Образ не загрузился</span>
            <code class="core">{pullError}</code>
          </div>
        {/if}
        <div class="line">
          <button class="btn btn-sm" type="button" disabled={pulling} aria-busy={pulling} onclick={pull}>
            {#if pulling}<svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>Загружаем…{:else}<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 10l5 5 5-5M5 20h14" /></svg>{pullError ? "Повторить" : "Загрузить образ"}{/if}
          </button>
        </div>
      {/if}
    </SettingRow>
  </div>
</section>
