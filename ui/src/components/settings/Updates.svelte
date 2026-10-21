<script lang="ts">
  // «Обновления»: the version and the check come from UpdateBar (variant "section", lib/update.ts), this adds the
  // «Проверять автоматически» switch. the flag is read by the updater at every tick, so it works without a restart
  import { untrack } from "svelte";
  import UpdateBar from "../UpdateBar.svelte";
  import { AUTO_CHECK_KEY, autoCheckEnabled, type PreviewMode } from "../../lib/update";
  import { writeSetting, type StubState } from "../../lib/settings";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    stub?: StubState | null;
    onerror?: (text: string | null) => void;
    // a newer version was found: the contents list shows it
    onupdate?: (version: string | null) => void;
  }
  let { stub = null, onerror, onupdate }: Props = $props();

  const store = (() => {
    try {
      return localStorage;
    } catch {
      return null;
    }
  })();

  let auto = $state(autoCheckEnabled(store));
  let saved = $state(false);
  let error = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;

  const fixed = untrack(() => stub);
  const mode: PreviewMode | null = fixed === "update" ? "available" : fixed === "updates" ? "none" : null;

  function toggle() {
    const next = !auto;
    const result = stub ? ({ ok: true } as const) : writeSetting(store, AUTO_CHECK_KEY, next ? "1" : "0");
    if (!result.ok) {
      error = result.error;
      onerror?.(result.error);
      return;
    }
    auto = next;
    error = "";
    onerror?.(null);
    saved = true;
    clearTimeout(timer);
    if (!stub) timer = setTimeout(() => (saved = false), 1600);
  }
</script>

<section class="sect" id="updates" aria-labelledby="h-updates">
  <h2 id="h-updates">Обновления <a href="#/settings/updates" aria-label="ссылка на раздел">#</a></h2>
  <div class="rows">
    <SettingRow name="Версия" hint="Установленная версия приложения">
      <UpdateBar variant="section" stub={mode} {onupdate} />
    </SettingRow>
    <SettingRow name="Проверять автоматически" hint="При запуске и раз в несколько часов" changed={auto === true ? false : true} onreset={auto ? undefined : toggle} rowId="row-auto">
      <div class="line">
        <div class="switch">
          <button type="button" role="switch" aria-checked={auto} aria-label="проверять обновления автоматически" onclick={toggle}></button>
          <span class="sw-state">{auto ? "вкл" : "выкл"}</span>
        </div>
        {#if saved}<span class="saved" role="status"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>сохранено</span>{/if}
      </div>
      <span class="desc">Только проверка. Ставится обновление только по кнопке.</span>
      {#if error}
        <div class="notice err" role="alert">
          <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
          <span class="n-title">Не сохранилось</span>
          <code class="core">{error}</code>
          <span class="n-body">Пока действует прежнее значение: {auto ? "вкл" : "выкл"}.</span>
          <div class="n-act"><button class="btn btn-sm btn-primary" type="button" onclick={toggle}>Повторить</button></div>
        </div>
      {/if}
    </SettingRow>
  </div>
</section>
