<script lang="ts">
  // the guest card in all nine states of the design (see docs/design/guest-search/SPEC.md).
  // it renders what Login.svelte decided and reports what was pressed; it knows nothing about the core
  import { formatTokens, hasQuota, resetIn, type GuestAct, type GuestQuota, type GuestView } from "../../lib/guest";
  import Notice from "./Notice.svelte";
  import QuotaMeter from "./QuotaMeter.svelte";

  interface Props {
    view: GuestView;
    // the first look at the device ("is there a guest here?"): busy, but with its own words and no cancel
    checking?: boolean;
    quota: GuestQuota | null;
    // the core's text, verbatim
    error?: string;
    reason?: string;
    fromZero?: boolean;
    now: number;
    // an inline question under the buttons: "switch" lists the ways, "leave" asks for confirmation
    panel?: "none" | "switch" | "leave";
    // no card around it: the sign-in card of the screen already is one
    bare?: boolean;
    onact: (act: GuestAct) => void;
  }
  let { view, checking = false, quota, error = "", reason = "", fromZero = false, now, panel = "none", bare = false, onact }: Props = $props();

  const reset = $derived(quota && quota.resets_at ? resetIn(quota.resets_at, now) : null);
  const tile = $derived(view === "success" || view === "connected" ? "ok" : view === "error" || view === "total" ? "err" : view === "daily" || view === "ip" || view === "unconfigured" ? "warn" : "");
  const errorBody = $derived(
    reason === "unreachable"
      ? "Проверь интернет и повтори. Или работай без сервиса: со своим ключом или локальной моделью."
      : "Повтори чуть позже. Или работай без сервиса: со своим ключом или локальной моделью."
  );

  // moves the keyboard into an inline panel when it opens
  function focusFirst(node: HTMLElement) {
    node.querySelector<HTMLElement>("button:not(:disabled)")?.focus();
  }
</script>

