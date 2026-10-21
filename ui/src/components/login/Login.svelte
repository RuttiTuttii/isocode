<script lang="ts">
  // "where does the model come from": a guest on the IsoCode quota, an account (soon), or your own key.
  // route #/login, usable during and after the setup. the token of a guest lives in the core, never here;
  // what arrives is the quota, shown by GuestCard. design: docs/design/guest-search (login.html, SPEC.md)
  import { tick } from "svelte";
  import { guestStatus, runGuestLogin } from "../../lib/api";
  import { viewFromLogin, viewFromStatus, type GuestAct, type GuestQuota, type GuestResult, type GuestView } from "../../lib/guest";
  import { projects } from "../../lib/projectStore.svelte";
  import AccountCard from "./AccountCard.svelte";
  import GuestCard from "./GuestCard.svelte";

  // accounts are not on the server yet: one flag, the same markup. flip it when they are
  const ACCOUNTS_ENABLED = false;

  // the guest belongs to this computer and user, not to a project: the core's own folder holds it (the first-run model lives there too)
  const userRoot = async () => {
    await projects.ready;
    return projects.userRoot || ".";
  };

  let view = $state<GuestView>("busy");
  // the first look at the device, before the person pressed anything
  let checking = $state(true);
  let quota = $state<GuestQuota | null>(null);
  let error = $state("");
  let reason = $state("");
  let fromZero = $state(false);
  let panel = $state<"none" | "switch" | "leave">("none");
  let now = $state(Date.now());
  let card = $state<HTMLElement>();

  // only the newest request may change the screen: "Отмена" and a second press drop the older answer
  let ticket = 0;
  let lastCall: "status" | "login" = "status";

  function show(result: GuestResult, next: GuestView, fresh: boolean) {
    checking = false;
    error = result.ok ? "" : result.error;
    reason = result.ok ? "" : result.reason;
    quota = result.ok ? result.quota : null;
    fromZero = fresh && next === "success";
    view = next;
  }

  async function check() {
    const mine = ++ticket;
    lastCall = "status";
    checking = true;
    view = "busy";
    const result = await guestStatus(await userRoot());
    if (mine === ticket) show(result, viewFromStatus(result), false);
  }

  async function connect() {
    const mine = ++ticket;
    lastCall = "login";
    checking = false;
    panel = "none";
    view = "busy";
    const result = await runGuestLogin(await userRoot());
    if (mine === ticket) show(result, viewFromLogin(result), true);
  }

  void check();

  function cancel() {
    // the request may still finish in the core; its answer is ignored and the card goes back to the start
    ticket += 1;
    view = "idle";
    error = "";
  }

  const own = (hash: string) => (location.hash = hash);

  function act(a: GuestAct) {
    switch (a) {
      case "connect":
        // a failed first look repeats the look, a failed login repeats the login
        return void (view === "error" && lastCall === "status" ? check() : connect());
      case "cancel":
        return cancel();
      case "enter":
        return own("#/");
      case "own":
        return own("#/setup?step=provider");
      case "local":
        return own("#/setup?step=provider&preset=selfhosted");
      case "switch":
        panel = panel === "switch" ? "none" : "switch";
        return;
      case "leave":
        panel = panel === "leave" ? "none" : "leave";
        return;
      case "leave-yes":
        // the core has no "guest logout": the quota stays with the device, the person moves on to their own provider
        return own("#/setup?step=provider");
      case "stay":
        panel = "none";
    }
  }

  // focus: the main button when the screen opens and when a request ends; never jumps otherwise
  let was: GuestView | "" = "";
  $effect(() => {
    const v = view;
    const before = was;
    was = v;
    if (v === "busy" || (before !== "" && before !== "busy")) return;
    void tick().then(() => card?.querySelector<HTMLElement>("[data-autofocus]:not(:disabled)")?.focus({ preventScroll: true }));
  });

  // the reset line is minutes, not seconds: once a minute is enough
  $effect(() => {
    const timer = setInterval(() => (now = Date.now()), 60_000);
    return () => clearInterval(timer);
  });
</script>

<main class="login page" data-accounts={ACCOUNTS_ENABLED ? "on" : "soon"}>
  <div class="brand enter" style="--i:0">
    <span class="wordmark">isocode<span>/</span></span>
    <svg class="flourish" viewBox="0 0 240 56" aria-hidden="true">
      <path class="ink m-ink" pathLength="1" d="M4 44 C 22 14, 54 8, 66 26 C 76 42, 52 50, 48 36 C 44 22, 70 18, 96 26 C 124 34, 150 40, 178 26" />
      <path class="slash m-ink" style="--i:6" pathLength="1" d="M186 52 L 206 8" />
      <path class="ink m-ink" style="--i:9" pathLength="1" d="M214 22 C 222 18, 230 20, 236 24" />
    </svg>
  </div>

  <header class="head enter" style="--i:1">
    <p class="t-label">подключение модели</p>
    <h1 class="t-title t-balance">Откуда брать модель</h1>
    <p class="lead t-pretty">Гостем можно начать прямо сейчас. Свой ключ или аккаунт понадобятся, когда захочется больше.</p>
  </header>

  <div class="grid">
    <div class="enter" style="--i:2" bind:this={card}>
      <GuestCard {view} {checking} {quota} {error} {reason} {fromZero} {now} {panel} onact={act} />
    </div>
    <div class="enter" style="--i:3"><AccountCard enabled={ACCOUNTS_ENABLED} /></div>
  </div>

  <div class="own enter" style="--i:4">
    <svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="8" cy="15" r="4" /><path d="M11 12l8-8M16 7l2 2M14 9l2 2" /></svg>
    <button type="button" class="link" onclick={() => act("own")}>У меня свой ключ</button>
    <span>Ручная настройка провайдера: свой адрес API, модель и ключ, или локальная модель.</span>
  </div>
  <p class="foot"><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>Ключи остаются на этом компьютере</p>
