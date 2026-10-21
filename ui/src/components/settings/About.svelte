<script lang="ts">
  // «О программе»: version, links and the diagnostics report to paste into a message about a problem.
  // the report (lib/settings.ts buildReport) holds the version, the system and the machine checks; keys, tokens, paths of
  // projects, the git name and the text of tasks never get in
  import { onMount, untrack } from "svelte";
  import { inTauri } from "../../lib/env";
  import { buildReport, osLine, type StubState } from "../../lib/settings";
  import type { PreflightReport } from "../../lib/setup";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    report: PreflightReport | null;
    stub?: StubState | null;
    model?: { kind: "guest" | "key" | ""; quotaPct: number | null };
    onversion?: (version: string) => void;
  }
  let { report, stub = null, model = { kind: "", quotaPct: null }, onversion }: Props = $props();

  const REPO = "https://github.com/RuttiTuttii/isocode";
  const LINKS = [
    { label: "Исходники", href: REPO },
    { label: "Сообщить о проблеме", href: `${REPO}/issues/new` },
  ];

  // a preview state is fixed for the life of the screen
  const fixed = untrack(() => stub);
  let version = $state(fixed ? "0.9.3" : "");
  let copied = $state(fixed === "about-copied");
  let copyError = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;

  onMount(() => {
    if (inTauri() && !stub) {
      void import("@tauri-apps/api/app").then((m) => m.getVersion()).then((v) => {
        version = v;
        onversion?.(v);
      }).catch(() => {});
    } else if (stub) onversion?.(version);
    return () => clearTimeout(timer);
  });

  const shell = $derived(inTauri() ? "Tauri 2" : "браузер (просмотр без ядра)");
  const os = $derived(stub ? "Windows 11 x64" : osLine(navigator.userAgent, (navigator as Navigator & { userAgentData?: { platform?: string } }).userAgentData?.platform ?? navigator.platform));
  const text = $derived(buildReport({ version: version || (inTauri() ? "" : "браузер"), shell: inTauri() ? "tauri" : "browser", os, preflight: report, model: model.kind, quotaPct: model.quotaPct }));

  async function copy() {
    copyError = "";
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(text);
      else {
        // a webview without the async clipboard: a hidden field and the old command
        const area = document.createElement("textarea");
        area.value = text;
        area.style.position = "fixed";
        area.style.opacity = "0";
        document.body.appendChild(area);
        area.select();
        const ok = document.execCommand("copy");
        area.remove();
        if (!ok) throw new Error("буфер обмена недоступен");
      }
      copied = true;
      clearTimeout(timer);
      timer = setTimeout(() => (copied = false), 2000);
    } catch (e) {
      copied = false;
      copyError = e instanceof Error ? e.message : String(e);
    }
  }

  async function open(e: MouseEvent, href: string) {
    if (!inTauri()) return; // a plain tab follows the link itself
    e.preventDefault();
    try {
      await (await import("@tauri-apps/plugin-shell")).open(href);
    } catch {
      window.open(href, "_blank", "noopener");
    }
  }
</script>

<section class="sect" id="about" aria-labelledby="h-about">
  <h2 id="h-about">О программе <a href="#/settings/about" aria-label="ссылка на раздел">#</a></h2>
  <div class="rows">
    <SettingRow name="IsoCode" hint="Платформа оркестрации изолированных мультиагентных систем">
      <dl class="kv">
        <dt>Версия</dt><dd>{version || "—"}</dd>
        <dt>Оболочка</dt><dd>{shell}</dd>
        <dt>Система</dt><dd>{os}</dd>
      </dl>
      <div class="links">
        {#each LINKS as l (l.href)}
          <a class="link" href={l.href} target="_blank" rel="noopener noreferrer" onclick={(e) => open(e, l.href)}>{l.label}</a>
        {/each}
      </div>
    </SettingRow>
    <SettingRow name="Диагностика" hint="Для сообщения о проблеме. Ключей, путей к файлам проектов и текста задач в отчёте нет.">
      <pre class="report" aria-label="текст отчёта">{text}</pre>
      <div class="line">
        {#if copied}
          <button class="btn btn-sm" type="button" onclick={copy}>
            <svg class="ico check-draw" viewBox="0 0 24 24" aria-hidden="true" style="color:var(--success)"><path class="m-ink" pathLength="1" d="M5 12.5 10 17 19 7" /></svg>Скопировано
          </button>
          <span class="saved" role="status">отчёт в буфере обмена</span>
        {:else}
          <button class="btn btn-sm" type="button" onclick={copy}>
            <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" /></svg>Скопировать отчёт
          </button>
        {/if}
      </div>
      {#if copyError}
        <div class="snote err" role="alert">
          <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
          <span class="n-title">Не скопировалось</span>
          <code class="core">{copyError}</code>
          <span class="n-body">Выделите текст отчёта выше и скопируйте вручную.</span>
        </div>
      {/if}
    </SettingRow>
  </div>
</section>