<section class="card guest" class:bare aria-labelledby="g-title" aria-busy={view === "busy"}>
  <div class="card-head">
    <span class="tile {tile}" aria-hidden="true">
      {#if view === "success"}
        <svg viewBox="0 0 24 24" class="ico check-draw"><path pathLength="1" d="M5 12.5 10 17 19 7" /></svg>
      {:else if view === "error" || view === "total"}
        <svg viewBox="0 0 24 24" class="ico"><path d="M7 7l10 10M17 7 7 17" /></svg>
      {:else if view === "daily" || view === "ip"}
        <svg viewBox="0 0 24 24" class="ico"><circle cx="12" cy="12" r="8" /><path d="M12 8v4l3 2" /></svg>
      {:else}
        <svg viewBox="0 0 24 24" class="ico"><path d="M15 4 9 20" /></svg>
      {/if}
    </span>
    <div>
      {#if view === "success" || view === "connected"}
        <p class="t-label"><span class="ok-mark">✓</span> гость подключён</p>
      {:else}
        <p class="t-label">гость · бесплатно</p>
      {/if}
      <h2 id="g-title" class="t-heading">
        {#if view === "success"}Готово, квота твоя
        {:else if view === "connected"}Ты уже гость
        {:else if view === "daily"}На сегодня всё
        {:else if view === "total"}Гостевая квота закончилась
        {:else}Продолжить как гость{/if}
      </h2>
    </div>
  </div>

  {#if view === "idle" || view === "busy"}
    <p class="lead">Ничего вводить не надо. Квота на часть моделей, привязана к этому устройству и сети.</p>
  {/if}

  {#if view === "idle"}
    <!-- the core does not tell the offer before the first login, so only the fact it always holds is shown -->
    <ul class="facts">
      <li><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="11" rx="1.5" /><path d="M9 20h6M12 16v4" /></svg><span>одна квота на устройство, без почты и пароля</span></li>
    </ul>
  {/if}

  {#if view === "busy"}
    <div class="quota skel" aria-hidden="true">
      <span class="ring"><svg viewBox="0 0 36 36"><circle class="track" cx="18" cy="18" r="15.9" /></svg></span>
      <div class="q-skel">
        <span class="m-shimmer" style="width:70%"></span>
        <span class="m-shimmer" style="width:40%"></span>
        <span class="m-shimmer" style="width:90%"></span>
      </div>
    </div>
  {/if}

  {#if quota && hasQuota(view)}
    <QuotaMeter {quota} {fromZero} {now} />
  {/if}

  <div role="status" aria-live="polite">
    {#if view === "busy"}
      {#if checking}
        <Notice kind="busy" icon="spin" title="Проверяем устройство…">Смотрим, выдана ли здесь гостевая квота.</Notice>
      {:else}
        <Notice kind="busy" icon="spin" title="Подключаем гостя…">Регистрируем устройство в сервисе IsoCode. Обычно пара секунд.</Notice>
      {/if}
    {:else if view === "success"}
      <Notice kind="ok" icon="check" title="Квота выдана, можно работать">Она привязана к этому устройству. Остаток виден здесь и в настройках.</Notice>
    {:else if view === "error"}
      <Notice kind="err" icon="cross" title="Не получилось подключиться" code={error}>{errorBody}</Notice>
    {:else if view === "unconfigured"}
      <Notice kind="warn" icon="warn" title="Гостевой вход в этой сборке выключен" code={error}>Без адреса сервиса гостя не подключить. Свой ключ и локальная модель работают как обычно.</Notice>
    {:else if view === "daily"}
      <Notice kind="warn" icon="clock" title="Дневная порция кончилась">
        {#if reset}Следующая придёт в {reset.clock}, через {reset.left}.{:else}Следующая придёт позже.{/if}
        Ждать не хочется: подключи свой ключ, а аккаунт с квотой побольше скоро появится.
      </Notice>
    {:else if view === "total"}
      <Notice kind="err" icon="minus" title="Все {quota ? formatTokens(quota.total) : ''} токенов потрачены">Новой порции у гостя не будет. Дальше свой ключ или локальная модель, а скоро и аккаунт.</Notice>
    {:else if view === "ip"}
      <Notice kind="warn" icon="clock" title="С этой сети сегодня гостей уже хватит" code={error}>Сервис выдаёт несколько гостевых квот на один адрес в день. Попробуй позже или подключи свой ключ.</Notice>
    {/if}
  </div>

  <div class="actions">
    {#if view === "idle"}
      <button class="btn btn-primary btn-lg m-press" type="button" data-autofocus onclick={() => onact("connect")}>Продолжить как гость</button>
      <span class="hint"><span class="kbd">↵</span> подключит сразу</span>
    {:else if view === "busy"}
      <button class="btn btn-primary btn-lg" type="button" disabled aria-busy="true"><svg class="spin m-spin" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9" /></svg>{checking ? "Проверяем…" : "Подключаем…"}</button>
      {#if !checking}<button class="btn btn-ghost m-press" type="button" onclick={() => onact("cancel")}>Отмена</button>{/if}
    {:else if view === "success"}
      <button class="btn btn-primary btn-lg m-press" type="button" data-autofocus onclick={() => onact("enter")}>Перейти к работе <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6" /></svg></button>
    {:else if view === "error"}
      <button class="btn btn-primary m-press" type="button" data-autofocus onclick={() => onact("connect")}>Повторить</button>
      <button class="btn m-press" type="button" onclick={() => onact("own")}>Свой ключ</button>
      <button class="btn m-press" type="button" onclick={() => onact("local")}>Локальная модель</button>
    {:else if view === "unconfigured" || view === "total" || view === "ip"}
      <button class="btn btn-primary m-press" type="button" data-autofocus onclick={() => onact("own")}>Подключить свой ключ</button>
      <button class="btn m-press" type="button" onclick={() => onact("local")}>Локальная модель</button>
      {#if view === "ip"}<button class="btn btn-ghost m-press" type="button" onclick={() => onact("connect")}>Проверить ещё раз</button>{/if}
    {:else if view === "daily"}
      <button class="btn btn-primary m-press" type="button" data-autofocus onclick={() => onact("own")}>Подключить свой ключ</button>
      <button class="btn m-press" type="button" onclick={() => onact("enter")}>В рабочее место</button>
    {:else if view === "connected"}
      <button class="btn btn-primary btn-lg m-press" type="button" data-autofocus onclick={() => onact("enter")}>Продолжить</button>
      <button class="btn m-press" type="button" aria-expanded={panel === "switch"} aria-controls="g-panel" onclick={() => onact("switch")}>Сменить способ</button>
      <button class="btn btn-ghost m-press" type="button" aria-expanded={panel === "leave"} aria-controls="g-panel" onclick={() => onact("leave")}>Выйти из гостя</button>
    {/if}
  </div>

  <!-- the two inline questions of the connected state, drawn in the language of the notices (not in the mockup) -->
  <div id="g-panel">
    {#if panel === "switch"}
      <div class="panel" role="group" aria-label="способ подключения модели" use:focusFirst>
        <ul>
          <li class="cur"><span class="pm" aria-hidden="true">✓</span><span><b>Гость</b> <small>сейчас</small></span></li>
          <li><span class="pm" aria-hidden="true">·</span><span><b>Аккаунт</b> <small>скоро</small></span></li>
          <li><span class="pm" aria-hidden="true">·</span><button class="link" type="button" onclick={() => onact("own")}>Свой ключ</button></li>
          <li><span class="pm" aria-hidden="true">·</span><button class="link" type="button" onclick={() => onact("local")}>Локальная модель</button></li>
        </ul>
        <p class="panel-note">Гость при этом не отключается: квота остаётся за этим устройством.</p>
      </div>
    {:else if panel === "leave"}
      <div class="panel" role="group" aria-label="выйти из гостя" use:focusFirst>
        <p class="panel-q">Квота останется за этим устройством, вернуться можно в любой момент. Выйти?</p>
        <div class="actions tight">
          <button class="btn btn-primary btn-sm m-press" type="button" onclick={() => onact("leave-yes")}>Выйти</button>
          <button class="btn btn-sm m-press" type="button" onclick={() => onact("stay")}>Остаться</button>
        </div>
      </div>
    {/if}
  </div>

  {#if view === "connected" || view === "success"}
    <p class="meta"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="5" width="16" height="11" rx="1.5" /><path d="M9 20h6M12 16v4" /></svg>квота привязана к этому устройству</p>
  {/if}
</section>

<style>
  .card { position: relative; padding: var(--space-6); background: var(--surface-raised); border: 1px solid var(--border); border-radius: var(--radius-lg); box-shadow: var(--shadow-2); }
  .card.bare { padding: 0; background: none; border: 0; border-radius: 0; box-shadow: none; }
  .card-head { display: flex; align-items: flex-start; gap: var(--space-4); }
  .card-head > div { flex: 1; display: grid; gap: var(--space-1); }
  .card-head .t-label { color: var(--text-muted); }
  .ok-mark { color: var(--success); }
  .tile { width: var(--space-7); height: var(--space-7); flex: none; display: grid; place-items: center; border: 1px solid var(--border); border-radius: var(--radius-md); background: var(--surface); box-shadow: var(--shadow-1); color: var(--mark-accent); }
  .tile svg { width: 55%; height: 55%; }
  .tile.ok { color: var(--mark-ok); }
  .tile.err { color: var(--mark-err); }
  .tile.warn { color: var(--mark-warn); }
  .check-draw path { stroke-dasharray: 1 1; animation: m-ink var(--dur-slow) var(--ease-out) both; }
  .lead { margin-top: var(--space-4); color: var(--text-muted); font-size: var(--fs-sm); }

  .facts { margin: var(--space-5) 0 0; padding: 0; list-style: none; display: grid; gap: var(--space-2); }
  .facts li { display: flex; gap: var(--space-3); align-items: baseline; font-size: var(--fs-sm); }
  .facts .ico { color: var(--text-faint); transform: translateY(2px); }

  .quota.skel { margin-top: var(--space-5); padding: var(--space-4); display: grid; grid-template-columns: auto 1fr; gap: var(--space-5); align-items: center; background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md); }
  .ring { display: block; width: var(--quota-ring); height: var(--quota-ring); }
  .ring svg { width: 100%; height: 100%; transform: rotate(-90deg); }
  .ring circle { fill: none; stroke-width: var(--quota-ring-stroke); stroke: var(--surface-sunken); }
  .q-skel { display: grid; gap: var(--space-2); }
  .q-skel span { display: block; height: var(--space-3); border-radius: var(--radius-xs); }

  .actions { margin-top: var(--space-5); display: flex; flex-wrap: wrap; gap: var(--space-2); align-items: center; }
  .actions.tight { margin-top: var(--space-3); }
  .hint { margin-left: auto; font-size: var(--fs-xs); color: var(--text-faint); display: inline-flex; gap: var(--space-1); align-items: center; }
  .meta { margin-top: var(--space-4); font-size: var(--fs-xs); color: var(--text-muted); display: flex; gap: var(--space-2); align-items: center; }

  .panel { margin-top: var(--space-4); padding: var(--space-3) var(--space-4); border: 1px solid var(--border); border-left: 3px solid var(--accent); border-radius: var(--radius-sm); background: var(--surface); font-size: var(--fs-sm); animation: m-fade var(--dur-base) var(--ease-standard) both; }
  .panel ul { margin: 0; padding: 0; list-style: none; display: grid; gap: var(--space-2); }
  .panel li { display: flex; gap: var(--space-3); align-items: baseline; color: var(--text-muted); }
  .panel li.cur { color: var(--text); }
  .pm { width: 1em; text-align: center; font-family: var(--font-mono); color: var(--accent-text); }
  .panel small { color: var(--text-faint); }
  .panel-note, .panel-q { margin: 0; }
  .panel-note { margin-top: var(--space-3); font-size: var(--fs-xs); color: var(--text-muted); }
  .panel-q { color: var(--text); }
</style>
