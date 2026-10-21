<script lang="ts">
  // «Внешний вид»: the theme and the motion level, two independent controls, each applied and written at once.
  // the preview shows a piece of the real interface; the theme shows on the whole window, the motion plays in the preview
  import { onMount, untrack } from "svelte";
  import { preferences } from "../../lib/theme.svelte";
  import {
    DEFAULTS, MOTION_OPTIONS, THEME_OPTIONS, motionSay, stubTheme, themeSay, isDefault,
    type MotionChoice, type StubState, type ThemeChoice,
  } from "../../lib/settings";
  import Radios from "./Radios.svelte";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    stub?: StubState | null;
    // a failed save: the contents list marks the section, the shell shows the toast
    onerror?: (text: string | null) => void;
  }
  let { stub = null, onerror }: Props = $props();

  type Key = "theme" | "motion";
  type Failure = { key: Key; text: string; tried: ThemeChoice | MotionChoice; prev: ThemeChoice | MotionChoice };

  const fixed = untrack(() => stub);
  let saved = $state<Key | null>(fixed === "saved" || fixed === "changed" ? "theme" : null);
  let failure = $state<Failure | null>(
    fixed === "error" ? { key: "theme", text: "settings save: write isocode.theme: QuotaExceededError: The quota has been exceeded.", tried: "dark", prev: "system" } : null
  );
  let replayKey = $state(0);
  let timer: ReturnType<typeof setTimeout> | undefined;
  let systemDark = $state(preferences.systemDark);
  let systemReduced = $state(preferences.systemReduced);

  onMount(() => {
    // the browser preview shows a state by values; nothing is written for it
    const picked = stubTheme(location.hash);
    if (stub === "changed") preferences.preview(picked, "reduced");
    else if (stub === "saved" || stub === "error") preferences.preview(picked, "system");
    else if (stub) preferences.preview("system", "system");
    if (stub === "error") onerror?.(failure?.text ?? null);

    const dark = matchMedia("(prefers-color-scheme: dark)");
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const sync = () => ((systemDark = dark.matches), (systemReduced = reduced.matches));
    dark.addEventListener("change", sync);
    reduced.addEventListener("change", sync);
    return () => {
      dark.removeEventListener("change", sync);
      reduced.removeEventListener("change", sync);
      clearTimeout(timer);
    };
  });

  function flash(key: Key) {
    saved = key;
    clearTimeout(timer);
    // "✓ сохранено" goes out after 1.6 s; a preview state keeps it for the screenshot
    if (!stub) timer = setTimeout(() => (saved = null), 1600);
  }

  function apply(key: Key, value: ThemeChoice | MotionChoice) {
    const prev = preferences[key];
    if (stub) {
      if (key === "theme") preferences.preview(value as ThemeChoice, preferences.motion);
      else preferences.preview(preferences.theme, value as MotionChoice);
      failure = null;
      flash(key);
    } else {
      const result = key === "theme" ? preferences.setTheme(value as ThemeChoice) : preferences.setMotion(value as MotionChoice);
      if (result.ok) {
        failure = null;
        onerror?.(null);
        flash(key);
      } else {
        // the choice shows in the window right away, the screen says it did not stay
        failure = { key, text: result.error, tried: value, prev };
        saved = null;
        onerror?.(result.error);
      }
    }
    if (key === "motion") replayKey += 1;
  }

  const retry = () => failure && apply(failure.key, failure.tried);
  function revert() {
    if (!failure) return;
    if (failure.key === "theme") preferences.preview(failure.prev as ThemeChoice, preferences.motion);
    else preferences.preview(preferences.theme, failure.prev as MotionChoice);
    failure = null;
    onerror?.(null);
  }

  const themeChanged = $derived(!isDefault("theme", preferences.theme));
  const motionChanged = $derived(!isDefault("motion", preferences.motion));
  const failedHere = (key: Key) => failure?.key === key;
</script>