</main>

<style>
  .page { width: min(var(--login-w), 100% - var(--space-6)); margin: 0 auto; padding: var(--space-8) 0 var(--space-7); }

  .brand { display: flex; align-items: center; gap: var(--space-4); }
  .wordmark { font: 400 var(--fs-2xl) / 1 var(--font-display); letter-spacing: var(--tracking-display); }
  .wordmark span { color: var(--accent); }
  .flourish { width: 15rem; height: 3.5rem; overflow: visible; }
  .flourish path { fill: none; stroke-linecap: round; stroke-linejoin: round; }
  .flourish .ink { stroke: var(--text); stroke-width: 2.2; }
  .flourish .slash { stroke: var(--accent); stroke-width: 3; }
  .head { margin-top: var(--space-6); display: grid; gap: var(--space-3); max-width: 40rem; }
  .head h1 { margin: 0; }
  .head p { margin: 0; }
  .head .lead { color: var(--text-muted); font-size: var(--fs-md); }

  .grid { margin-top: var(--space-6); display: grid; grid-template-columns: 1.25fr 1fr; gap: var(--space-5); align-items: start; }
  @media (max-width: 860px) { .grid { grid-template-columns: 1fr; } }

  .own { margin-top: var(--space-6); padding-top: var(--space-5); border-top: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: var(--space-2) var(--space-5); align-items: baseline; font-size: var(--fs-sm); color: var(--text-muted); }
  .own .ico { transform: translateY(3px); color: var(--text-faint); }
  .foot { margin: var(--space-4) 0 0; display: flex; gap: var(--space-2); align-items: center; font-size: var(--fs-xs); color: var(--text-muted); }

  /* entrances rise once and never block input */
  .enter { animation: m-rise var(--dur-slow) var(--ease-out) both; animation-delay: calc(var(--i, 0) * var(--stagger)); }

  /* shared with the cards below: buttons, links, pills, icons (same language as the setup screens) */
  :global(.login :where(p, h2)) { margin: 0; }
  :global(.login :where(.ico)) { width: 1rem; height: 1rem; flex: none; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  :global(.login :where(.spin)) { width: 1rem; height: 1rem; flex: none; }
  :global(.login :where(.spin) circle) { fill: none; stroke: currentColor; stroke-width: 2.4; stroke-linecap: round; stroke-dasharray: 22 60; }
  .login :global(.kbd) { display: inline-flex; align-items: center; justify-content: center; min-width: 1.5em; height: 1.5em; padding: 0 var(--space-1); font: 500 var(--fs-2xs) / 1 var(--font-sans); color: var(--text-muted); background: var(--surface); border: 1px solid var(--border); border-bottom-width: 2px; border-radius: var(--radius-xs); }
  .login :global(.btn) { display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2); height: var(--control-h); padding: 0 var(--space-4); border: 1px solid var(--border-strong); border-radius: var(--radius-sm); background: var(--surface-raised); color: var(--text); font: 500 var(--fs-sm) / 1 var(--font-sans); white-space: nowrap; cursor: pointer; }
  .login :global(.btn:hover:not(:disabled)) { border-color: var(--text-faint); }
  .login :global(.btn-primary) { background: var(--text); border-color: var(--text); color: var(--text-inverse); }
  .login :global(.btn-primary:hover:not(:disabled)) { background: var(--accent-strong); border-color: var(--accent-strong); color: var(--text-inverse); }
  .login :global(.btn-ghost) { background: transparent; border-color: transparent; color: var(--text-muted); }
  .login :global(.btn-ghost:hover:not(:disabled)) { color: var(--text); border-color: var(--border); }
  .login :global(.btn-lg) { height: calc(var(--control-h) + var(--space-3)); padding: 0 var(--space-5); border-radius: var(--radius-md); font-size: var(--fs-md); }
  .login :global(.btn-sm) { height: calc(var(--control-h) - var(--space-2)); padding: 0 var(--space-3); font-size: var(--fs-xs); }
  .login :global(.btn:disabled) { cursor: not-allowed; opacity: 0.55; }
  .login :global(.btn svg) { width: 1em; height: 1em; flex: none; }
  .login :global(.link) { padding: 0; border: 0; background: none; cursor: pointer; color: var(--accent-text); font: inherit; text-decoration: underline; text-underline-offset: 3px; text-decoration-color: color-mix(in oklab, var(--accent-text) 40%, transparent); }
  .login :global(.link:hover) { text-decoration-color: currentColor; }
  .login :global(.pill) { display: inline-flex; align-items: center; gap: var(--space-1); height: 1.375rem; padding: 0 var(--space-2); border: 1px solid var(--border-strong); border-radius: var(--radius-pill); font: 500 var(--fs-2xs) / 1 var(--font-sans); letter-spacing: var(--tracking-label); text-transform: uppercase; color: var(--text-muted); background: var(--surface); }
</style>
