<script lang="ts">
  // «Модель»: where the model comes from. a guest shows what is left of the quota (the numbers come from the core through
  // lib/guest.ts), your own provider shows its name and model. switching the way goes to the existing screens, nothing is
  // re-implemented here. the key itself never shows: the webview does not have it
  import { onMount } from "svelte";
  import { guestStatus } from "../../lib/api";
  import { dayFraction, dayTotal, formatTokens, quotaPct, resetLine, type GuestQuota, type GuestResult } from "../../lib/guest";
  import { projects } from "../../lib/projectStore.svelte";
  import { loadSetup, providerPresets } from "../../lib/setup";
  import type { StubState } from "../../lib/settings";
  import Providers from "./Providers.svelte";
  import SettingRow from "./SettingRow.svelte";

  interface Props {
    stub?: StubState | null;
    // for the diagnostics report: how the model is connected, no names and no keys
    onmodel?: (kind: "guest" | "key" | "", quotaPct: number | null) => void;
  }
  let { stub = null, onmodel }: Props = $props();

  const setup = loadSetup();
  const own = $derived(stub === "model-key" || (!stub && !!setup.provider && setup.provider !== "isocode"));
  const ownLabel = $derived(stub === "model-key" ? "Anthropic" : (providerPresets.find((p) => p.id === setup.provider)?.label ?? setup.provider ?? ""));
  const ownModel = $derived(stub === "model-key" ? "claude-sonnet-4-5" : (setup.model ?? ""));

  let result = $state<GuestResult | null>(null);
  let loading = $state(false);
  let ways = $state(false);
  let now = $state(Date.now());

  function stubQuota(): GuestQuota {
    const next = new Date();
    next.setHours(3, 0, 0, 0);
    if (next.getTime() < Date.now()) next.setDate(next.getDate() + 1);
    return { state: "ok", remaining: 184_300, total: 250_000, used: 65_700, day_remaining: 32_000, resets_at: Math.floor(next.getTime() / 1000), kind: "guest" };
  }

  async function load() {
    if (own) {
      onmodel?.("key", null);
      return;
    }
    loading = true;
    const r: GuestResult = stub ? { ok: true, quota: stubQuota() } : await guestStatus(projects.userRoot || setup.root);
    result = r;
    loading = false;
    onmodel?.(r.ok ? "guest" : "", r.ok ? quotaPct(r.quota) : null);
  }

  onMount(() => {
    void load();
    const t = setInterval(() => (now = Date.now()), 60_000);
    return () => clearInterval(t);
  });

  const quota = $derived(result?.ok ? result.quota : null);
  const failure = $derived(result && !result.ok ? result : null);
  const resetText = $derived.by(() => {
    const t = quota ? resetLine(quota, now) : "";
    return t.charAt(0).toUpperCase() + t.slice(1);
  });
</script>

<section class="sect" id="model" aria-labelledby="h-model">
  <h2 id="h-model">Модель <a href="#/settings/model" aria-label="ссылка на раздел">#</a></h2>
  <div class="rows">
    <SettingRow name="Способ" hint="Откуда приложение берёт модель">
      {#if own}
        <div class="method">
          <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="8" cy="15" r="4" /><path d="m11 12 8-8M16 7l3 3" /></svg></span>
          <div><b>Свой ключ · {ownLabel}</b>{#if ownModel}<small class="mono">{ownModel}</small>{/if}</div>
        </div>
        <span class="desc">Ключ хранится на этом компьютере и здесь не показывается.</span>
      {:else if loading && !result}
        <span class="stat muted" role="status"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>смотрим, что с гостем…</span>
      {:else if quota}
        <div class="method">
          <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 9 20" /></svg></span>
          <div><b>Гость</b><small>бесплатная квота на это устройство</small></div>
          <span class="pill pill-ok">подключён</span>
        </div>
        <div class="quota">
          <div class="q-row"><span>Осталось всего</span><b>{formatTokens(quota.remaining)} из {formatTokens(quota.total)}</b></div>
          <div class="sbar" role="meter" aria-label="квота гостя" aria-valuemin="0" aria-valuemax={quota.total} aria-valuenow={quota.remaining} aria-valuetext="{quotaPct(quota)}%, {formatTokens(quota.remaining)} из {formatTokens(quota.total)} токенов"><i style:--v={quota.total ? quota.remaining / quota.total : 0}></i></div>
          {#if quota.day_remaining !== null}
            <div class="q-row"><span>Сегодня</span><b>{formatTokens(quota.day_remaining)} из {formatTokens(dayTotal(quota))}</b></div>
            <div class="sbar" role="meter" aria-label="квота на сегодня" aria-valuemin="0" aria-valuemax={dayTotal(quota)} aria-valuenow={quota.day_remaining} aria-valuetext="{formatTokens(quota.day_remaining)} из {formatTokens(dayTotal(quota))}"><i style:--v={dayFraction(quota)}></i></div>
          {/if}
          <div class="q-row"><span>{resetText}</span></div>
        </div>
      {:else if failure?.reason === "no_guest"}
        <div class="method">
          <span class="tile"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 4 9 20" /></svg></span>
          <div><b>Гость не подключён</b><small>Бесплатная квота привязывается к этому устройству.</small></div>
        </div>
        <div class="line"><a class="btn btn-sm btn-primary" href="#/login">Подключить гостя</a></div>
      {:else if failure}
        <div class="snote err" role="alert">
          <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="8" /><path d="M12 8v5M12 16v.01" /></svg>
          <span class="n-title">Не удалось узнать, что с гостем</span>
          <code class="core">{failure.error}</code>
          <div class="n-act"><button class="btn btn-sm" type="button" onclick={load}>Повторить</button></div>
        </div>
      {/if}

      <div class="line">
        <button class="btn" type="button" aria-expanded={ways} aria-controls="model-ways" onclick={() => (ways = !ways)}>Сменить способ</button>
      </div>
      {#if ways}
        <ul class="ways m-fade" id="model-ways">
          <li><a class="link" href="#/login">Гость и квота</a><span class="desc">бесплатно, ничего вводить не надо</span></li>
          <li><a class="link" href="#/setup?step=provider">Свой ключ API</a><span class="desc">провайдер, модель и ключ</span></li>
          <li><a class="link" href="#/setup?step=provider&preset=selfhosted">Локальная модель</a><span class="desc">Ollama и другие серверы у вас или в вашей сети</span></li>
        </ul>
      {/if}
    </SettingRow>
    <div class="set full"><Providers /></div>
  </div>
</section>

<style>
  .ways { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-1); border: 1px solid var(--border); border-radius: var(--radius-sm); }
  .ways li { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: var(--space-1) var(--space-3); padding: var(--space-2) var(--space-3); font-size: var(--fs-sm); }
  .ways li + li { border-top: 1px solid var(--border); }
</style>
