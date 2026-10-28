<script lang="ts">
  // the sign-in screen, route #/login: one card with three pages (login, register, recovery), the change-password step
  // after a temporary password, and the guest as a second way in. accounts live on the IsoCode service (docs/ACCOUNTS.md),
  // the core keeps the session and the gateway token, this screen never keeps a password longer than a call.
  // the guest card is the existing one in its nine states (docs/design/guest-search/SPEC.md), shown as a sheet over the form.
  // browser preview: #/login?account=ok|badpass|locked|taken|weak|offline|mustchange|admin, ?page=register|forgot|change,
  // ?guest=ok|connected|daily|total|offline|nosvc|ip, &go fills the demo values and presses the button (docs/design/AUTH_SCREENS.md)
  import { tick } from "svelte";
  import { guestStatus, runGuestLogin } from "../../lib/api";
  import { DEMO, parseAuthPreview, type AccountOk, type AuthPage } from "../../lib/account";
  import { account } from "../../lib/account.svelte";
  import { inTauri } from "../../lib/env";
  import { viewFromLogin, viewFromStatus, type GuestAct, type GuestQuota, type GuestResult, type GuestView } from "../../lib/guest";
  import { projects } from "../../lib/projectStore.svelte";
  import AuthCard, { type Sheet } from "./AuthCard.svelte";
  import AuthDone, { type DoneKind } from "./AuthDone.svelte";
  import ChangePage from "./ChangePage.svelte";
  import ForgotPage from "./ForgotPage.svelte";
  import GuestCard from "./GuestCard.svelte";
  import LoginPage from "./LoginPage.svelte";
  import RegisterPage from "./RegisterPage.svelte";

  // the core's own folder holds the guest and the account of this computer and user, not a project's (the first-run model lives there too)
  const userRoot = async () => {
    await projects.ready;
    return projects.userRoot || ".";
  };

  const preview = parseAuthPreview(location.hash);
  const demo = !inTauri() && preview.go;
  // the change step opens by itself only when the service asked for it; the preview may show it any time
  const canChange = () => account.mustChange || !inTauri();

  function startPage(): AuthPage {
    if (preview.page === "change") return canChange() ? "change" : "login";
    return preview.page || (account.mustChange ? "change" : "login");
  }

  // ---- the card: pages, sheets ----

  const first = startPage();
  let page = $state<AuthPage>(first);
  let shown = $state<AuthPage>(first);
  let sheet = $state<Sheet>("none");
  let done = $state<DoneKind>("login");
  // the temporary password the person just typed: the change step sends it as the old one. a plain variable, not a store,
  // cleared when the password is changed or the person signs out
  let temp = "";

  // "change" exists while it is on screen or asked for, so it leaves the page (and its fields) once the card moves on
  const pages = $derived<AuthPage[]>(page === "change" || shown === "change" ? ["login", "register", "forgot", "change"] : ["login", "register", "forgot"]);

  function signedIn(ok: AccountOk, typed: string, kind: DoneKind) {
    account.set(ok);
    if (ok.mustChange) {
      temp = typed;
      page = "change";
      return;
    }
    done = kind;
    sheet = "done";
  }

  function changed() {
    temp = "";
    account.changed();
    done = "changed";
    sheet = "done";
  }

  async function logout() {
    temp = "";
    await account.signOut(await userRoot());
    sheet = "none";
    page = "login";
  }

  const enter = () => (location.hash = "#/");

  // ---- the guest: the existing flow, untouched except that it opens on demand ----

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

  function openGuest() {
    sheet = "guest";
    void check();
  }

  function closeGuest() {
    // a request that is still running in the core may finish; its answer is dropped
    ticket += 1;
    sheet = "none";
  }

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

  // focus: the main button when the sheet opens and when a request ends; never jumps otherwise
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

  // ---- how the screen starts and follows the address ----

  if (!inTauri() && preview.guest) openGuest();

  // a person who opens the screen while signed in sees that instead of the form
  void userRoot()
    .then((root) => account.start(root))
    .then(() => {
      if (account.status === "in" && !account.mustChange && sheet === "none" && page === "login") {
        done = "already";
        sheet = "done";
      }
    });

  function onhash() {
    const next = parseAuthPreview(location.hash);
    if (next.page && next.page !== page && (next.page !== "change" || canChange())) page = next.page;
    if (!inTauri() && next.guest && sheet !== "guest") openGuest();
  }
</script>

<svelte:window onhashchange={onhash} />

<main class="login">
  <AuthCard {page} bind:shown {pages} {sheet} onnav={(p) => (page = p)}>
    {#snippet content(p)}
      {#if p === "login"}
        <LoginPage root={userRoot} onsuccess={(ok, typed) => signedIn(ok, typed, "login")} onforgot={() => (page = "forgot")} onguest={openGuest} demo={demo && preview.page === "" ? DEMO : null} />
      {:else if p === "register"}
        <RegisterPage root={userRoot} onsuccess={(ok) => signedIn(ok, "", "register")} demo={demo && preview.page === "register" ? DEMO : null} />
      {:else if p === "forgot"}
        <ForgotPage root={userRoot} active={shown === "forgot"} onback={() => (page = "login")} demo={demo && preview.page === "forgot" ? DEMO : null} />
      {:else if p === "change"}
        <ChangePage root={userRoot} remembered={() => temp} ondone={changed} onlogout={logout} demo={demo && preview.page === "change" ? DEMO : null} />
      {/if}
    {/snippet}
    {#snippet sheetBody(kind)}
      {#if kind === "guest"}
        <div class="guest" bind:this={card}>
          <button type="button" class="btn btn-ghost btn-sm back m-press" onclick={closeGuest}><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6" /></svg>Ко входу</button>
          <GuestCard bare {view} {checking} {quota} {error} {reason} {fromZero} {now} {panel} onact={act} />
        </div>
      {:else if kind === "done"}
        <AuthDone kind={done} login={account.login} role={account.role} onenter={enter} onlogout={logout} />
      {/if}
    {/snippet}
  </AuthCard>

  <div class="under">
    <span><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><circle cx="8" cy="15" r="4" /><path d="M11 12l8-8M16 7l2 2M14 9l2 2" /></svg><button type="button" class="link" onclick={() => act("own")}>У меня свой ключ</button></span>
    <span><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>Ключи остаются на этом компьютере</span>
  </div>
</main>

<style>
  .login { min-height: calc(100vh - var(--titlebar-h)); min-height: calc(100dvh - var(--titlebar-h)); display: grid; grid-template-columns: minmax(0, var(--auth-w)); place-content: center; justify-items: center; gap: var(--space-5); padding: var(--space-5) var(--space-4); background: var(--bg); }
  .under { display: flex; flex-wrap: wrap; justify-content: center; gap: var(--space-2) var(--space-5); font-size: var(--fs-xs); color: var(--text-muted); animation: m-fade var(--dur-slow) var(--ease-out) var(--dur-base) backwards; }
  .under span { display: inline-flex; align-items: center; gap: var(--space-2); }
  .under .ico { color: var(--text-faint); }
  .guest .back { margin: 0 0 var(--space-4) calc(var(--space-2) * -1); }

  /* the guest sheet is narrower than the old card: the quota block gives up a little room */
  .guest { --quota-ring: 88px; }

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