<section class="sect" id="appearance" aria-labelledby="h-appearance">
  <h2 id="h-appearance">Внешний вид <a href="#/settings/appearance" aria-label="ссылка на раздел">#</a></h2>
  <p class="lead">Применяется сразу, в этом окне.</p>
  <div class="rows">
    <SettingRow name="Тема" hint="Цвета интерфейса" nameId="l-theme" rowId="row-theme" changed={failedHere("theme") ? true : themeChanged} onreset={() => apply("theme", DEFAULTS.theme)}>
      <div class="line">
        <Radios options={THEME_OPTIONS} value={preferences.theme} labelledby="l-theme" onchange={(id) => apply("theme", id)}>
          {#snippet icon(id)}
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true">
              {#if id === "light"}<circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4 12H2M22 12h-2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5" />
              {:else if id === "dark"}<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />
              {:else}<rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" />{/if}
            </svg>
          {/snippet}
        </Radios>
        {#if saved === "theme"}<span class="saved" role="status"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>сохранено</span>{/if}
      </div>
      <span class="desc">{themeSay(preferences.theme, systemDark)}</span>
      {#if failure && failure.key === "theme"}
        {@render failureNotice(failure)}
      {/if}
    </SettingRow>

    <SettingRow name="Анимации" hint="Переходы, штрихи пера, индикаторы" nameId="l-motion" rowId="row-motion" changed={failedHere("motion") ? true : motionChanged} onreset={() => apply("motion", DEFAULTS.motion)}>
      <div class="line">
        <Radios options={MOTION_OPTIONS} value={preferences.motion} labelledby="l-motion" onchange={(id) => apply("motion", id)} />
        {#if saved === "motion"}<span class="saved" role="status"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>сохранено</span>{/if}
      </div>
      <span class="desc" id="motion-say">{motionSay(preferences.motion, systemReduced)}</span>
      {#if failure && failure.key === "motion"}
        {@render failureNotice(failure)}
      {/if}
    </SettingRow>

    <div class="set full">
      <div class="preview" role="group" aria-label="предпросмотр">
        <div class="preview-h">
          <span class="t-label">предпросмотр</span>
          <button class="btn btn-sm" type="button" onclick={() => (replayKey += 1)}>
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12a8 8 0 1 0 2.3-5.6M4 4v4h4" /></svg>Повторить анимацию
          </button>
        </div>
        {#key replayKey}
          <div class="pv">
            <div class="pv-top m-rise" style="--i:0">
              <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 9 20" /></svg></span>
              <b>Refresh токена</b>
              <span class="stat ok"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5 10 17 19 7" /></svg>проверено</span>
            </div>
            <div class="pv-stages m-rise" style="--i:1"><i class="done"></i><i class="done"></i><i class="now"></i><i></i></div>
            <svg class="pen" viewBox="0 0 160 24" aria-hidden="true"><path class="m-ink" pathLength="1" d="M2 18 C 30 2, 50 2, 62 14 S 100 22, 158 8" /></svg>
            <div class="pv-row m-rise" style="--i:2"><span class="add">+5</span><span class="del">−0</span><span>task/bf8c3483-refresh</span><button class="btn btn-primary btn-sm" type="button" tabindex="-1">Влить</button></div>
          </div>
        {/key}
      </div>
    </div>
  </div>
</section>

{#snippet failureNotice(f: Failure)}
  <div class="snote err" role="alert">
    <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
    <span class="n-title">Не сохранилось</span>
    <code class="core">{f.text}</code>
    <span class="n-body">Выбор действует в этом окне, но после перезапуска вернётся прежний: {f.key === "theme" ? THEME_OPTIONS.find((o) => o.id === f.prev)?.label : MOTION_OPTIONS.find((o) => o.id === f.prev)?.label}.</span>
    <div class="n-act"><button class="btn btn-sm btn-primary" type="button" onclick={retry}>Повторить</button><button class="btn btn-sm btn-ghost" type="button" onclick={revert}>Вернуть как было</button></div>
  </div>
{/snippet}
